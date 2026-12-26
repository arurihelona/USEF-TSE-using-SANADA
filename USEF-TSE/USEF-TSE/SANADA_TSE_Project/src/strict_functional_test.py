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

PROJECT_ROOT = Path(r"D:\3rd_yr_PS\Acoustic_PS\SANADA_final_Project")
BACKEND_DIR = PROJECT_ROOT / "usef tse project" / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from inference import USEFExtractor

def compute_sisnr(x: torch.Tensor, s: torch.Tensor, eps: float = 1e-8) -> float:
    """Scale-Invariant Signal-to-Noise Ratio (SI-SNR) in dB."""
    s = s.to(x.device)
    if x.dim() == 1:
        x = x.unsqueeze(0)
    if s.dim() == 1:
        s = s.unsqueeze(0)
    min_len = min(x.shape[-1], s.shape[-1])
    x = x[:, :min_len]
    s = s[:, :min_len]

    x_zm = x - torch.mean(x, dim=-1, keepdim=True)
    s_zm = s - torch.mean(s, dim=-1, keepdim=True)

    s_norm_sq = torch.sum(s_zm ** 2, dim=-1, keepdim=True) + eps
    t = torch.sum(x_zm * s_zm, dim=-1, keepdim=True) * s_zm / s_norm_sq
    n = x_zm - t

    t_norm = torch.norm(t, dim=-1) + eps
    n_norm = torch.norm(n, dim=-1) + eps

    sisnr_val = 20.0 * torch.log10(t_norm / n_norm)
    return float(sisnr_val.squeeze().cpu().item())

def load_audio_wav(file_path: str) -> Tuple[torch.Tensor, int]:
    sr, data = wavfile.read(file_path)
    if data.ndim > 1:
        data = np.mean(data, axis=1)
    if data.dtype == np.int16:
        float_data = data.astype(np.float32) / 32768.0
    elif data.dtype == np.int32:
        float_data = data.astype(np.float32) / 2147483648.0
    else:
        float_data = data.astype(np.float32)
    return torch.from_numpy(float_data).unsqueeze(0), sr

def find_independent_reference(datasets_dir: Path, speaker_label: str, exclude_file: Path) -> Path:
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

def run_strict_functional_tests():
    print("=" * 80)
    print("  SANADA TARGET SPEAKER EXTRACTION: STRICT FUNCTIONAL TEST SUITE")
    print("=" * 80)

    datasets_dir = PROJECT_ROOT / "datasets"
    meta_path = datasets_dir / "SANADA" / "Org_Fsd_Mix" / "Org_Mix_2_Sounds" / "test" / "metadata.csv"
    df = pd.read_csv(meta_path)

    # 1. Initialize Extractor from usef tse project/backend
    ckpt_path = BACKEND_DIR / "checkpoints" / "best_sanada_usef.pt"
    print(f"\n[1] Initializing Extractor from: {ckpt_path.name}")
    t0_init = time.perf_counter()
    extractor = USEFExtractor(checkpoint_path=str(ckpt_path))
    init_time = time.perf_counter() - t0_init
    print(f"    Status: {extractor.model_status} on {extractor.device} ({init_time:.2f}s)")
    assert extractor.model_status == "ready", "Extractor failed to initialize"

    test_runs = []
    output_dir = PROJECT_ROOT / "outputs" / "strict_functional_tests"
    output_dir.mkdir(parents=True, exist_ok=True)

    # Test 5 genuine mixtures
    num_mixtures = 5
    for mix_idx in range(num_mixtures):
        row = df.iloc[mix_idx]
        mix_rel = row["mixture_path"]
        mix_path = datasets_dir / mix_rel
        spk_labels = eval(row["speaker_labels"])
        src_rel_list = eval(row["source_files"])

        print(f"\n--------------------------------------------------------------------------------")
        print(f"MIXTURE {mix_idx + 1}/{num_mixtures}: {mix_path.name}")
        print(f"  Speakers: {spk_labels}")

        mix_tensor, sr_mix = load_audio_wav(str(mix_path))

        # Test BOTH speakers in the mixture
        for spk_i in range(len(spk_labels)):
            target_spk = spk_labels[spk_i]
            interferer_spk = spk_labels[1 - spk_i]

            clean_target_path = datasets_dir / src_rel_list[spk_i]
            clean_interf_path = datasets_dir / src_rel_list[1 - spk_i]

            # Find SEPARATE independent enrollment reference
            enrollment_ref_path = find_independent_reference(datasets_dir, target_spk, clean_target_path)

            print(f"\n  [Run {len(test_runs) + 1}] Target: {target_spk} (Interferer: {interferer_spk})")
            print(f"    Clean Target Audio:    {clean_target_path.name}")
            print(f"    Independent Reference: {enrollment_ref_path.name}")

            clean_target_tensor, _ = load_audio_wav(str(clean_target_path))
            clean_interf_tensor, _ = load_audio_wav(str(clean_interf_path))

            # Run actual extraction through production extractor
            out_filename = f"strict_test_mix{mix_idx+1}_{target_spk}_extracted.wav"
            out_path = output_dir / out_filename

            t0_extract = time.perf_counter()
            ext_meta = extractor.extract(str(mix_path), str(enrollment_ref_path), str(out_path))
            extract_time = time.perf_counter() - t0_extract

            # Load extracted audio
            ext_tensor, sr_ext = load_audio_wav(str(out_path))

            # Calculate Objective Metrics
            input_sisnr = compute_sisnr(mix_tensor, clean_target_tensor)
            output_sisnr = compute_sisnr(ext_tensor, clean_target_tensor)
            sisnri = output_sisnr - input_sisnr

            # Cross-speaker suppression
            cross_interf_sisnr = compute_sisnr(ext_tensor, clean_interf_tensor)
            discrimination_margin = output_sisnr - cross_interf_sisnr

            # Audio signal quality checks
            data_np = ext_tensor.squeeze().numpy()
            peak_amp = float(np.max(np.abs(data_np)))
            rms_energy = float(np.sqrt(np.mean(data_np ** 2)))
            dur_sec = len(data_np) / sr_ext

            is_silent = bool(rms_energy < 1e-4)
            has_clipping = bool(peak_amp >= 0.999)
            is_corrupt = bool(np.isnan(data_np).any() or np.isinf(data_np).any())
            target_extracted = bool((sisnri > 0.0) and (discrimination_margin > 0.0))

            print(f"    Extraction Latency:     {extract_time:.2f}s (Processing RTF: {extract_time/dur_sec:.2f})")
            print(f"    Input SI-SNR:           {input_sisnr:+.2f} dB")
            print(f"    Output SI-SNR:          {output_sisnr:+.2f} dB")
            print(f"    SI-SNRi Gain:           {sisnri:+.2f} dB")
            print(f"    Interferer Cross-SNR:   {cross_interf_sisnr:+.2f} dB")
            print(f"    Discrimination Margin:  {discrimination_margin:+.2f} dB (Positive = Target cleanly dominant)")
            print(f"    Signal Quality:         SR={sr_ext}Hz | Dur={dur_sec:.2f}s | Peak={peak_amp:.4f} | RMS={rms_energy:.4f}")
            print(f"    Quality Flags:          Silent={is_silent} | Clipped={has_clipping} | Corrupt={is_corrupt}")
            print(f"    Extraction Verdict:     {'PASS' if target_extracted else 'FAIL'}")

            test_runs.append({
                "mixture_index": mix_idx + 1,
                "mixture_name": mix_path.name,
                "target_speaker": target_spk,
                "interferer_speaker": interferer_spk,
                "clean_target_file": clean_target_path.name,
                "enrollment_ref_file": enrollment_ref_path.name,
                "output_file": str(out_path),
                "input_sisnr_db": round(input_sisnr, 2),
                "output_sisnr_db": round(output_sisnr, 2),
                "sisnri_db": round(sisnri, 2),
                "cross_interferer_sisnr_db": round(cross_interf_sisnr, 2),
                "discrimination_margin_db": round(discrimination_margin, 2),
                "sample_rate": sr_ext,
                "duration_sec": round(dur_sec, 2),
                "peak_amplitude": round(peak_amp, 4),
                "rms_energy": round(rms_energy, 4),
                "is_silent": is_silent,
                "has_clipping": has_clipping,
                "is_corrupt": is_corrupt,
                "target_extracted": target_extracted,
                "inference_time_sec": round(extract_time, 2),
            })

    # Summary Statistics
    sisnri_list = [r["sisnri_db"] for r in test_runs]
    disc_list = [r["discrimination_margin_db"] for r in test_runs]

    mean_sisnri = float(np.mean(sisnri_list))
    median_sisnri = float(np.median(sisnri_list))
    min_sisnri = float(np.min(sisnri_list))
    max_sisnri = float(np.max(sisnri_list))
    mean_disc = float(np.mean(disc_list))
    accuracy = sum(1 for r in test_runs if r["target_extracted"]) / len(test_runs) * 100.0

    print("\n" + "=" * 80)
    print("STRICT FUNCTIONAL TEST RESULTS SUMMARY")
    print("=" * 80)
    print(f"Total Mixtures Tested:           {num_mixtures}")
    print(f"Total Target Extractions:        {len(test_runs)} (both speakers tested)")
    print(f"Mean SI-SNRi Gain:               {mean_sisnri:+.2f} dB")
    print(f"Median SI-SNRi Gain:             {median_sisnri:+.2f} dB")
    print(f"Min / Max SI-SNRi:               {min_sisnri:+.2f} dB / {max_sisnri:+.2f} dB")
    print(f"Mean Discrimination Margin:      {mean_disc:+.2f} dB (Target vs Interferer)")
    print(f"Speaker Identification Accuracy: {accuracy:.1f}% ({sum(1 for r in test_runs if r['target_extracted'])}/{len(test_runs)})")
    print(f"Silent Outputs:                  {sum(1 for r in test_runs if r['is_silent'])}/10")
    print(f"Clipped Outputs:                 {sum(1 for r in test_runs if r['has_clipping'])}/10")
    print(f"Corrupt / NaN Outputs:           {sum(1 for r in test_runs if r['is_corrupt'])}/10")

    # 2. Test Application API Endpoints & Restart
    print("\n" + "=" * 80)
    print("TESTING APPLICATION API & RESTART RESILIENCE")
    print("=" * 80)
    import app

    # Status check
    st = app.get_status()
    print(f"[API] /api/status: {st['status']} (Model: {st['model_name']}, Device: {st['device']})")
    assert st['status'] == 'ready'

    # Samples check
    samples = app.list_samples()
    print(f"[API] /api/samples: Mixed='{samples['mixed']['name']}', Ref='{samples['reference']['name']}'")
    assert "mixed" in samples and "reference" in samples

    # Download check
    sample_out = test_runs[0]["output_file"]
    # Copy to backend temp directory where the API server stores active extractions
    temp_target = BACKEND_DIR / "temp" / Path(sample_out).name
    import shutil
    shutil.copyfile(sample_out, temp_target)
    dl_resp = app.get_audio(Path(sample_out).name)
    print(f"[API] /api/audio download response: MediaType='{dl_resp.media_type}', File='{Path(dl_resp.path).name}'")
    assert dl_resp.media_type == "audio/wav"

    # Simulated Restart Test: re-initialize extractor
    print("\n[Restart Test] Simulating application restart / model reload...")
    t0_re = time.perf_counter()
    re_extractor = USEFExtractor(checkpoint_path=str(ckpt_path))
    re_time = time.perf_counter() - t0_re
    print(f"[Restart Test] Model reloaded successfully in {re_time:.2f}s on {re_extractor.device}")
    assert re_extractor.model_status == "ready"

    # Save comprehensive test report
    full_report = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "total_runs": len(test_runs),
        "mean_sisnri_db": round(mean_sisnri, 2),
        "median_sisnri_db": round(median_sisnri, 2),
        "min_sisnri_db": round(min_sisnri, 2),
        "max_sisnri_db": round(max_sisnri, 2),
        "mean_discrimination_margin_db": round(mean_disc, 2),
        "accuracy_pct": accuracy,
        "runs": test_runs,
        "api_endpoints_verified": True,
        "restart_verified": True,
    }
    with open(output_dir / "strict_test_report.json", "w") as f:
        json.dump(full_report, f, indent=2, default=str)

    pd.DataFrame(test_runs).to_csv(output_dir / "strict_test_report.csv", index=False)
    print(f"\nSaved full test report to: {output_dir / 'strict_test_report.json'}")

if __name__ == "__main__":
    run_strict_functional_tests()
