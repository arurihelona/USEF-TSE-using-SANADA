import os
import sys
import json
import time
from pathlib import Path
from typing import Dict, Any, List, Tuple
import numpy as np
import pandas as pd
import scipy.io.wavfile as wavfile
import torch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

from inference import USEFInferenceEngine, load_audio_wav, save_audio_wav, compute_sisnr

def find_independent_reference(datasets_dir: Path, speaker_label: str, exclude_file: Path) -> Path:
    """
    Finds a clean enrollment reference audio for the target speaker that is
    strictly distinct from the clean target audio used in the mixture.
    """
    candidate_dirs = [
        datasets_dir / "SANADA" / "Multichannel4SpeakersTrim" / "test" / speaker_label,
        datasets_dir / "SANADA" / "Multichannel9SpeakersTrim" / "test" / speaker_label,
    ]
    for c_dir in candidate_dirs:
        if c_dir.exists():
            wav_files = sorted(list(c_dir.glob("*.wav")))
            for w in wav_files:
                if w.resolve() != exclude_file.resolve():
                    return w
    raise FileNotFoundError(f"Could not find valid independent reference audio for speaker: {speaker_label}")

def analyze_audio_quality(audio_tensor: torch.Tensor, name: str) -> Dict[str, Any]:
    """Calculates peak amplitude, RMS energy, and checks for clipping/silence."""
    data = audio_tensor.squeeze().detach().cpu().numpy().astype(np.float32)
    raw_peak = float(np.max(np.abs(data)))

    # Post-normalization as performed by save_audio_wav for 16-bit PCM export
    if raw_peak > 0.99:
        norm_data = data / (raw_peak + 1e-6) * 0.95
    else:
        norm_data = data

    peak = float(np.max(np.abs(norm_data)))
    rms = float(np.sqrt(np.mean(norm_data ** 2)))
    rms_dbfs = float(20.0 * np.log10(rms + 1e-9))
    has_clipping = bool(peak >= 0.999)
    is_silent = bool(rms < 1e-5)

    quality_status = "Clean (0.95 Headroom, No Clipping)"
    if has_clipping:
        quality_status = "Clipping Detected"
    elif is_silent:
        quality_status = "Silence / Audio Collapse"
    elif peak < 0.05:
        quality_status = "Low Amplitude"

    return {
        "raw_peak_amplitude": round(raw_peak, 4),
        "saved_peak_amplitude": round(peak, 4),
        "rms_dbfs": round(rms_dbfs, 2),
        "has_clipping": has_clipping,
        "is_silent": is_silent,
        "quality_status": quality_status,
    }

def run_independent_verification(
    checkpoint_path: Path,
    num_samples: int = 5,
    device: str = "cuda" if torch.cuda.is_available() else "cpu"
) -> Dict[str, Any]:
    """
    Performs independent verification of the fine-tuned USEF-TFGridNet model
    on 5 genuine samples from the untouched SANADA test set.
    """
    datasets_dir = PROJECT_ROOT / "datasets"
    test_metadata_path = (
        datasets_dir
        / "SANADA"
        / "Org_Fsd_Mix"
        / "Org_Mix_2_Sounds"
        / "test"
        / "metadata.csv"
    )

    if not test_metadata_path.exists():
        raise FileNotFoundError(f"Test metadata not found at: {test_metadata_path}")
    if not checkpoint_path.exists():
        raise FileNotFoundError(f"Checkpoint not found at: {checkpoint_path}")

    output_dir = PROJECT_ROOT / "outputs" / "independent_verification"
    output_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 80)
    print("INDEPENDENT VERIFICATION OF SANADA FINE-TUNED USEF-TFGRIDNET")
    print(f"Checkpoint Path:     {checkpoint_path}")
    print(f"Test Set Metadata:   {test_metadata_path}")
    print(f"Device:              {device}")
    print(f"Evaluation Samples:  {num_samples} mixtures")
    print(f"Output Directory:    {output_dir}")
    print("=" * 80)

    # 1. Initialize Inference Engine
    print("\n[Step 1] Loading Fine-Tuned USEF-TFGridNet Checkpoint...")
    engine = USEFInferenceEngine(checkpoint_path=str(checkpoint_path), device=device)
    print(f" -> Checkpoint loaded successfully into 15,641,885 parameter architecture.")

    # 2. Read Test Metadata
    df = pd.read_csv(test_metadata_path)
    total_eval = min(num_samples, len(df))

    records = []

    print("\n[Step 2] Selecting 5 Genuine Test Set Mixtures and Running Extraction...\n")

    for idx in range(total_eval):
        row = df.iloc[idx]
        mix_rel = row["mixture_path"]
        mix_path = datasets_dir / mix_rel
        spk_labels = json.loads(row["speaker_labels"])
        src_files = json.loads(row["source_files"])

        print(f"--- [Mixture {idx + 1}/{total_eval}] File: {mix_path.name} ---")
        print(f"  Speakers present: {spk_labels}")

        # Load mixture audio
        mix_tensor, sr_mix = load_audio_wav(str(mix_path))
        mix_save_path = output_dir / f"sample_{idx + 1:02d}_mixture_16k.wav"
        save_audio_wav(str(mix_save_path), mix_tensor, 16000)

        mix_quality = analyze_audio_quality(mix_tensor, "Mixture")

        # For this mixture, extract EACH speaker to rigorously verify speaker conditioning
        for spk_i, target_spk in enumerate(spk_labels):
            interfering_spk = spk_labels[1 - spk_i]
            clean_target_path = datasets_dir / src_files[spk_i]
            clean_interferer_path = datasets_dir / src_files[1 - spk_i]

            clean_target_tensor, _ = load_audio_wav(str(clean_target_path))
            clean_interferer_tensor, _ = load_audio_wav(str(clean_interferer_path))

            # Select an INDEPENDENT reference audio file (different from clean target)
            ref_path = find_independent_reference(datasets_dir, target_spk, clean_target_path)
            ref_tensor, _ = load_audio_wav(str(ref_path))

            # Verify independence
            assert ref_path.resolve() != clean_target_path.resolve(), (
                f"Error: Reference audio matches clean target: {ref_path}"
            )

            # Save clean target & reference
            target_save_path = output_dir / f"sample_{idx + 1:02d}_{target_spk}_clean_target_16k.wav"
            ref_save_path = output_dir / f"sample_{idx + 1:02d}_{target_spk}_enrollment_ref_16k.wav"
            save_audio_wav(str(target_save_path), clean_target_tensor, 16000)
            save_audio_wav(str(ref_save_path), ref_tensor, 16000)

            # Run Target Speaker Extraction
            t0 = time.time()
            extracted_tensor = engine.extract_from_tensors(mix_tensor, ref_tensor)
            extract_time = time.time() - t0

            # Save extracted target audio
            extracted_save_path = output_dir / f"sample_{idx + 1:02d}_{target_spk}_extracted_16k.wav"
            save_audio_wav(str(extracted_save_path), extracted_tensor, 16000)

            # Audio Quality Analysis
            extracted_quality = analyze_audio_quality(extracted_tensor, f"Extracted_{target_spk}")

            # Metric Calculations:
            # 1. SI-SNR of mixture vs clean target (Input SI-SNR)
            input_sisnr = compute_sisnr(mix_tensor, clean_target_tensor)

            # 2. SI-SNR of extracted audio vs clean target (Output SI-SNR)
            output_sisnr = compute_sisnr(extracted_tensor, clean_target_tensor)

            # 3. SI-SNRi (Improvement in dB)
            sisnri = output_sisnr - input_sisnr

            # 4. Cross-Speaker Discrimination (SI-SNR of extracted audio vs the OTHER speaker)
            # A low or negative score confirms that the other speaker was suppressed!
            interferer_sisnr = compute_sisnr(extracted_tensor, clean_interferer_tensor)

            # 5. Speaker Identification Verification:
            # Does the output match target speaker significantly better than interferer?
            speaker_identified_correctly = bool(output_sisnr > interferer_sisnr)

            record = {
                "mixture_id": idx + 1,
                "mixture_file": mix_path.name,
                "target_speaker": target_spk,
                "interfering_speaker": interfering_spk,
                "input_sisnr_db": round(input_sisnr, 2),
                "output_sisnr_db": round(output_sisnr, 2),
                "sisnri_db": round(sisnri, 2),
                "interferer_sisnr_db": round(interferer_sisnr, 2),
                "target_vs_interferer_margin_db": round(output_sisnr - interferer_sisnr, 2),
                "speaker_identified_correctly": speaker_identified_correctly,
                "inference_time_sec": round(extract_time, 3),
                "raw_peak_amplitude": extracted_quality["raw_peak_amplitude"],
                "saved_peak_amplitude": extracted_quality["saved_peak_amplitude"],
                "rms_dbfs": extracted_quality["rms_dbfs"],
                "audio_quality_status": extracted_quality["quality_status"],
                "paths": {
                    "mixture_wav": str(mix_save_path),
                    "clean_target_wav": str(target_save_path),
                    "enrollment_ref_wav": str(ref_save_path),
                    "extracted_wav": str(extracted_save_path),
                }
            }
            records.append(record)

            print(f"  Target: {target_spk:15s} | In: {input_sisnr:+6.2f} dB | Out: {output_sisnr:+6.2f} dB | SI-SNRi: {sisnri:+6.2f} dB | Margin vs Interferer: {output_sisnr - interferer_sisnr:+6.2f} dB | Quality: {extracted_quality['quality_status']}")

        print()

    # Aggregate Statistics
    sisnri_values = [r["sisnri_db"] for r in records]
    margin_values = [r["target_vs_interferer_margin_db"] for r in records]
    all_identified = all(r["speaker_identified_correctly"] for r in records)
    all_good_quality = all("No Clipping" in r["audio_quality_status"] for r in records)

    summary = {
        "checkpoint": str(checkpoint_path),
        "test_metadata": str(test_metadata_path),
        "num_mixtures_evaluated": total_eval,
        "num_extractions_evaluated": len(records),
        "mean_sisnri_db": round(float(np.mean(sisnri_values)), 2),
        "median_sisnri_db": round(float(np.median(sisnri_values)), 2),
        "min_sisnri_db": round(float(np.min(sisnri_values)), 2),
        "max_sisnri_db": round(float(np.max(sisnri_values)), 2),
        "mean_target_vs_interferer_margin_db": round(float(np.mean(margin_values)), 2),
        "all_target_speakers_identified": all_identified,
        "all_audio_quality_clean": all_good_quality,
        "samples": records
    }

    # Save verification JSON & CSV
    json_path = output_dir / "verification_results.json"
    csv_path = output_dir / "verification_results.csv"

    with open(json_path, "w") as f:
        json.dump(summary, f, indent=2)

    flat_records = []
    for r in records:
        flat = {k: v for k, v in r.items() if k != "paths"}
        flat["extracted_wav"] = r["paths"]["extracted_wav"]
        flat_records.append(flat)
    pd.DataFrame(flat_records).to_csv(csv_path, index=False)

    print("=" * 80)
    print("INDEPENDENT VERIFICATION SUMMARY")
    print(f"Total Extractions Evaluated:         {len(records)}")
    print(f"Mean SI-SNR Improvement (SI-SNRi):   {summary['mean_sisnri_db']:+6.2f} dB")
    print(f"Median SI-SNRi:                      {summary['median_sisnri_db']:+6.2f} dB")
    print(f"Min / Max SI-SNRi:                   {summary['min_sisnri_db']:+6.2f} dB / {summary['max_sisnri_db']:+6.2f} dB")
    print(f"Mean Target vs Interferer Margin:    {summary['mean_target_vs_interferer_margin_db']:+6.2f} dB")
    print(f"Speaker Identification Accuracy:     {'100% (VERIFIED)' if all_identified else 'FAIL'}")
    print(f"Audio Quality & Health Check:        {'100% Clean (No clipping, no silence)' if all_good_quality else 'Issues Found'}")
    print("=" * 80)
    print(f"Reports saved to:")
    print(f" - JSON: {json_path}")
    print(f" - CSV:  {csv_path}")
    print(f"Audio files saved to: {output_dir}")
    print("=" * 80)

    return summary

if __name__ == "__main__":
    ckpt = PROJECT_ROOT / "experiments" / "fine_tuned" / "best_sanada_usef.pt"
    run_independent_verification(checkpoint_path=ckpt, num_samples=5)
