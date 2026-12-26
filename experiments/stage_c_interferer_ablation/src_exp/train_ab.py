"""
Controlled Stage C Continuation Runner (Arm A: Original vs Arm B: Fixed Interference Reference).

Guarantees identical initialization checkpoint (with SHA-256 verification), identical random
seeds, identical DataLoader batch shuffle order across epochs, identical Adam/ReduceLROnPlateau
optimizer config, identical CompositeTSELoss weights (beta_stft=0.5, gamma_leakage=0.1), and
strictly isolated save directories so the production Stage C checkpoint is never touched.
"""
import argparse
import hashlib
import json
import os
import random
import sys
import time
from pathlib import Path
from typing import Any, Dict

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, Subset

EXP_SRC_DIR = Path(__file__).resolve().parent
EXP_ROOT = EXP_SRC_DIR.parent
if str(EXP_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(EXP_SRC_DIR))

from losses import build_loss_fn, sisdr, sisnr
from model import build_usef_tfgridnet

EXPECTED_STAGE_C_SHA256 = "C184FE04C7C1FEC9C5B1FA00D405365AEEEABFA253EE9B926874E6D000F2A7D6"


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def set_global_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False


def make_worker_init_fn(base_seed: int):
    def _worker_init(worker_id: int) -> None:
        s = base_seed + worker_id
        random.seed(s)
        np.random.seed(s)
        torch.manual_seed(s)

    return _worker_init


def train_epoch(
    model: nn.Module,
    dataloader: DataLoader,
    optimizer: torch.optim.Optimizer,
    device: str,
    loss_fn: Any,
    accum_steps: int = 2,
    max_norm: float = 5.0,
    print_freq: int = 25,
    max_fingerprint_batches: int = 10,
) -> Dict[str, Any]:
    model.train()
    total_loss = 0.0
    total_leak = 0.0
    total_stft = 0.0
    optimizer.zero_grad()
    start_time = time.time()
    num_batches = len(dataloader)
    batch_fingerprint = []

    for i, batch in enumerate(dataloader):
        if i < max_fingerprint_batches:
            t_sum = float(batch["target"].abs().sum().item())
            batch_fingerprint.append(
                {
                    "step": i,
                    "speakers": list(batch["speaker"]),
                    "num_speakers": [int(x) for x in batch["num_speakers"]],
                    "target_l1_checksum": round(t_sum, 6),
                }
            )

        mix = batch["mixture"].to(device)
        target = batch["target"].to(device)
        ref = batch["reference"].to(device)
        interferer = batch.get("interferer", None)
        if interferer is not None:
            interferer = interferer.to(device)

        est = model(mix, ref)
        min_len = min(est.shape[-1], target.shape[-1])
        loss_dict = loss_fn(est[..., :min_len], target[..., :min_len], interferer=interferer)
        loss = loss_dict["loss"]
        sdr_metric = loss_dict["sisdr_db"]

        scaled_loss = loss / accum_steps
        scaled_loss.backward()

        if (i + 1) % accum_steps == 0 or (i + 1) == num_batches:
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm)
            optimizer.step()
            optimizer.zero_grad()

        loss_val = float(loss.item())
        total_loss += loss_val
        total_leak += float(loss_dict.get("leakage_loss", 0.0))
        total_stft += float(loss_dict.get("stft_loss", 0.0))

        if (i + 1) % print_freq == 0 or (i + 1) == num_batches:
            avg_so_far = total_loss / (i + 1)
            elapsed = time.time() - start_time
            ms_per_step = (elapsed / (i + 1)) * 1000.0
            print(
                f"  Step [{i+1:4d}/{num_batches:4d}] | Loss: {loss_val:6.2f} "
                f"(SI-SDR: {sdr_metric:+6.2f} dB, Leak: {loss_dict.get('leakage_loss', 0.0):.4f}) "
                f"| Avg: {avg_so_far:6.2f} | {ms_per_step:5.1f} ms/step",
                flush=True,
            )

    denom = max(num_batches, 1)
    return {
        "train_loss": total_loss / denom,
        "train_stft_loss": total_stft / denom,
        "train_leakage_loss": total_leak / denom,
        "first_batches_fingerprint": batch_fingerprint,
    }


def evaluate_val(
    model: nn.Module,
    dataloader: DataLoader,
    device: str,
    loss_fn: Any,
) -> Dict[str, float]:
    model.eval()
    total_loss = 0.0
    total_sisnr = 0.0
    total_sisdr = 0.0
    total_sisnri = 0.0
    total_stft = 0.0
    total_leak = 0.0
    count = 0

    with torch.no_grad():
        for batch in dataloader:
            mix = batch["mixture"].to(device)
            target = batch["target"].to(device)
            ref = batch["reference"].to(device)
            interferer = batch.get("interferer", None)
            if interferer is not None:
                interferer = interferer.to(device)

            est = model(mix, ref)
            min_len = min(est.shape[-1], target.shape[-1], mix.shape[-1])
            est_a = est[..., :min_len]
            tgt_a = target[..., :min_len]
            mix_a = mix[..., :min_len]

            loss_dict = loss_fn(est_a, tgt_a, interferer=interferer)
            total_loss += float(loss_dict["loss"].item())
            total_sisdr += float(loss_dict["sisdr_db"])
            total_stft += float(loss_dict["stft_loss"])
            total_leak += float(loss_dict["leakage_loss"])

            in_sisnr = sisnr(mix_a, tgt_a).mean().item()
            out_sisnr = sisnr(est_a, tgt_a).mean().item()
            total_sisnr += out_sisnr
            total_sisnri += (out_sisnr - in_sisnr)
            count += 1

    denom = max(count, 1)
    return {
        "val_loss": total_loss / denom,
        "val_sisnr_db": total_sisnr / denom,
        "val_sisdr_db": total_sisdr / denom,
        "val_sisnri_db": total_sisnri / denom,
        "val_stft_loss": total_stft / denom,
        "val_leakage_loss": total_leak / denom,
    }


def main():
    parser = argparse.ArgumentParser(description="Controlled Stage C Continuation Experiment (Arm A vs Arm B)")
    parser.add_argument(
        "--arm",
        type=str,
        required=True,
        choices=["arm_a_original", "arm_b_fixed"],
        help="Experimental arm: 'arm_a_original' (buggy mix-target) or 'arm_b_fixed' (scale-matched interferer).",
    )
    parser.add_argument("--epochs", type=int, default=2, help="Number of continuation epochs (2-3 recommended initially)")
    parser.add_argument("--lr", type=float, default=2e-5, help="Learning rate matching Stage C (default: 2e-5)")
    parser.add_argument("--batch-size", type=int, default=4, help="Batch size per step (Colab L4: 4, Quadro 4GB: 1)")
    parser.add_argument("--accum-steps", type=int, default=2, help="Gradient accumulation steps (Colab L4: 2, Quadro 4GB: 8)")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic seed shared identically by both arms")
    parser.add_argument("--max-train-samples", type=int, default=0, help="0 = full 15,000 curriculum samples")
    parser.add_argument("--max-val-samples", type=int, default=0, help="0 = full 1,500 validation samples")
    parser.add_argument("--num-workers", type=int, default=0)
    parser.add_argument("--device", type=str, default=None)
    parser.add_argument("--datasets-dir", type=str, required=True, help="Directory containing SANADA/ folder")
    parser.add_argument("--init-checkpoint", type=str, required=True, help="Stage C baseline checkpoint path")
    parser.add_argument("--save-dir", type=str, required=True, help="Isolated output directory for this arm")
    parser.add_argument("--mix-type", type=str, default="curriculum", choices=["Org_Mix_2_Sounds", "Org_Mix_4_Sounds", "Org_Mix_9_Sounds", "curriculum"])
    parser.add_argument("--loss-type", type=str, default="composite", choices=["composite"])
    parser.add_argument("--stft-loss-weight", type=float, default=0.5)
    parser.add_argument("--leakage-loss-weight", type=float, default=0.1)
    parser.add_argument("--num-enroll-samples", type=int, default=2)
    parser.add_argument("--use-vad", action="store_true")
    parser.add_argument("--allow-nonstagec-ckpt", action="store_true", help="Skip strict Stage C SHA-256 assertion only if intentionally overriding")
    args = parser.parse_args()

    # Guard controlled hyperparameters against accidental drift
    if args.loss_type != "composite" or abs(args.stft_loss_weight - 0.5) > 1e-9 or abs(args.leakage_loss_weight - 0.1) > 1e-9:
        raise ValueError("Controlled Stage C experiment requires loss_type='composite', stft_weight=0.5, leakage_weight=0.1")

    init_ckpt = Path(args.init_checkpoint).resolve()
    save_dir = Path(args.save_dir).resolve()
    if not init_ckpt.exists():
        raise FileNotFoundError(f"Initial checkpoint not found: {init_ckpt}")

    # Prevent overwriting production or baseline checkpoint directories
    if save_dir == init_ckpt.parent or "checkpoints" in save_dir.parts and "stage_c_interferer_ablation" not in save_dir.parts:
        raise RuntimeError(f"Refusing to write inside protected checkpoint directory: {save_dir}")

    ckpt_sha256 = compute_sha256(init_ckpt)
    if not args.allow_nonstagec_ckpt and ckpt_sha256 != EXPECTED_STAGE_C_SHA256:
        raise RuntimeError(
            f"Checkpoint SHA-256 mismatch!\n"
            f"  Expected Stage C: {EXPECTED_STAGE_C_SHA256}\n"
            f"  Actual:           {ckpt_sha256}"
        )

    save_dir.mkdir(parents=True, exist_ok=True)
    device = args.device or ("cuda" if torch.cuda.is_available() else "cpu")

    # Select exact dataset module per arm
    if args.arm == "arm_a_original":
        from dataset_orig import build_dataset
    else:
        from dataset_fixed import build_dataset

    set_global_seed(args.seed)

    print("=" * 78)
    print(f"STAGE C CONTROLLED CONTINUATION EXPERIMENT — {args.arm.upper()}")
    print(f"Device:             {device}")
    print(f"Init Checkpoint:    {init_ckpt}")
    print(f"Init SHA-256:       {ckpt_sha256}")
    print(f"Save Directory:     {save_dir}")
    print(f"Seed:               {args.seed}")
    print(f"Mix Type:           {args.mix_type}")
    print(f"Epochs:             {args.epochs}")
    print(f"Optimizer / LR:     Adam(lr={args.lr}, weight_decay=1e-5) + ReduceLROnPlateau(0.5, patience=1)")
    print(f"Batch Size:         {args.batch_size} x accum {args.accum_steps} = effective {args.batch_size * args.accum_steps}")
    print(f"Loss:               composite (alpha_sdr=1.0, beta_stft={args.stft_loss_weight}, gamma_leakage={args.leakage_loss_weight})")
    print(f"Enrollment / VAD:   {args.num_enroll_samples} utterances, use_vad={args.use_vad}")
    print("=" * 78)

    loss_fn = build_loss_fn(
        loss_type="composite",
        stft_weight=args.stft_loss_weight,
        leakage_weight=args.leakage_loss_weight,
    ).to(device)

    model = build_usef_tfgridnet(
        checkpoint_path=str(init_ckpt),
        device=device,
        use_gradient_checkpointing=(device.startswith("cuda")),
    )

    datasets_dir = str(Path(args.datasets_dir).resolve())
    train_dataset = build_dataset(
        datasets_dir,
        split="train",
        mix_type=args.mix_type,
        seed=args.seed,
        num_enroll_samples=args.num_enroll_samples,
        use_vad=args.use_vad,
    )
    val_dataset = build_dataset(
        datasets_dir,
        split="val",
        mix_type=args.mix_type,
        seed=args.seed,
        num_enroll_samples=args.num_enroll_samples,
        use_vad=args.use_vad,
    )

    if args.max_train_samples > 0 and args.max_train_samples < len(train_dataset):
        train_dataset = Subset(train_dataset, list(range(args.max_train_samples)))
    if args.max_val_samples > 0 and args.max_val_samples < len(val_dataset):
        val_dataset = Subset(val_dataset, list(range(args.max_val_samples)))

    print(f"[Dataset] Train samples: {len(train_dataset):,} | Val samples: {len(val_dataset):,}")

    val_loader = DataLoader(
        val_dataset,
        batch_size=args.batch_size,
        shuffle=False,
        num_workers=args.num_workers,
        pin_memory=(device.startswith("cuda")),
        worker_init_fn=make_worker_init_fn(args.seed + 10000),
    )

    optimizer = torch.optim.Adam(model.parameters(), lr=args.lr, weight_decay=1e-5)
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(optimizer, mode="min", factor=0.5, patience=1)

    set_global_seed(args.seed)
    print("\n[Validation Baseline] Evaluating initial Stage C weights on val split...", flush=True)
    init_val = evaluate_val(model, val_loader, device=device, loss_fn=loss_fn)
    print(
        f" -> Init Val Loss: {init_val['val_loss']:.4f} | SI-SNR: {init_val['val_sisnr_db']:+.2f} dB "
        f"| SI-SDR: {init_val['val_sisdr_db']:+.2f} dB | SI-SNRi: {init_val['val_sisnri_db']:+.2f} dB "
        f"| Leak: {init_val['val_leakage_loss']:.5f}",
        flush=True,
    )

    best_val_loss = init_val["val_loss"]
    best_val_sisnri = init_val["val_sisnri_db"]
    best_path = save_dir / "best_checkpoint.pt"
    best_sisnri_path = save_dir / "best_sisnri_checkpoint.pt"

    history = {
        "arm": args.arm,
        "init_checkpoint": str(init_ckpt),
        "init_checkpoint_sha256": ckpt_sha256,
        "config": vars(args),
        "initial_val": init_val,
        "epochs": [],
    }

    for epoch in range(1, args.epochs + 1):
        # Deterministic per-epoch RNG ensures exact same data order across Arm A and Arm B
        epoch_seed = args.seed + epoch * 1000
        set_global_seed(epoch_seed)
        dl_gen = torch.Generator()
        dl_gen.manual_seed(epoch_seed)

        train_loader = DataLoader(
            train_dataset,
            batch_size=args.batch_size,
            shuffle=True,
            generator=dl_gen,
            num_workers=args.num_workers,
            pin_memory=(device.startswith("cuda")),
            worker_init_fn=make_worker_init_fn(epoch_seed),
        )

        print(f"\n" + "-" * 78)
        print(f"Continuation Epoch {epoch}/{args.epochs} (LR: {optimizer.param_groups[0]['lr']:.2e})")
        print("-" * 78, flush=True)

        t0 = time.time()
        train_stats = train_epoch(
            model=model,
            dataloader=train_loader,
            optimizer=optimizer,
            device=device,
            loss_fn=loss_fn,
            accum_steps=args.accum_steps,
        )
        epoch_dur = time.time() - t0

        val_metrics = evaluate_val(model, val_loader, device=device, loss_fn=loss_fn)
        scheduler.step(val_metrics["val_loss"])

        print(
            f"Epoch {epoch} Done in {epoch_dur/60:.1f}m | Train Loss: {train_stats['train_loss']:.4f} "
            f"| Val Loss: {val_metrics['val_loss']:.4f} | Val SI-SNRi: {val_metrics['val_sisnri_db']:+.2f} dB "
            f"| Val Leak: {val_metrics['val_leakage_loss']:.5f}",
            flush=True,
        )

        epoch_record = {
            "epoch": epoch,
            "train_loss": round(train_stats["train_loss"], 5),
            "train_stft_loss": round(train_stats["train_stft_loss"], 5),
            "train_leakage_loss": round(train_stats["train_leakage_loss"], 6),
            "val_loss": round(val_metrics["val_loss"], 5),
            "val_sisnr_db": round(val_metrics["val_sisnr_db"], 3),
            "val_sisdr_db": round(val_metrics["val_sisdr_db"], 3),
            "val_sisnri_db": round(val_metrics["val_sisnri_db"], 3),
            "val_stft_loss": round(val_metrics["val_stft_loss"], 5),
            "val_leakage_loss": round(val_metrics["val_leakage_loss"], 6),
            "duration_sec": round(epoch_dur, 1),
            "lr": optimizer.param_groups[0]["lr"],
            "first_batches_fingerprint": train_stats["first_batches_fingerprint"],
        }
        history["epochs"].append(epoch_record)

        ckpt_payload = {
            "arm": args.arm,
            "epoch": epoch,
            "init_checkpoint_sha256": ckpt_sha256,
            "model_state_dict": model.state_dict(),
            "optimizer_state_dict": optimizer.state_dict(),
            "scheduler_state_dict": scheduler.state_dict(),
            "val_loss": val_metrics["val_loss"],
            "val_sisnri_db": val_metrics["val_sisnri_db"],
            "epoch_record": epoch_record,
        }

        torch.save(ckpt_payload, save_dir / f"epoch_{epoch:02d}.pt")
        torch.save(ckpt_payload, save_dir / "latest_checkpoint.pt")

        if val_metrics["val_loss"] < best_val_loss:
            best_val_loss = val_metrics["val_loss"]
            torch.save(ckpt_payload, best_path)
            print(f" -> [Best Val Loss] Saved: {best_path.name} ({best_val_loss:.4f})")

        if val_metrics["val_sisnri_db"] > best_val_sisnri:
            best_val_sisnri = val_metrics["val_sisnri_db"]
            torch.save(ckpt_payload, best_sisnri_path)
            print(f" -> [Best Val SI-SNRi] Saved: {best_sisnri_path.name} ({best_val_sisnri:+.2f} dB)")

        with open(save_dir / "training_log.json", "w", encoding="utf-8") as f:
            json.dump(history, f, indent=2)

    print("\n" + "=" * 78)
    print(f"{args.arm.upper()} COMPLETED | Best Val Loss: {best_val_loss:.4f} | Best Val SI-SNRi: {best_val_sisnri:+.2f} dB")
    print("=" * 78)


if __name__ == "__main__":
    main()
