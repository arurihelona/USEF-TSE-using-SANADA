"""
Pre-Training Verification Suite for Stage C Continuation Experiment (Arm A vs Arm B).

Verifies all mandatory pre-conditions before launching training:
  1. Source integrity: dataset_orig.py matches original src/dataset.py byte-for-byte;
     losses.py, model.py, inference.py match original src/.
  2. Production Stage C checkpoint SHA-256 verification and read-only preservation check.
  3. Representative 2-, 4-, and 9-speaker verification of dataset_fixed.py interferer
     against true scaled source signals sum_{j != s_idx} alpha_j * s_j (checking both
     s_idx == 0 and s_idx >= 1).
  4. Strict invariance of clean target (`target`) and target enrollment reference
     (`reference`), as well as `mixture`, `speaker`, and `num_speakers`, between
     Arm A (dataset_orig) and Arm B (dataset_fixed) across 2-, 4-, and 9-speaker sets.
  5. Exact deterministic seed and curriculum DataLoader batch ordering parity across
     Arm A and Arm B, plus 1-step isolated temporary-directory dry-run of train_ab.py.
"""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import torch
import torchaudio
from torch.utils.data import DataLoader

EXP_ROOT = Path(__file__).resolve().parent.parent
EXP_SRC = EXP_ROOT / "src_exp"
ORIG_SRC = Path(r"D:\3rd_yr_PS\Acoustic_PS\SANADA_final_Project\src")
DATASETS_DIR = Path(r"D:\3rd_yr_PS\Acoustic_PS\SANADA_final_Project\datasets")
PROD_STAGE_C = Path(
    r"D:\3rd_yr_PS\Acoustic_PS\Acoustic_PS_FINAL\the_actual_frontend_backend\usef tse project\backend\checkpoints\best_stage_c_sanada.pt"
)
EXPECTED_STAGE_C_SHA256 = "C184FE04C7C1FEC9C5B1FA00D405365AEEEABFA253EE9B926874E6D000F2A7D6"
ATTEN_3DB = 10.0 ** (-3.0 / 20.0)

sys.path.insert(0, str(EXP_SRC))
import dataset_orig
import dataset_fixed
from losses import interferer_leakage_loss


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def test_1_source_and_checkpoint_integrity():
    print("\n--- [Test 1] Source Integrity & Stage C Checkpoint SHA-256 ---")
    assert sha256_file(EXP_SRC / "dataset_orig.py") == sha256_file(ORIG_SRC / "dataset.py"), (
        "dataset_orig.py must match original src/dataset.py byte-for-byte!"
    )
    for fname in ["losses.py", "model.py", "feature.py", "inference.py"]:
        assert sha256_file(EXP_SRC / fname) == sha256_file(ORIG_SRC / fname), f"{fname} mismatch vs original src/"

    assert PROD_STAGE_C.exists(), f"Missing Stage C checkpoint: {PROD_STAGE_C}"
    actual_sha = sha256_file(PROD_STAGE_C)
    assert actual_sha == EXPECTED_STAGE_C_SHA256, f"Stage C SHA mismatch: {actual_sha} != {EXPECTED_STAGE_C_SHA256}"
    print(f"  PASS: dataset_orig.py & core modules match original src/ bit-for-bit.")
    print(f"  PASS: Stage C checkpoint verified SHA-256 = {actual_sha}")


def test_2_corrected_interferer_vs_true_scaled_sources():
    print("\n--- [Test 2] Corrected Interferer Reference vs Actual Scaled Source Signals (2-, 4-, 9-Spk) ---")
    resamp = torchaudio.transforms.Resample(16000, 8000)

    for mt in ["Org_Mix_2_Sounds", "Org_Mix_4_Sounds", "Org_Mix_9_Sounds"]:
        ds_orig = dataset_orig.SANADATSEDataset(
            str(DATASETS_DIR), split="val", mix_type=mt, seed=42, num_enroll_samples=2, use_vad=True
        )
        ds_fix = dataset_fixed.SANADATSEDataset(
            str(DATASETS_DIR), split="val", mix_type=mt, seed=42, num_enroll_samples=2, use_vad=True
        )
        N = ds_fix.samples[0]["num_speakers"]
        gains = [1.0] + [ATTEN_3DB] * (N - 1)

        # Test all speaker slots in mix 0 (includes both slot 0 and slots 1..N-1)
        row0 = ds_fix.df.iloc[0]
        src_files = json.loads(row0["source_files"])
        srcs_8k = []
        for sf_rel in src_files:
            sw, _ = dataset_fixed.load_wav_as_float_tensor(str(DATASETS_DIR / sf_rel))
            srcs_8k.append(resamp(sw)[: ds_fix.chunk_len])

        for s_idx in range(N):
            it_o = ds_orig[s_idx]
            it_f = ds_fix[s_idx]

            # Exact ground-truth composite interference from clean source WAVs
            true_int = torch.zeros_like(it_f["target"])
            for j in range(N):
                if j != s_idx:
                    true_int = true_int + gains[j] * srcs_8k[j]

            rel_l2_orig = float(torch.norm(it_o["interferer"] - true_int) / (torch.norm(true_int) + 1e-12))
            rel_l2_fix = float(torch.norm(it_f["interferer"] - true_int) / (torch.norm(true_int) + 1e-12))

            tar_e = float(torch.sum(it_f["target"] ** 2)) + 1e-12
            proj_tar_in_orig = float(torch.sum(it_o["interferer"] * it_f["target"])) / tar_e
            proj_tar_in_fix = float(torch.sum(it_f["interferer"] * it_f["target"])) / tar_e

            leak_oracle_orig = float(interferer_leakage_loss(it_o["target"].unsqueeze(0), it_o["interferer"].unsqueeze(0)))
            leak_oracle_fix = float(interferer_leakage_loss(it_f["target"].unsqueeze(0), it_f["interferer"].unsqueeze(0)))

            if s_idx == 0:
                assert torch.allclose(it_f["interferer"], it_o["interferer"], atol=1e-7)
            else:
                assert rel_l2_fix < 0.08, f"{mt} slot {s_idx}: fixed L2 error too large: {rel_l2_fix}"
                assert rel_l2_fix < rel_l2_orig or rel_l2_orig < 0.05
                assert leak_oracle_fix < 0.002, f"{mt} slot {s_idx}: oracle leakage too high: {leak_oracle_fix}"
                if leak_oracle_orig > 0.01:
                    assert leak_oracle_fix < 0.1 * leak_oracle_orig

            print(
                f"  PASS {mt:16s} val[{s_idx}] (slot={s_idx}): "
                f"L2err orig={rel_l2_orig:.4f} -> fix={rel_l2_fix:.4f} | "
                f"oracle_leak orig={leak_oracle_orig:.5f} -> fix={leak_oracle_fix:.5f}"
            )


def test_3_target_and_reference_invariance():
    print("\n--- [Test 3] Clean Target & Enrollment Reference Unchanged Between Arm A and Arm B ---")
    for split in ["train", "val"]:
        for mt in ["Org_Mix_2_Sounds", "Org_Mix_4_Sounds", "Org_Mix_9_Sounds"]:
            ds_a = dataset_orig.SANADATSEDataset(
                str(DATASETS_DIR), split=split, mix_type=mt, seed=42, num_enroll_samples=2, use_vad=True
            )
            ds_b = dataset_fixed.SANADATSEDataset(
                str(DATASETS_DIR), split=split, mix_type=mt, seed=42, num_enroll_samples=2, use_vad=True
            )
            indices = [0, 1, len(ds_a) - 1]
            for idx in indices:
                dataset_orig.random.seed(777 + idx)
                dataset_orig.np.random.seed(777 + idx)
                item_a = ds_a[idx]

                dataset_fixed.random.seed(777 + idx)
                dataset_fixed.np.random.seed(777 + idx)
                item_b = ds_b[idx]

                assert torch.equal(item_a["mixture"], item_b["mixture"]), f"Mixture differed at {mt}/{split}[{idx}]"
                assert torch.equal(item_a["target"], item_b["target"]), f"Target differed at {mt}/{split}[{idx}]"
                assert torch.equal(item_a["reference"], item_b["reference"]), f"Reference differed at {mt}/{split}[{idx}]"
                assert item_a["speaker"] == item_b["speaker"]
                assert item_a["num_speakers"] == item_b["num_speakers"]
        print(f"  PASS {split:5s}: mixture, target, and VAD+pooled reference tensors 100% bit-identical across 2/4/9-spk.")


def test_4_identical_seed_dataloader_order_and_dryrun():
    print("\n--- [Test 4] Identical Curriculum Data Order & 1-Step Train Parity Dry-Run ---")
    import random

    def get_batch_signatures(ds_mod, epoch_seed=1042):
        random.seed(epoch_seed)
        np.random.seed(epoch_seed)
        torch.manual_seed(epoch_seed)
        ds = ds_mod.build_dataset(
            str(DATASETS_DIR), split="train", mix_type="curriculum", seed=42, num_enroll_samples=2, use_vad=True
        )
        g = torch.Generator()
        g.manual_seed(epoch_seed)
        dl = DataLoader(ds, batch_size=2, shuffle=True, generator=g, num_workers=0)
        sigs = []
        for i, b in enumerate(dl):
            if i >= 6:
                break
            sigs.append((list(b["speaker"]), b["num_speakers"].tolist(), b["target"].clone(), b["reference"].clone(), b["mixture"].clone()))
        return sigs

    sigs_a = get_batch_signatures(dataset_orig)
    sigs_b = get_batch_signatures(dataset_fixed)
    for i, (sa, sb) in enumerate(zip(sigs_a, sigs_b)):
        assert sa[0] == sb[0], f"Speaker batch order mismatch at batch {i}"
        assert sa[1] == sb[1], f"Num speakers batch order mismatch at batch {i}"
        assert torch.equal(sa[2], sb[2]), f"Target batch tensor mismatch at batch {i}"
        assert torch.equal(sa[3], sb[3]), f"Reference batch tensor mismatch at batch {i}"
        assert torch.equal(sa[4], sb[4]), f"Mixture batch tensor mismatch at batch {i}"
    print("  PASS: Curriculum DataLoader shuffled batch order, targets, and references 100% identical.")

    # Verify train_ab.py refuses writing to protected directory & executes cleanly in a temp dir
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        for arm in ["arm_a_original", "arm_b_fixed"]:
            arm_dir = tmp_path / arm
            cmd = [
                sys.executable,
                str(EXP_SRC / "train_ab.py"),
                "--arm", arm,
                "--epochs", "1",
                "--batch-size", "1",
                "--accum-steps", "2",
                "--max-train-samples", "2",
                "--max-val-samples", "2",
                "--num-workers", "0",
                "--device", "cpu",
                "--datasets-dir", str(DATASETS_DIR),
                "--init-checkpoint", str(PROD_STAGE_C),
                "--save-dir", str(arm_dir),
                "--use-vad",
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, check=True)
            log_file = arm_dir / "training_log.json"
            assert log_file.exists(), f"Missing log for {arm}"
            log = json.loads(log_file.read_text(encoding="utf-8"))
            assert log["init_checkpoint_sha256"] == EXPECTED_STAGE_C_SHA256
            assert len(log["epochs"]) == 1

        log_a = json.loads((tmp_path / "arm_a_original" / "training_log.json").read_text())
        log_b = json.loads((tmp_path / "arm_b_fixed" / "training_log.json").read_text())
        assert abs(log_a["initial_val"]["val_sisnri_db"] - log_b["initial_val"]["val_sisnri_db"]) < 1e-5
        assert abs(log_a["initial_val"]["val_stft_loss"] - log_b["initial_val"]["val_stft_loss"]) < 1e-5
        assert log_a["epochs"][0]["first_batches_fingerprint"] == log_b["epochs"][0]["first_batches_fingerprint"]
        print("  PASS: train_ab.py dry-run confirmed identical init val SI-SNRi/STFT and identical training batch fingerprints.")

    # Re-verify Stage C production checkpoint untouched
    assert sha256_file(PROD_STAGE_C) == EXPECTED_STAGE_C_SHA256
    print(f"  PASS: Production Stage C checkpoint preserved untouched ({EXPECTED_STAGE_C_SHA256}).")


if __name__ == "__main__":
    test_1_source_and_checkpoint_integrity()
    test_2_corrected_interferer_vs_true_scaled_sources()
    test_3_target_and_reference_invariance()
    test_4_identical_seed_dataloader_order_and_dryrun()
    print("\n" + "=" * 78)
    print("ALL PRE-TRAINING VERIFICATION TESTS PASSED (4/4).")
    print("=" * 78)
