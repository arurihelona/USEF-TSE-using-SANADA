"""
Held-Out Evaluation Script for Stage C vs Arm A (Original) vs Arm B (Corrected Interference).

Supports:
  - CPU-only execution (auto-detects or forces --device cpu; never requires CUDA).
  - Incremental JSONL persistence (eval_per_sample.jsonl) and --resume support.
  - Optional multi-process CPU parallelism (--cpu-workers N) across mixtures.
  - Per-category SI-SNRi, SI-SDR, true interference leakage, target preservation, and
    the difficult 9-speaker benchmark (Org_Mix_9_Sounds/test/mix_00000.wav, Speaker4).
"""
import argparse
import hashlib
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import torch

EXP_SRC_DIR = Path(__file__).resolve().parent
if str(EXP_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(EXP_SRC_DIR))

from inference import USEFInferenceEngine, compute_sisnr, load_audio_wav
from losses import interferer_leakage_loss, sisdr

ATTEN_3DB = 10.0 ** (-3.0 / 20.0)
DEFAULT_MIX_TYPES = ["Org_Mix_2_Sounds", "Org_Mix_4_Sounds", "Org_Mix_9_Sounds"]

# Global worker cache for multi-process CPU evaluation
_WORKER_ENGINE: Optional[USEFInferenceEngine] = None
_WORKER_CKPT: Optional[str] = None


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def resolve_sanada_path(datasets_dir: Path, rel_path: str) -> Path:
    p1 = datasets_dir / rel_path
    if p1.exists():
        return p1
    stripped = rel_path.replace("SANADA/", "", 1)
    p2 = datasets_dir / stripped
    if p2.exists():
        return p2
    raise FileNotFoundError(f"Cannot resolve SANADA path {rel_path} under {datasets_dir}")


def find_heldout_reference(datasets_dir: Path, speaker_label: str, exclude_file: Path) -> Path:
    """Strictly resolves held-out enrollment utterance from test split first."""
    base = datasets_dir / "SANADA" if (datasets_dir / "SANADA").exists() else datasets_dir
    candidate_dirs = [
        base / "Multichannel4SpeakersTrim" / "test" / speaker_label,
        base / "Multichannel9SpeakersTrim" / "test" / speaker_label,
        base / "Multichannel4SpeakersTrim" / "val" / speaker_label,
        base / "Multichannel9SpeakersTrim" / "val" / speaker_label,
    ]
    for c_dir in candidate_dirs:
        if c_dir.exists():
            for w in sorted(c_dir.glob("*.wav")):
                if w.resolve() != exclude_file.resolve():
                    return w
    raise FileNotFoundError(f"No held-out reference file found for {speaker_label} under {base}")


def compute_projection_metrics(
    est: torch.Tensor,
    mix: torch.Tensor,
    target: torch.Tensor,
    true_interf: torch.Tensor,
    target_gain: float,
    eps: float = 1e-12,
) -> Dict[str, float]:
    """Computes SI-SNR, SI-SDR, true interferer leakage, and target preservation at 16 kHz."""
    y = est.squeeze().double().cpu().numpy()
    m = mix.squeeze().double().cpu().numpy()
    s_t = target.squeeze().double().cpu().numpy()
    s_i = true_interf.squeeze().double().cpu().numpy()
    L = min(len(y), len(m), len(s_t), len(s_i))
    y, m, s_t, s_i = y[:L], m[:L], s_t[:L], s_i[:L]

    in_sisnr = compute_sisnr(torch.from_numpy(m).float(), torch.from_numpy(s_t).float())
    out_sisnr = compute_sisnr(torch.from_numpy(y).float(), torch.from_numpy(s_t).float())

    in_sisdr = float(sisdr(torch.from_numpy(m).unsqueeze(0).float(), torch.from_numpy(s_t).unsqueeze(0).float(), zero_mean=False).item())
    out_sisdr = float(sisdr(torch.from_numpy(y).unsqueeze(0).float(), torch.from_numpy(s_t).unsqueeze(0).float(), zero_mean=False).item())

    leak_cos2 = float(
        interferer_leakage_loss(
            torch.from_numpy(y).unsqueeze(0).float(),
            torch.from_numpy(s_i).unsqueeze(0).float(),
        ).item()
    )

    basis = np.column_stack([s_t, s_i])
    b_out, _, _, _ = np.linalg.lstsq(basis, y, rcond=None)
    b_mix, _, _, _ = np.linalg.lstsq(basis, m, rcond=None)

    p_y = float(np.sum(y ** 2)) + eps
    p_tar_proj = float(np.sum((b_out[0] * s_t) ** 2))
    p_int_proj = float(np.sum((b_out[1] * s_i) ** 2))

    y_zm = y - np.mean(y)
    st_zm = s_t - np.mean(s_t)
    corr_denom = float(np.linalg.norm(y_zm) * np.linalg.norm(st_zm)) + eps
    target_abs_corr = abs(float(np.dot(y_zm, st_zm)) / corr_denom)

    suppression_db = 10.0 * np.log10((b_mix[1] ** 2 + eps) / (b_out[1] ** 2 + eps))

    return {
        "input_sisnr_db": in_sisnr,
        "output_sisnr_db": out_sisnr,
        "sisnri_db": out_sisnr - in_sisnr,
        "input_sisdr_db": in_sisdr,
        "output_sisdr_db": out_sisdr,
        "sisdri_db": out_sisdr - in_sisdr,
        "interf_leakage_cos2": leak_cos2,
        "interf_energy_share_pct": (p_int_proj / p_y) * 100.0,
        "interf_suppression_db": float(suppression_db),
        "target_energy_share_pct": (p_tar_proj / p_y) * 100.0,
        "target_abs_corr": target_abs_corr,
        "target_rel_gain": abs(float(b_out[0])) / max(target_gain, 1e-6),
    }


def _eval_one_mixture_worker(task: Tuple[str, str, str, int, str, str, str, bool, int, List[int]]) -> List[Dict[str, Any]]:
    global _WORKER_ENGINE, _WORKER_CKPT
    (
        model_name,
        ckpt_path_str,
        mt,
        mix_idx,
        mix_rel,
        spk_labels_json,
        src_files_json,
        use_vad,
        threads_per_worker,
        pending_slots,
    ) = task
    datasets_dir = Path(task[10]) if len(task) > 10 else None
    raise RuntimeError("Invalid task tuple")


def eval_mixture_task(task: Tuple) -> List[Dict[str, Any]]:
    global _WORKER_ENGINE, _WORKER_CKPT
    (
        model_name,
        ckpt_path_str,
        datasets_dir_str,
        mt,
        mix_idx,
        mix_rel,
        spk_labels_json,
        src_files_json,
        use_vad,
        threads_per_worker,
        pending_slots,
    ) = task

    if threads_per_worker > 0:
        torch.set_num_threads(threads_per_worker)

    if _WORKER_ENGINE is None or _WORKER_CKPT != ckpt_path_str:
        _WORKER_ENGINE = USEFInferenceEngine(checkpoint_path=ckpt_path_str, device="cpu")
        _WORKER_CKPT = ckpt_path_str

    datasets_dir = Path(datasets_dir_str)
    mix_path = resolve_sanada_path(datasets_dir, mix_rel)
    spk_labels = json.loads(spk_labels_json)
    src_files = json.loads(src_files_json)
    N = len(spk_labels)
    gains = [1.0] + [ATTEN_3DB] * (N - 1)

    mix_16k, _ = load_audio_wav(str(mix_path))
    sources_16k = [load_audio_wav(str(resolve_sanada_path(datasets_dir, sf)))[0] for sf in src_files]

    out_records = []
    for s_idx in pending_slots:
        target_spk = spk_labels[s_idx]
        clean_target_path = resolve_sanada_path(datasets_dir, src_files[s_idx])
        ref_path = find_heldout_reference(datasets_dir, target_spk, clean_target_path)
        ref_16k, _ = load_audio_wav(str(ref_path))

        true_interf_16k = torch.zeros_like(sources_16k[s_idx])
        for j in range(N):
            if j != s_idx:
                true_interf_16k = true_interf_16k + gains[j] * sources_16k[j]

        est_16k = _WORKER_ENGINE.extract_from_tensors(mix_16k, ref_16k, use_vad=use_vad)
        m = compute_projection_metrics(
            est=est_16k,
            mix=mix_16k,
            target=sources_16k[s_idx],
            true_interf=true_interf_16k,
            target_gain=gains[s_idx],
        )
        out_records.append(
            {
                "model": model_name,
                "mix_type": mt,
                "num_speakers": N,
                "mixture_index": mix_idx,
                "mixture_file": mix_path.name,
                "speaker_slot": s_idx,
                "target_speaker": target_spk,
                "target_file": clean_target_path.name,
                "reference_file": ref_path.name,
                **{k: round(v, 5) for k, v in m.items()},
            }
        )
    return out_records


def parse_ckpt_arg(spec: str):
    if "=" not in spec:
        raise ValueError(f"Expected --ckpt NAME=PATH, got: {spec}")
    name, path_str = spec.split("=", 1)
    return name.strip(), Path(path_str).resolve()


def write_summaries(all_records: List[Dict[str, Any]], models: List[Tuple[str, Path]], manifest: Dict[str, Any], args, out_dir: Path):
    if not all_records:
        return
    df_all = pd.DataFrame(all_records)
    df_all = df_all.sort_values(["model", "mix_type", "mixture_index", "speaker_slot"]).reset_index(drop=True)
    df_all.to_csv(out_dir / "eval_per_sample.csv", index=False)

    summary_rows = []
    for model_name, _ in models:
        sub_m = df_all[df_all["model"] == model_name]
        for mt in list(args.mix_types) + ["ALL"]:
            sub = sub_m if mt == "ALL" else sub_m[sub_m["mix_type"] == mt]
            if len(sub) == 0:
                continue
            summary_rows.append(
                {
                    "model": model_name,
                    "category": mt,
                    "count": int(len(sub)),
                    "mean_sisnri_db": round(float(sub["sisnri_db"].mean()), 3),
                    "mean_output_sisnr_db": round(float(sub["output_sisnr_db"].mean()), 3),
                    "mean_output_sisdr_db": round(float(sub["output_sisdr_db"].mean()), 3),
                    "mean_sisdri_db": round(float(sub["sisdri_db"].mean()), 3),
                    "mean_interf_leakage_cos2": round(float(sub["interf_leakage_cos2"].mean()), 6),
                    "mean_interf_energy_share_pct": round(float(sub["interf_energy_share_pct"].mean()), 3),
                    "mean_interf_suppression_db": round(float(sub["interf_suppression_db"].mean()), 3),
                    "mean_target_energy_share_pct": round(float(sub["target_energy_share_pct"].mean()), 3),
                    "mean_target_abs_corr": round(float(sub["target_abs_corr"].mean()), 4),
                }
            )

    mix0_spk4 = df_all[
        (df_all["mix_type"] == "Org_Mix_9_Sounds")
        & (df_all["mixture_file"] == "mix_00000.wav")
        & (df_all["target_speaker"] == "Speaker4")
    ].to_dict(orient="records")

    report = {
        "checkpoints": manifest,
        "device": args.device,
        "use_vad": args.use_vad,
        "max_mixtures_per_category": args.max_mixtures,
        "category_summary": summary_rows,
        "difficult_mix00000_speaker4": mix0_spk4,
    }
    with open(out_dir / "eval_results.json", "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    print("\n=== CATEGORY SUMMARY ===")
    print(pd.DataFrame(summary_rows).to_string(index=False))
    print("\n=== DIFFICULT BENCHMARK: Org_Mix_9_Sounds/test/mix_00000.wav Speaker4 ===")
    if mix0_spk4:
        print(
            pd.DataFrame(mix0_spk4)[
                [
                    "model",
                    "input_sisnr_db",
                    "output_sisnr_db",
                    "sisnri_db",
                    "output_sisdr_db",
                    "interf_leakage_cos2",
                    "interf_energy_share_pct",
                    "interf_suppression_db",
                    "target_energy_share_pct",
                    "target_abs_corr",
                ]
            ].to_string(index=False)
        )


def main():
    parser = argparse.ArgumentParser(description="Evaluate Stage C vs Arm A vs Arm B on 2/4/9-speaker test sets")
    parser.add_argument("--ckpt", action="append", required=True, help="Model spec NAME=PATH (repeatable)")
    parser.add_argument("--datasets-dir", type=str, required=True)
    parser.add_argument("--out-dir", type=str, required=True)
    parser.add_argument("--mix-types", nargs="+", default=DEFAULT_MIX_TYPES)
    parser.add_argument("--max-mixtures", type=int, default=0, help="0 = full 100 mixtures per test category")
    parser.add_argument("--device", type=str, default="cpu", choices=["cpu", "cuda"])
    parser.add_argument("--cpu-workers", type=int, default=1, help="Parallel worker processes when device=cpu")
    parser.add_argument("--use-vad", action="store_true", help="Apply -30 dB energy VAD (standard evaluation setting)")
    parser.add_argument("--resume", action="store_true", help="Resume from existing eval_per_sample.jsonl in out-dir")
    args = parser.parse_args()

    if args.device == "cuda" and not torch.cuda.is_available():
        print("[Warning] CUDA requested but unavailable; falling back to CPU.", flush=True)
        args.device = "cpu"

    datasets_dir = Path(args.datasets_dir).resolve()
    sanada_base = datasets_dir / "SANADA" if (datasets_dir / "SANADA").exists() else datasets_dir
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / "eval_per_sample.jsonl"

    models = [parse_ckpt_arg(c) for c in args.ckpt]
    for name, p in models:
        if not p.exists():
            raise FileNotFoundError(f"Checkpoint '{name}' not found: {p}")

    manifest = {name: {"path": str(p), "sha256": compute_sha256(p)} for name, p in models}

    existing_records: List[Dict[str, Any]] = []
    done_keys = set()
    if args.resume and jsonl_path.exists():
        with open(jsonl_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                key = (rec["model"], rec["mix_type"], int(rec["mixture_index"]), int(rec["speaker_slot"]))
                if key not in done_keys:
                    done_keys.add(key)
                    existing_records.append(rec)
        print(f"[Resume] Loaded {len(existing_records)} completed extractions from {jsonl_path}", flush=True)

    all_records = list(existing_records)

    for model_name, ckpt_path in models:
        print("\n" + "=" * 80)
        print(f"EVALUATING MODEL: {model_name} | SHA-256: {manifest[model_name]['sha256'][:16]}... | Device: {args.device}")
        print("=" * 80, flush=True)

        # Build pending mixture tasks for this model
        pending_tasks = []
        n_cpu = os.cpu_count() or 4
        threads_per_worker = max(1, n_cpu // max(1, args.cpu_workers)) if args.device == "cpu" and args.cpu_workers > 1 else 0

        for mt in args.mix_types:
            meta_csv = sanada_base / "Org_Fsd_Mix" / mt / "test" / "metadata.csv"
            df = pd.read_csv(meta_csv)
            n_mix = len(df) if args.max_mixtures <= 0 else min(args.max_mixtures, len(df))
            for i in range(n_mix):
                row = df.iloc[i]
                spk_labels = json.loads(row["speaker_labels"])
                pending_slots = [
                    s_idx for s_idx in range(len(spk_labels))
                    if (model_name, mt, i, s_idx) not in done_keys
                ]
                if pending_slots:
                    pending_tasks.append(
                        (
                            model_name,
                            str(ckpt_path),
                            str(datasets_dir),
                            mt,
                            i,
                            row["mixture_path"],
                            row["speaker_labels"],
                            row["source_files"],
                            args.use_vad,
                            threads_per_worker,
                            pending_slots,
                        )
                    )

        if not pending_tasks:
            print(f"[Skip] All requested targets already completed for {model_name}.", flush=True)
            continue

        print(f"[Queue] {len(pending_tasks)} mixtures pending for {model_name}...", flush=True)
        t_start = time.perf_counter()

        fail_path = out_dir / "eval_failures.jsonl"
        progress_path = out_dir / "eval_progress.log"

        if args.device == "cpu" and args.cpu_workers > 1:
            with ProcessPoolExecutor(max_workers=args.cpu_workers) as executor:
                future_to_meta = {executor.submit(eval_mixture_task, t): (t[3], t[4]) for t in pending_tasks}
                completed_mix = 0
                with open(jsonl_path, "a", encoding="utf-8") as jf, open(fail_path, "a", encoding="utf-8") as ff, open(progress_path, "a", encoding="utf-8") as pf:
                    for fut in as_completed(future_to_meta):
                        mt_f, mix_f = future_to_meta[fut]
                        try:
                            recs = fut.result()
                            for r in recs:
                                jf.write(json.dumps(r) + "\n")
                                all_records.append(r)
                            jf.flush()
                        except Exception as exc:
                            err_rec = {"model": model_name, "mix_type": mt_f, "mixture_index": mix_f, "error": str(exc)}
                            ff.write(json.dumps(err_rec) + "\n")
                            ff.flush()
                            print(f"  [ERROR] {model_name} {mt_f} mix={mix_f}: {exc}", flush=True)
                        completed_mix += 1
                        if completed_mix % 5 == 0 or completed_mix == len(pending_tasks):
                            elapsed = time.perf_counter() - t_start
                            msg = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{model_name}] {completed_mix}/{len(pending_tasks)} mixtures done ({elapsed:.1f}s) | total_records={len(all_records)}"
                            print(" ", msg, flush=True)
                            pf.write(msg + "\n")
                            pf.flush()
                        if completed_mix % 25 == 0:
                            write_summaries(all_records, models, manifest, args, out_dir)
        else:
            engine = USEFInferenceEngine(checkpoint_path=str(ckpt_path), device=args.device)
            with open(jsonl_path, "a", encoding="utf-8") as jf:
                for idx_t, task in enumerate(pending_tasks, 1):
                    (
                        _,
                        _,
                        datasets_dir_str,
                        mt,
                        mix_idx,
                        mix_rel,
                        spk_labels_json,
                        src_files_json,
                        use_vad,
                        _,
                        pending_slots,
                    ) = task
                    mix_path = resolve_sanada_path(datasets_dir, mix_rel)
                    spk_labels = json.loads(spk_labels_json)
                    src_files = json.loads(src_files_json)
                    N = len(spk_labels)
                    gains = [1.0] + [ATTEN_3DB] * (N - 1)
                    mix_16k, _ = load_audio_wav(str(mix_path))
                    sources_16k = [load_audio_wav(str(resolve_sanada_path(datasets_dir, sf)))[0] for sf in src_files]

                    for s_idx in pending_slots:
                        target_spk = spk_labels[s_idx]
                        clean_target_path = resolve_sanada_path(datasets_dir, src_files[s_idx])
                        ref_path = find_heldout_reference(datasets_dir, target_spk, clean_target_path)
                        ref_16k, _ = load_audio_wav(str(ref_path))

                        true_interf_16k = torch.zeros_like(sources_16k[s_idx])
                        for j in range(N):
                            if j != s_idx:
                                true_interf_16k = true_interf_16k + gains[j] * sources_16k[j]

                        est_16k = engine.extract_from_tensors(mix_16k, ref_16k, use_vad=use_vad)
                        m = compute_projection_metrics(
                            est=est_16k,
                            mix=mix_16k,
                            target=sources_16k[s_idx],
                            true_interf=true_interf_16k,
                            target_gain=gains[s_idx],
                        )
                        r = {
                            "model": model_name,
                            "mix_type": mt,
                            "num_speakers": N,
                            "mixture_index": mix_idx,
                            "mixture_file": mix_path.name,
                            "speaker_slot": s_idx,
                            "target_speaker": target_spk,
                            "target_file": clean_target_path.name,
                            "reference_file": ref_path.name,
                            **{k: round(v, 5) for k, v in m.items()},
                        }
                        jf.write(json.dumps(r) + "\n")
                        all_records.append(r)
                    jf.flush()
                    if idx_t % 5 == 0 or idx_t == len(pending_tasks):
                        elapsed = time.perf_counter() - t_start
                        print(f"  [{model_name}] {idx_t}/{len(pending_tasks)} mixtures done ({elapsed:.1f}s)", flush=True)

    write_summaries(all_records, models, manifest, args, out_dir)


if __name__ == "__main__":
    main()
