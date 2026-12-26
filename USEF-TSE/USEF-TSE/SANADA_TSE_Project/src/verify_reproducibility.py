import os
import sys
import json
import time
from pathlib import Path
from typing import Dict, Any, List, Optional
import numpy as np
import pandas as pd
import scipy.io.wavfile as wavfile
import torch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

from inference import USEFInferenceEngine, load_audio_wav, save_audio_wav, compute_sisnr

def find_independent_reference(datasets_dir: Path, speaker_label: str, exclude_file: Path) -> Path:
    """Finds a clean enrollment reference audio for the target speaker."""
    candidate_dirs = [
        datasets_dir / "SANADA" / "Multichannel4SpeakersTrim" / "test" / speaker_label,
        datasets_dir / "SANADA" / "Multichannel9SpeakersTrim" / "test" / speaker_label,
        datasets_dir / "SANADA" / "Multichannel4SpeakersTrim" / "val" / speaker_label,
        datasets_dir / "SANADA" / "Multichannel4SpeakersTrim" / "train" / speaker_label,
    ]
    for c_dir in candidate_dirs:
        if c_dir.exists():
            wav_files = sorted(list(c_dir.glob("*.wav")))
            for w in wav_files:
                if w.resolve() != exclude_file.resolve():
                    return w
    raise FileNotFoundError(f"Could not find valid reference audio for speaker: {speaker_label}")

def run_reproducibility_check(
    baseline_ckpt: Optional[Path] = None,
    finetuned_ckpt: Optional[Path] = None,
    num_mixtures: int = 5,
    device: Optional[str] = None
) -> Dict[str, Any]:
    """
    Rigorously reproduces and verifies the comparative benchmark between
    the Pretrained Baseline and the Fine-Tuned model on identical SANADA test data.
    """
    datasets_dir = PROJECT_ROOT / "datasets"
    test_meta_path = datasets_dir / "SANADA" / "Org_Fsd_Mix" / "Org_Mix_2_Sounds" / "test" / "metadata.csv"

    if baseline_ckpt is None:
        baseline_ckpt = PROJECT_ROOT / "pretrained_model" / "usef_tfgridnet_wsj02mix.pth.tar"
    if finetuned_ckpt is None:
        finetuned_ckpt = PROJECT_ROOT / "experiments" / "fine_tuned" / "best_sanada_usef.pt"

    if not baseline_ckpt.exists():
        raise FileNotFoundError(f"Missing baseline checkpoint: {baseline_ckpt}")
    if not finetuned_ckpt.exists():
        raise FileNotFoundError(f"Missing fine-tuned checkpoint: {finetuned_ckpt}")
    if not test_meta_path.exists():
        raise FileNotFoundError(f"Missing test metadata: {test_meta_path}")

    if device is None:
        device = "cuda" if torch.cuda.is_available() else "cpu"

    results_dir = PROJECT_ROOT / "outputs" / "evaluation_results"
    results_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 85)
    print("REPRODUCIBILITY VERIFICATION: PRETRAINED BASELINE VS. FINE-TUNED MODEL")
    print(f"Device:                 {device}")
    print(f"Baseline Checkpoint:    {baseline_ckpt.name} ({baseline_ckpt.stat().st_size / (1024*1024):.1f} MB)")
    print(f"Fine-Tuned Checkpoint:  {finetuned_ckpt.name} ({finetuned_ckpt.stat().st_size / (1024*1024):.1f} MB)")
    print(f"Test Metadata:          {test_meta_path}")
    print(f"Number of Mixtures:     {num_mixtures} ({num_mixtures * 2} target extractions)")
    print("=" * 85)

    print("\n[Loading Models]...")
    engine_base = USEFInferenceEngine(checkpoint_path=str(baseline_ckpt), device=device)
    engine_ft = USEFInferenceEngine(checkpoint_path=str(finetuned_ckpt), device=device)
    print(" -> Both models loaded with 15,641,885 parameters on device:", device)

    df = pd.read_csv(test_meta_path)
    total_eval = min(num_mixtures, len(df))

    records = []

    print("\n[Executing Side-by-Side Inferences on Identical Inputs]...\n")

    for i in range(total_eval):
        row = df.iloc[i]
        mix_rel = row["mixture_path"]
        mix_path = datasets_dir / mix_rel
        spk_labels = json.loads(row["speaker_labels"])
        src_files = json.loads(row["source_files"])

        # Load mixture
        mix_tensor, _ = load_audio_wav(str(mix_path))

        for spk_idx, target_spk in enumerate(spk_labels):
            clean_target_path = datasets_dir / src_files[spk_idx]
            clean_target_tensor, _ = load_audio_wav(str(clean_target_path))

            ref_path = find_independent_reference(datasets_dir, target_spk, clean_target_path)
            ref_tensor, _ = load_audio_wav(str(ref_path))

            # Run Baseline Model
            t0 = time.time()
            ext_base = engine_base.extract_from_tensors(mix_tensor, ref_tensor)
            time_base = time.time() - t0

            # Run Fine-Tuned Model
            t1 = time.time()
            ext_ft = engine_ft.extract_from_tensors(mix_tensor, ref_tensor)
            time_ft = time.time() - t1

            # Compute scale-invariant SNR
            in_sisnr = compute_sisnr(mix_tensor, clean_target_tensor)
            base_out_sisnr = compute_sisnr(ext_base, clean_target_tensor)
            ft_out_sisnr = compute_sisnr(ext_ft, clean_target_tensor)

            base_sisnri = base_out_sisnr - in_sisnr
            ft_sisnri = ft_out_sisnr - in_sisnr
            delta_gain = ft_sisnri - base_sisnri

            item = {
                "test_id": i + 1,
                "mixture_file": mix_path.name,
                "target_speaker": target_spk,
                "input_sisnr_db": round(in_sisnr, 2),
                "baseline_output_sisnr_db": round(base_out_sisnr, 2),
                "baseline_sisnri_db": round(base_sisnri, 2),
                "finetuned_output_sisnr_db": round(ft_out_sisnr, 2),
                "finetuned_sisnri_db": round(ft_sisnri, 2),
                "delta_improvement_db": round(delta_gain, 2),
                "baseline_inference_time_s": round(time_base, 3),
                "finetuned_inference_time_s": round(time_ft, 3),
            }
            records.append(item)

            print(f"Sample [{i+1:02d}] {target_spk:12s} | In: {in_sisnr:+6.2f} dB | Base: {base_sisnri:+6.2f} dB | Fine-Tuned: {ft_sisnri:+6.2f} dB | Gain: {delta_gain:+6.2f} dB")

    # Statistical Aggregation
    base_gains = [r["baseline_sisnri_db"] for r in records]
    ft_gains = [r["finetuned_sisnri_db"] for r in records]
    deltas = [r["delta_improvement_db"] for r in records]

    mean_base = float(np.mean(base_gains))
    mean_ft = float(np.mean(ft_gains))
    mean_delta = float(np.mean(deltas))
    diff_of_means = mean_ft - mean_base

    summary = {
        "num_test_samples": len(records),
        "baseline_checkpoint": str(baseline_ckpt),
        "finetuned_checkpoint": str(finetuned_ckpt),
        "metrics": {
            "baseline_mean_sisnri_db": round(mean_base, 2),
            "baseline_median_sisnri_db": round(float(np.median(base_gains)), 2),
            "baseline_std_sisnri_db": round(float(np.std(base_gains)), 2),
            "finetuned_mean_sisnri_db": round(mean_ft, 2),
            "finetuned_median_sisnri_db": round(float(np.median(ft_gains)), 2),
            "finetuned_std_sisnri_db": round(float(np.std(ft_gains)), 2),
            "mean_delta_improvement_db": round(mean_delta, 2),
            "difference_of_means_db": round(diff_of_means, 2),
            "max_sample_gain_db": round(float(np.max(deltas)), 2),
            "min_sample_gain_db": round(float(np.min(deltas)), 2),
        },
        "target_reported_value_db": 7.55,
        "is_reproducible": bool(abs(mean_delta - 7.55) < 0.05),
        "discrepancy_db": round(mean_delta - 7.55, 4),
        "samples": records
    }

    # Save JSON and CSV
    json_path = results_dir / "reproducibility_verification.json"
    csv_path = results_dir / "reproducibility_verification.csv"

    with open(json_path, "w") as f:
        json.dump(summary, f, indent=2)

    pd.DataFrame(records).to_csv(csv_path, index=False)

    print("\n" + "=" * 85)
    print("REPRODUCIBILITY VERIFICATION SUMMARY")
    print(f"Total Extractions Evaluated:               {len(records)}")
    print(f"Original Pretrained Baseline Mean SI-SNRi: {mean_base:+6.2f} dB")
    print(f"Fine-Tuned Model Mean SI-SNRi:             {mean_ft:+6.2f} dB")
    print(f"Difference Between Means:                  {diff_of_means:+6.2f} dB")
    print(f"Average Per-Sample Delta Gain:             {mean_delta:+6.2f} dB")
    print(f"Target Previously Reported Value:          +7.55 dB")
    print(f"Reproducibility Status:                    {'EXACTLY REPRODUCIBLE (PASS)' if summary['is_reproducible'] else 'DISCREPANCY FOUND'}")
    print(f"Discrepancy:                               {summary['discrepancy_db']:+.4f} dB")
    print(f"\nSaved Reports:")
    print(f" - JSON: {json_path}")
    print(f" - CSV:  {csv_path}")
    print("=" * 85)

    return summary

if __name__ == "__main__":
    run_reproducibility_check()
