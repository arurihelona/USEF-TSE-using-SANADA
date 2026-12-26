# Stage C Controlled Continuation Experiment (Arm A vs. Arm B)

## Overview
This isolated experiment tests whether fixing the `-0.2921 * target` leakage inside `dataset.py:interferer_chunk` (for slots `s_idx >= 1`, 80% of curriculum pairs) improves Stage C multi-speaker extraction under identical training conditions.

- **Production Stage C Checkpoint (Untouched):**  
  `../../the_actual_frontend_backend/usef tse project/backend/checkpoints/best_stage_c_sanada.pt`  
  **Verified SHA-256:** `C184FE04C7C1FEC9C5B1FA00D405365AEEEABFA253EE9B926874E6D000F2A7D6`

## Isolated Codebase (`src_exp/`)
- `dataset_orig.py`: Exact bit-for-bit copy of original `src/dataset.py` (`interferer_chunk = mix_chunk - target_chunk`).
- `dataset_fixed.py`: Minimal 3-line interference-reference fix (`target_mix_gain = 1.0 if s_idx == 0 else 10**(-3/20)` stored at `__init__`; `interferer_chunk = mix_chunk - target_mix_gain * target_chunk`). Clean `target` and `reference` tensors are unchanged.
- `train_ab.py`: Enforces identical initialization (`C184FE04...`), identical seed (`42` + deterministic per-epoch DataLoader generator), identical optimizer (`Adam(lr=2e-5, weight_decay=1e-5)` + `ReduceLROnPlateau(0.5, patience=1)`), identical curriculum ratios, and identical `CompositeTSELoss` weights (`alpha_sdr=1.0`, `stft_weight=0.5`, `leakage_weight=0.1`). Refuses to write inside the production checkpoint directory.
- `evaluate_ab_study.py`: Evaluates Stage C baseline, Arm A, and Arm B identically on the held-out 2-, 4-, and 9-speaker `test` sets using unmodified `USEFInferenceEngine` (`use_vad=True`), reporting per-category `SI-SNRi`, `SI-SDR`, true interference leakage, target preservation, and `Org_Mix_9_Sounds/test/mix_00000.wav` `Speaker4`.

## Local GPU Benchmark & Why Full Training Is Prepared for Colab Pro+ / Cluster GPU
Empirical measurement on the local Windows laptop (`NVIDIA Quadro T1000`, 4 GB VRAM):
- `batch_size = 1` with gradient checkpointing: `2.25 GB` peak VRAM, **`6.104 s/sample` (`25.43 hours` per single 15,000-sample curriculum epoch)**.
- 2 arms x 2 epochs = `4 epochs` -> **~102+ hours (~4.3 days)** locally (and `batch_size = 4` exceeds 4 GB VRAM).
- On Google Colab Pro+ (`NVIDIA L4`, 24 GB VRAM), `batch_size = 4, accum_steps = 2` takes ~5.7–6.5 hours per epoch (~23–26 hours total for 2 epochs across both arms).

## Exact Commands to Execute

### 1. Pre-Training Verification Suite (Runs Locally in ~1–2 min)
```bash
python tests/verify_pretraining_suite.py
```

### 2. Google Colab Pro+ / Linux GPU Commands (Exact Stage C Batch Config: `bs=4, accum=2`)
```bash
# Optional overrides if Drive paths differ:
# export DATASETS_DIR="/content/drive/MyDrive/SANADA"
# export INIT_CKPT="/content/drive/MyDrive/SANADA_USEF_Experiments/stage_C_curriculum/best_sanada_usef.pt"
# export EPOCHS=2

bash run_arm_a.sh
bash run_arm_b.sh
bash run_eval.sh
```

### 3. Local Windows GPU Commands (Quadro T1000 Fallback: `bs=1, accum=8`)
```bat
run_arm_a.bat
run_arm_b.bat
run_eval.bat
```
