import os
import sys
import json
import time
from pathlib import Path
from typing import List, Dict, Any, Optional
import numpy as np
import pandas as pd
import torch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

from inference import USEFInferenceEngine, load_audio_wav, save_audio_wav, compute_sisnr

def find_reference_file(datasets_dir: Path, speaker_label: str, exclude_file: Path) -> Path:
    """Finds a clean enrollment reference audio for the target speaker."""
    candidate_dirs = [
        datasets_dir / "SANADA" / "Multichannel4SpeakersTrim" / "test" / speaker_label,
        datasets_dir / "SANADA" / "Multichannel4SpeakersTrim" / "val" / speaker_label,
        datasets_dir / "SANADA" / "Multichannel4SpeakersTrim" / "train" / speaker_label,
        datasets_dir / "SANADA" / "Multichannel9SpeakersTrim" / "test" / speaker_label,
        datasets_dir / "SANADA" / "Multichannel9SpeakersTrim" / "val" / speaker_label,
        datasets_dir / "SANADA" / "Multichannel9SpeakersTrim" / "train" / speaker_label,
    ]
    for c_dir in candidate_dirs:
        if c_dir.exists():
            wav_files = sorted(list(c_dir.glob("*.wav")))
            for w in wav_files:
                if w.resolve() != exclude_file.resolve():
                    return w
    raise FileNotFoundError(f"Could not find valid reference audio for speaker: {speaker_label}")

def compare_baseline_and_finetuned(
    baseline_ckpt: Optional[Path] = None,
    finetuned_ckpt: Optional[Path] = None,
    num_samples: int = 10,
    device: Optional[str] = None,
    datasets_dir: Optional[Path] = None,
    use_vad: bool = False,
    mix_type: str = "Org_Mix_2_Sounds",
) -> Dict[str, Any]:
    """
    Evaluates both the Baseline and Fine-tuned models on identical, untouched
    SANADA test set mixtures and outputs full statistical comparisons.
    Supports optional Voice Activity Detection (VAD) on enrollment references.
    """
    if datasets_dir is None:
        datasets_dir = PROJECT_ROOT / "datasets"
    else:
        datasets_dir = Path(datasets_dir).resolve()

    metadata_path = datasets_dir / "SANADA" / "Org_Fsd_Mix" / mix_type / "test" / "metadata.csv"

    if baseline_ckpt is None:
        baseline_ckpt = PROJECT_ROOT / "pretrained_model" / "usef_tfgridnet_wsj02mix.pth.tar"
    if finetuned_ckpt is None:
        finetuned_ckpt = PROJECT_ROOT / "experiments" / "fine_tuned" / "best_sanada_usef.pt"

    output_base_dir = PROJECT_ROOT / "outputs" / "extracted_audio" / "baseline"
    output_ft_dir = PROJECT_ROOT / "outputs" / "extracted_audio" / "fine_tuned"
    output_base_dir.mkdir(parents=True, exist_ok=True)
    output_ft_dir.mkdir(parents=True, exist_ok=True)

    results_dir = PROJECT_ROOT / "outputs" / "evaluation_results"
    results_dir.mkdir(parents=True, exist_ok=True)

    df = pd.read_csv(metadata_path)
    if num_samples <= 0 or num_samples > len(df):
        total_to_eval = len(df)
    else:
        total_to_eval = num_samples

    print("=" * 80)
    print("COMPARATIVE EVALUATION: BASELINE VS. FINE-TUNED MODEL")
    print(f"Untouched Test Set: {metadata_path}")
    print(f"Evaluating {total_to_eval} mixture samples ({total_to_eval * 2} target speaker extractions)...")
    print(f"Baseline Checkpoint:   {baseline_ckpt.name}")
    print(f"Fine-tuned Checkpoint: {finetuned_ckpt.name}")
    print("=" * 80)

    print("\n[Loading Models]...")
    engine_base = USEFInferenceEngine(checkpoint_path=str(baseline_ckpt), device=device)
    engine_ft = USEFInferenceEngine(checkpoint_path=str(finetuned_ckpt), device=device)

    records = []

    for i in range(total_to_eval):
        row = df.iloc[i]
        mix_rel = row["mixture_path"]
        mix_path = datasets_dir / mix_rel
        spk_labels = json.loads(row["speaker_labels"])
        src_files = json.loads(row["source_files"])

        mix_tensor, _ = load_audio_wav(str(mix_path))
        mix_out = output_ft_dir / f"test_{i+1:02d}_mix_16k.wav"
        save_audio_wav(str(mix_out), mix_tensor, 16000)

        for spk_idx, target_spk in enumerate(spk_labels):
            clean_target_path = datasets_dir / src_files[spk_idx]
            clean_target_tensor, _ = load_audio_wav(str(clean_target_path))

            ref_path = find_reference_file(datasets_dir, target_spk, clean_target_path)
            ref_tensor, _ = load_audio_wav(str(ref_path))

            target_out = output_ft_dir / f"test_{i+1:02d}_{target_spk}_clean_16k.wav"
            ref_out = output_ft_dir / f"test_{i+1:02d}_{target_spk}_ref_16k.wav"
            save_audio_wav(str(target_out), clean_target_tensor, 16000)
            save_audio_wav(str(ref_out), ref_tensor, 16000)

            # Baseline inference
            ext_base = engine_base.extract_from_tensors(mix_tensor, ref_tensor, use_vad=use_vad)
            ext_base_out = output_base_dir / f"test_{i+1:02d}_{target_spk}_baseline_16k.wav"
            save_audio_wav(str(ext_base_out), ext_base, 16000)

            # Fine-tuned inference
            ext_ft = engine_ft.extract_from_tensors(mix_tensor, ref_tensor, use_vad=use_vad)
            ext_ft_out = output_ft_dir / f"test_{i+1:02d}_{target_spk}_finetuned_16k.wav"
            save_audio_wav(str(ext_ft_out), ext_ft, 16000)

            # Metrics
            in_sisnr = compute_sisnr(mix_tensor, clean_target_tensor)
            base_sisnr = compute_sisnr(ext_base, clean_target_tensor)
            ft_sisnr = compute_sisnr(ext_ft, clean_target_tensor)

            base_sisnri = base_sisnr - in_sisnr
            ft_sisnri = ft_sisnr - in_sisnr
            delta_gain = ft_sisnri - base_sisnri

            item = {
                "test_id": i + 1,
                "mixture": mix_path.name,
                "target_speaker": target_spk,
                "input_sisnr_db": round(in_sisnr, 2),
                "baseline_sisnr_db": round(base_sisnr, 2),
                "baseline_sisnri_db": round(base_sisnri, 2),
                "finetuned_sisnr_db": round(ft_sisnr, 2),
                "finetuned_sisnri_db": round(ft_sisnri, 2),
                "delta_improvement_db": round(delta_gain, 2),
                "mixture_wav": str(mix_out),
                "target_clean_wav": str(target_out),
                "reference_wav": str(ref_out),
                "baseline_extracted_wav": str(ext_base_out),
                "finetuned_extracted_wav": str(ext_ft_out)
            }
            records.append(item)

            print(f"Test [{i+1:02d}/{total_to_eval:02d}] {target_spk:15s} | In: {in_sisnr:5.2f} dB | Base: {base_sisnri:+5.2f} dB | Fine-tuned: {ft_sisnri:+5.2f} dB | Delta: {delta_gain:+5.2f} dB")

    # Statistical Aggregation
    base_gains = [r["baseline_sisnri_db"] for r in records]
    ft_gains = [r["finetuned_sisnri_db"] for r in records]
    deltas = [r["delta_improvement_db"] for r in records]

    stats = {
        "num_test_samples": len(records),
        "baseline": {
            "mean_sisnri_db": round(float(np.mean(base_gains)), 2),
            "median_sisnri_db": round(float(np.median(base_gains)), 2),
            "std_sisnri_db": round(float(np.std(base_gains)), 2),
            "max_sisnri_db": round(float(np.max(base_gains)), 2),
            "min_sisnri_db": round(float(np.min(base_gains)), 2),
        },
        "fine_tuned": {
            "mean_sisnri_db": round(float(np.mean(ft_gains)), 2),
            "median_sisnri_db": round(float(np.median(ft_gains)), 2),
            "std_sisnri_db": round(float(np.std(ft_gains)), 2),
            "max_sisnri_db": round(float(np.max(ft_gains)), 2),
            "min_sisnri_db": round(float(np.min(ft_gains)), 2),
        },
        "net_improvement": {
            "mean_delta_db": round(float(np.mean(deltas)), 2),
            "median_delta_db": round(float(np.median(deltas)), 2),
            "std_delta_db": round(float(np.std(deltas)), 2),
            "max_delta_db": round(float(np.max(deltas)), 2),
        },
        "samples": records
    }

    # Save JSON and CSV
    json_path = results_dir / "comparison_baseline_vs_finetuned.json"
    with open(json_path, "w") as f:
        json.dump(stats, f, indent=2)

    csv_path = results_dir / "comparison_baseline_vs_finetuned.csv"
    pd.DataFrame(records).to_csv(csv_path, index=False)

    print("\n" + "=" * 80)
    print("COMPARISON SUMMARY ACROSS ALL TEST SAMPLES")
    print(f"Total Extractions Evaluated: {len(records)}")
    print(f"Baseline Mean SI-SNRi:   {stats['baseline']['mean_sisnri_db']:+6.2f} dB (Median: {stats['baseline']['median_sisnri_db']:+6.2f} dB, Std: {stats['baseline']['std_sisnri_db']:5.2f} dB)")
    print(f"Fine-tuned Mean SI-SNRi: {stats['fine_tuned']['mean_sisnri_db']:+6.2f} dB (Median: {stats['fine_tuned']['median_sisnri_db']:+6.2f} dB, Std: {stats['fine_tuned']['std_sisnri_db']:5.2f} dB)")
    print(f"Average Delta Gain:      {stats['net_improvement']['mean_delta_db']:+6.2f} dB (Max Gain: {stats['net_improvement']['max_delta_db']:+6.2f} dB)")
    print(f"Reports saved to:")
    print(f" - {json_path}")
    print(f" - {csv_path}")
    print("=" * 80)

    return stats

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Evaluate USEF-TFGridNet models on SANADA test set")
    parser.add_argument("--finetuned-checkpoint", "--checkpoint", "-c", type=str, default=None,
                        help="Path to fine-tuned checkpoint (default: experiments/fine_tuned/best_sanada_usef.pt)")
    parser.add_argument("--baseline-checkpoint", "-b", type=str, default=None,
                        help="Path to baseline checkpoint (default: pretrained_model/usef_tfgridnet_wsj02mix.pth.tar)")
    parser.add_argument("--num-samples", "-n", type=int, default=10,
                        help="Number of test mixture samples to evaluate (0 = all 100 test mixtures / 200 speaker extractions, default: 10)")
    parser.add_argument("--device", "-d", type=str, default=None,
                        help="Device to use ('cuda', 'cuda:0', 'cpu', default: auto-detect)")
    parser.add_argument("--datasets-dir", type=str, default=None,
                        help="Path to datasets folder containing SANADA (default: datasets/)")
    parser.add_argument("--use-vad", action="store_true",
                        help="Apply energy-based VAD to strip silent frames from reference audio")
    parser.add_argument("--mix-type", type=str, default="Org_Mix_2_Sounds",
                        choices=["Org_Mix_2_Sounds", "Org_Mix_4_Sounds", "Org_Mix_9_Sounds"],
                        help="Test mixture partition to evaluate (default: Org_Mix_2_Sounds)")
    args = parser.parse_args()

    ft_path = Path(args.finetuned_checkpoint) if args.finetuned_checkpoint else None
    base_path = Path(args.baseline_checkpoint) if args.baseline_checkpoint else None
    ds_path = Path(args.datasets_dir) if args.datasets_dir else None

    compare_baseline_and_finetuned(
        baseline_ckpt=base_path,
        finetuned_ckpt=ft_path,
        num_samples=args.num_samples,
        device=args.device,
        datasets_dir=ds_path,
        use_vad=args.use_vad,
        mix_type=args.mix_type,
    )
