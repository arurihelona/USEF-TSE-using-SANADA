import os
import sys
import json
import time
import argparse
from pathlib import Path
from typing import Dict, Any

import torch
import torch.nn as nn
from torch.utils.data import DataLoader

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

from model import build_usef_tfgridnet
from dataset import SANADATSEDataset, build_dataset, VALID_MIX_TYPES
from losses import batchMean_sisnrLoss, sisnr, build_loss_fn

def train_epoch(
    model: nn.Module,
    dataloader: DataLoader,
    optimizer: torch.optim.Optimizer,
    device: str,
    loss_fn: Any = None,
    accum_steps: int = 4,
    max_norm: float = 5.0,
    print_freq: int = 25,
) -> float:
    model.train()
    total_loss = 0.0
    optimizer.zero_grad()
    start_time = time.time()
    num_batches = len(dataloader)

    for i, batch in enumerate(dataloader):
        mix = batch["mixture"].to(device)    # [B, L]
        target = batch["target"].to(device)  # [B, L]
        ref = batch["reference"].to(device)  # [B, L_ref]

        est = model(mix, ref)
        min_len = min(est.shape[-1], target.shape[-1])

        if loss_fn is not None:
            interferer = batch.get("interferer", None)
            if interferer is not None:
                interferer = interferer.to(device)
            loss_dict = loss_fn(est[..., :min_len], target[..., :min_len], interferer=interferer)
            loss = loss_dict["loss"]
            sdr_metric = loss_dict["sisdr_db"]
        else:
            loss = batchMean_sisnrLoss(est[..., :min_len], target[..., :min_len])
            sdr_metric = -loss.item()

        loss = loss / accum_steps
        loss.backward()

        if (i + 1) % accum_steps == 0 or (i + 1) == num_batches:
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm)
            optimizer.step()
            optimizer.zero_grad()

        loss_val = loss.item() * accum_steps
        total_loss += loss_val

        if (i + 1) % print_freq == 0 or (i + 1) == num_batches:
            avg_so_far = total_loss / (i + 1)
            elapsed = time.time() - start_time
            ms_per_step = (elapsed / (i + 1)) * 1000.0
            print(f"  Step [{i+1:4d}/{num_batches:4d}] | Loss: {loss_val:6.2f} (SI-SDR/SNR: {sdr_metric:+6.2f} dB) | Avg: {avg_so_far:6.2f} | {ms_per_step:5.1f} ms/step")

    return total_loss / num_batches

def evaluate_val(
    model: nn.Module,
    dataloader: DataLoader,
    device: str,
    loss_fn: Any = None,
) -> Dict[str, float]:
    model.eval()
    total_loss = 0.0
    total_sisnri = 0.0
    count = 0

    with torch.no_grad():
        for batch in dataloader:
            mix = batch["mixture"].to(device)
            target = batch["target"].to(device)
            ref = batch["reference"].to(device)

            est = model(mix, ref)

            min_len = min(est.shape[-1], target.shape[-1], mix.shape[-1])
            est_aligned = est[..., :min_len]
            target_aligned = target[..., :min_len]
            mix_aligned = mix[..., :min_len]

            if loss_fn is not None:
                interferer = batch.get("interferer", None)
                if interferer is not None:
                    interferer = interferer.to(device)
                loss_dict = loss_fn(est_aligned, target_aligned, interferer=interferer)
                loss = loss_dict["loss"]
            else:
                loss = batchMean_sisnrLoss(est_aligned, target_aligned)

            total_loss += loss.item()

            in_sisnr = sisnr(mix_aligned, target_aligned).mean().item()
            out_sisnr = sisnr(est_aligned, target_aligned).mean().item()
            total_sisnri += (out_sisnr - in_sisnr)
            count += 1

    return {
        "val_loss": total_loss / max(count, 1),
        "val_sisnr_db": -(total_loss / max(count, 1)),
        "val_sisnri_db": total_sisnri / max(count, 1)
    }

def main():
    parser = argparse.ArgumentParser(description="Fine-tune official USEF-TFGridNet on SANADA")
    parser.add_argument("--epochs", type=int, default=5, help="Number of fine-tuning epochs")
    parser.add_argument("--lr", type=float, default=5e-5, help="Learning rate for Adam")
    parser.add_argument("--batch-size", type=int, default=1, help="Batch size per step")
    parser.add_argument("--accum-steps", type=int, default=4, help="Gradient accumulation steps")
    parser.add_argument("--max-train-samples", type=int, default=0, help="Number of train samples per epoch (0 = full 2,000 samples)")
    parser.add_argument("--max-val-samples", type=int, default=0, help="Number of val samples to evaluate per epoch (0 = full 200 samples)")
    parser.add_argument("--num-workers", type=int, default=0, help="DataLoader worker processes (e.g. 4 on cluster, 0 on Windows)")
    parser.add_argument("--device", type=str, default=None, help="cuda, cuda:0, or cpu")
    parser.add_argument("--datasets-dir", type=str, default=str(PROJECT_ROOT / "datasets"), help="Path to datasets folder containing SANADA")
    parser.add_argument("--init-checkpoint", type=str, default=None, help="Initial checkpoint path (default: official pretrained WSJ0-2mix)")
    parser.add_argument("--resume", action="store_true", help="Resume optimizer and epoch state from init-checkpoint")
    parser.add_argument("--save-dir", type=str, default=str(PROJECT_ROOT / "experiments" / "fine_tuned"))
    parser.add_argument("--loss-type", type=str, default="sisnr", choices=["sisnr", "sisdr", "composite"],
                        help="Target loss objective: 'sisnr' (legacy default), 'sisdr', or 'composite' (SI-SDR + MR-STFT + Leakage)")
    parser.add_argument("--stft-loss-weight", type=float, default=0.5,
                        help="Weight beta for Multi-Resolution STFT spectral loss in composite mode (default: 0.5)")
    parser.add_argument("--leakage-loss-weight", type=float, default=0.0,
                        help="Weight gamma for interferer cross-talk leakage penalty in composite mode (default: 0.0)")
    parser.add_argument("--num-enroll-samples", type=int, default=1,
                        help="Number of enrollment reference utterances to pool per speaker (default: 1)")
    parser.add_argument("--use-vad", action="store_true",
                        help="Apply energy-based VAD to strip silent frames from reference audio")
    parser.add_argument("--mix-type", type=str, default="Org_Mix_2_Sounds",
                        choices=VALID_MIX_TYPES,
                        help="Dataset mixture type: 'Org_Mix_2_Sounds' (2-spk, default), "
                             "'Org_Mix_4_Sounds' (4-spk), 'Org_Mix_9_Sounds' (9-spk), "
                             "or 'curriculum' (50/30/20 mix of 2/4/9-spk)")
    args = parser.parse_args()

    save_dir = Path(args.save_dir)
    save_dir.mkdir(parents=True, exist_ok=True)

    if args.device is None:
        device = "cuda" if torch.cuda.is_available() else "cpu"
    else:
        device = args.device

    # Resolve initial checkpoint path
    if args.init_checkpoint:
        ckpt_path = Path(args.init_checkpoint)
    else:
        ckpt_path = PROJECT_ROOT / "pretrained_model" / "usef_tfgridnet_wsj02mix.pth.tar"

    print("=" * 70)
    print("FINE-TUNING OFFICIAL PRETRAINED USEF-TFGRIDNET ON SANADA")
    print(f"Device:             {device}")
    print(f"Checkpoint Source:  {ckpt_path.name}")
    print(f"Resume Mode:        {args.resume}")
    print(f"Epochs:             {args.epochs}")
    print(f"Base Learning Rate: {args.lr}")
    print(f"Batch Size:         {args.batch_size} (Effective batch size: {args.batch_size * args.accum_steps})")
    print(f"DataLoader Workers: {args.num_workers}")
    print(f"Mix Type:           {args.mix_type}")
    print(f"Train Samples Cap:  {'Full dataset' if args.max_train_samples <= 0 else args.max_train_samples}")
    print(f"Val Samples Cap:    {'Full dataset' if args.max_val_samples <= 0 else args.max_val_samples}")
    print(f"Loss Objective:     {args.loss_type.upper()} (STFT Weight: {args.stft_loss_weight}, Leakage Weight: {args.leakage_loss_weight})")
    print(f"Enrollment Mode:    {args.num_enroll_samples} utterance(s) (VAD: {'ENABLED' if args.use_vad else 'DISABLED'})")
    print("=" * 70)

    # 0. Loss Function Construction
    loss_fn = build_loss_fn(
        loss_type=args.loss_type,
        stft_weight=args.stft_loss_weight,
        leakage_weight=args.leakage_loss_weight
    )
    if device.startswith("cuda"):
        loss_fn = loss_fn.to(device)

    # 1. Build and load checkpoint with Gradient Checkpointing
    print(f"[Model] Initializing from checkpoint: {ckpt_path.name}")
    model = build_usef_tfgridnet(
        checkpoint_path=str(ckpt_path),
        device=device,
        use_gradient_checkpointing=(device.startswith("cuda"))
    )
    print(f"[Model] Architecture loaded successfully ({sum(p.numel() for p in model.parameters()):,} parameters)")
    if device.startswith("cuda"):
        print("[Memory Optimization] Enabled Gradient Checkpointing (Peak VRAM: ~2.1 GB on 4s chunk)")

    # 2. Datasets and Loaders
    datasets_dir = str(Path(args.datasets_dir).resolve())
    print(f"[Dataset] Looking for SANADA dataset at: {datasets_dir}")
    print(f"[Dataset] Mix type: {args.mix_type}")
    train_dataset = build_dataset(
        datasets_dir,
        split="train",
        mix_type=args.mix_type,
        seed=42,
        num_enroll_samples=args.num_enroll_samples,
        use_vad=args.use_vad
    )
    val_dataset = build_dataset(
        datasets_dir,
        split="val",
        mix_type=args.mix_type,
        seed=42,
        num_enroll_samples=args.num_enroll_samples,
        use_vad=args.use_vad
    )

    # Sample limiting (only for SANADATSEDataset, not ConcatDataset curriculum)
    from torch.utils.data import Subset
    if args.max_train_samples and args.max_train_samples > 0 and args.max_train_samples < len(train_dataset):
        train_dataset = Subset(train_dataset, list(range(args.max_train_samples)))
    if args.max_val_samples and args.max_val_samples > 0 and args.max_val_samples < len(val_dataset):
        val_dataset = Subset(val_dataset, list(range(args.max_val_samples)))

    print(f"[Dataset] Train samples: {len(train_dataset):,} | Validation samples: {len(val_dataset):,}")

    train_loader = DataLoader(
        train_dataset,
        batch_size=args.batch_size,
        shuffle=True,
        num_workers=args.num_workers,
        pin_memory=(device.startswith("cuda"))
    )
    val_loader = DataLoader(
        val_dataset,
        batch_size=args.batch_size,
        shuffle=False,
        num_workers=args.num_workers,
        pin_memory=(device.startswith("cuda"))
    )

    # 3. Optimizer & Scheduler
    optimizer = torch.optim.Adam(model.parameters(), lr=args.lr, weight_decay=1e-5)
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(optimizer, mode="min", factor=0.5, patience=1)

    start_epoch = 1
    best_val_loss = float("inf")

    # If resuming from existing checkpoint
    if args.resume and ckpt_path.exists():
        raw_ckpt = torch.load(str(ckpt_path), map_location="cpu", weights_only=False)
        if "optimizer_state_dict" in raw_ckpt:
            try:
                optimizer.load_state_dict(raw_ckpt["optimizer_state_dict"])
                print("[Resume] Successfully restored optimizer state dict.")
            except Exception as e:
                print(f"[Resume Warning] Could not load optimizer state: {e}")
        if "scheduler_state_dict" in raw_ckpt:
            try:
                scheduler.load_state_dict(raw_ckpt["scheduler_state_dict"])
                print("[Resume] Successfully restored scheduler state dict.")
            except Exception as e:
                print(f"[Resume Warning] Could not load scheduler state: {e}")
        if "epoch" in raw_ckpt:
            start_epoch = raw_ckpt["epoch"] + 1
            print(f"[Resume] Advancing starting epoch to: {start_epoch}")
        if "val_loss" in raw_ckpt:
            best_val_loss = raw_ckpt["val_loss"]
            print(f"[Resume] Carried forward previous best val loss: {best_val_loss:.3f}")

    # Initial Validation Baseline
    print("\n[Validation Baseline] Evaluating model on validation set before training loop...")
    init_val = evaluate_val(model, val_loader, device=device, loss_fn=loss_fn)
    print(f" -> Current Val Loss: {init_val['val_loss']:.3f} | SI-SNR: {init_val['val_sisnr_db']:+.2f} dB | SI-SNRi: {init_val['val_sisnri_db']:+.2f} dB")

    if not args.resume or best_val_loss == float("inf"):
        best_val_loss = init_val["val_loss"]

    best_path = save_dir / "best_sanada_usef.pt"
    history = {
        "initial_val": init_val,
        "epochs": []
    }

    # 4. Training Loop
    end_epoch = start_epoch + args.epochs - 1 if args.resume else args.epochs
    for epoch in range(start_epoch, end_epoch + 1):
        print(f"\n" + "-"*70)
        print(f"Epoch {epoch}/{end_epoch} (Current LR: {optimizer.param_groups[0]['lr']:.2e})")
        print("-" * 70)

        t_epoch_start = time.time()
        train_loss = train_epoch(
            model=model,
            dataloader=train_loader,
            optimizer=optimizer,
            device=device,
            loss_fn=loss_fn,
            accum_steps=args.accum_steps
        )
        epoch_dur = time.time() - t_epoch_start

        # Validate
        val_metrics = evaluate_val(model, val_loader, device=device, loss_fn=loss_fn)
        scheduler.step(val_metrics["val_loss"])

        print(f"Epoch {epoch} Complete in {epoch_dur/60:.1f}m | Train Loss: {train_loss:.3f} | Val Loss: {val_metrics['val_loss']:.3f} | Val SI-SNRi: {val_metrics['val_sisnri_db']:+.2f} dB")

        # Save checkpoint info
        epoch_record = {
            "epoch": epoch,
            "train_loss": round(train_loss, 4),
            "val_loss": round(val_metrics["val_loss"], 4),
            "val_sisnr_db": round(val_metrics["val_sisnr_db"], 2),
            "val_sisnri_db": round(val_metrics["val_sisnri_db"], 2),
            "duration_sec": round(epoch_dur, 1),
            "lr": optimizer.param_groups[0]["lr"]
        }
        history["epochs"].append(epoch_record)

        # Save latest checkpoint
        latest_path = save_dir / "latest_checkpoint.pt"
        torch.save({
            "epoch": epoch,
            "model_state_dict": model.state_dict(),
            "optimizer_state_dict": optimizer.state_dict(),
            "scheduler_state_dict": scheduler.state_dict(),
            "epoch_record": epoch_record
        }, latest_path)

        # Save best checkpoint
        if val_metrics["val_loss"] < best_val_loss:
            best_val_loss = val_metrics["val_loss"]
            torch.save({
                "epoch": epoch,
                "model_state_dict": model.state_dict(),
                "optimizer_state_dict": optimizer.state_dict(),
                "scheduler_state_dict": scheduler.state_dict(),
                "val_loss": best_val_loss,
                "val_sisnri_db": val_metrics["val_sisnri_db"]
            }, best_path)
            print(f" -> [Best Checkpoint] New best validation loss achieved: {best_val_loss:.3f}! Saved to: {best_path.name}")

        # Update JSON log
        with open(save_dir / "training_log.json", "w") as f:
            json.dump(history, f, indent=2)

    print("\n" + "="*70)
    print("FINE-TUNING COMPLETED SUCCESSFULLY!")
    print(f"Best Validation Loss: {best_val_loss:.3f}")
    print(f"Best Checkpoint:      {best_path}")
    print("=" * 70)

if __name__ == "__main__":
    main()
