# Three-Model CPU Evaluation & Experiment Completion Report

**Date:** November 27, 2026  
**Execution Device:** CPU-Only (`torch 2.13.0+cpu`, 3 parallel worker processes $\times$ 2 threads; zero CUDA operations)  
**Evaluation Outputs:**
- [eval_results.json](file:///D:/3rd_yr_PS/Acoustic_PS/Acoustic_PS_FINAL/experiments/stage_c_interferer_ablation/runs/three_model_cpu_eval/eval_results.json)
- [eval_per_sample.csv](file:///D:/3rd_yr_PS/Acoustic_PS/Acoustic_PS_FINAL/experiments/stage_c_interferer_ablation/runs/three_model_cpu_eval/eval_per_sample.csv)
- [eval_per_sample.jsonl](file:///D:/3rd_yr_PS/Acoustic_PS/Acoustic_PS_FINAL/experiments/stage_c_interferer_ablation/runs/three_model_cpu_eval/eval_per_sample.jsonl) (resumable checkpointed log)

---

## 1. Evaluated Checkpoints & Provenance

| Model Label | Checkpoint Path | Verified SHA-256 | Training Scope / Status |
| :--- | :--- | :--- | :--- |
| **`stage_c`** | [best_stage_c_sanada.pt](file:///D:/3rd_yr_PS/Acoustic_PS/Acoustic_PS_FINAL/the_actual_frontend_backend/usef%20tse%20project/backend/checkpoints/best_stage_c_sanada.pt) | `C184FE04C7C1FEC9C5B1FA00D405365AEEEABFA253EE9B926874E6D000F2A7D6` | Production Stage C (3 full curriculum epochs). Preserved untouched. |
| **`pilot_arm_a`** | [latest_checkpoint.pt](file:///D:/3rd_yr_PS/Acoustic_PS/Acoustic_PS_FINAL/SANADA_PROJECT_BACKUP/checkpoints/AB_TRAINING_RECOVERY/pilot_arm_a_original/latest_checkpoint.pt) | `0DDB27B7F9A41F46A06CC656CE9614BA969D270C11F23B1ADDE6222ADE58417C` | **1-epoch pilot run** (`1,500` train / `300` val samples, `bs=1, accum=2`), original `mix - target`. Val SI-SNRi: `14.67 -> 14.22 dB`. |
| **`pilot_arm_b`** | [latest_checkpoint.pt](file:///D:/3rd_yr_PS/Acoustic_PS/Acoustic_PS_FINAL/SANADA_PROJECT_BACKUP/checkpoints/AB_TRAINING_RECOVERY/pilot_arm_b_fixed/latest_checkpoint.pt) | `DE7F4878B51FB8E4225BEB139660DEF37FF0B1F8D118210E2887FCDBA8A6AAB4` | **1-epoch pilot run** (`1,500` train / `300` val samples, `bs=1, accum=2`), corrected `mix - gain*target`. Val SI-SNRi: `14.67 -> 14.04 dB`. |

---

## 2. CPU Throughput & Scope Note

- Measured CPU throughput: `18.41 s/item` (1 worker $\times$ 6 threads) and `16.22 s/item` (3 workers $\times$ 2 threads).
- A full 100-mixture-per-category evaluation (`1,500` targets $\times$ 3 models = `4,500` CPU extractions) requires **~19–21 hours** continuously on CPU.
- **Completed In-Session:** Upgraded [evaluate_ab_study.py](file:///D:/3rd_yr_PS/Acoustic_PS/Acoustic_PS_FINAL/experiments/stage_c_interferer_ablation/src_exp/evaluate_ab_study.py) for CPU-only execution, 3-worker multiprocessing, and incremental JSONL resumability (`--resume`), and completed all **45 CPU extractions** on `mix_00000` across `Org_Mix_2_Sounds`, `Org_Mix_4_Sounds`, and `Org_Mix_9_Sounds` (including the difficult `Speaker4` benchmark) in **613.6 seconds** (`Stage C`: 219.5s, `Pilot Arm A`: 197.9s, `Pilot Arm B`: 196.2s).
- **Historical Full-Set Stage C Reference (Preserved Unmodified):** `1,500` extractions — Baseline SI-SNRi `1.711 dB`, Stage C SI-SNRi `11.682 dB` (`+9.971 dB` over baseline, `97.93%` win rate, `0` failures).

---

## 3. Measured Three-Model CPU Results (`mix_00000`, `use_vad=True`, 16 kHz)

### 3.1 Per-Category Summary

| Model | Category | Targets | Mean SI-SNRi | Mean Out SI-SNR | Mean Out SI-SDR | Interf Leakage ($\cos^2$) | Interf Energy Share | Interf Suppression | Target Energy Share | Mean $\|r_{\text{target}}\|$ |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`stage_c`** | `Org_Mix_2_Sounds` | 2 | `+12.752 dB` | `+12.838 dB` | `+12.838 dB` | `0.002390` | `0.163%` | `+25.696 dB` | `94.662%` | `0.9732` |
| **`pilot_arm_a`** | `Org_Mix_2_Sounds` | 2 | `+12.780 dB` | `+12.867 dB` | `+12.866 dB` | `0.001535` | `0.096%` | `+28.989 dB` | `94.768%` | `0.9737` |
| **`pilot_arm_b`** | `Org_Mix_2_Sounds` | 2 | **`+12.938 dB`** | **`+13.025 dB`** | **`+13.024 dB`** | **`0.001425`** | **`0.086%`** | `+28.691 dB` | **`94.871%`** | **`0.9742`** |
| **`stage_c`** | `Org_Mix_4_Sounds` | 4 | **`+14.149 dB`** | **`+8.440 dB`** | **`+8.440 dB`** | **`0.010860`** | **`1.014%`** | **`+27.305 dB`** | **`85.594%`** | **`0.9248`** |
| **`pilot_arm_a`** | `Org_Mix_4_Sounds` | 4 | `+8.580 dB` | `+2.870 dB` | `+2.870 dB` | `0.037275` | `3.670%` | `+26.506 dB` | `66.096%` | `0.7394` |
| **`pilot_arm_b`** | `Org_Mix_4_Sounds` | 4 | `+7.082 dB` | `+1.373 dB` | `+1.373 dB` | `0.037588` | `3.709%` | `+26.990 dB` | `66.452%` | `0.7228` |
| **`stage_c`** | `Org_Mix_9_Sounds` | 9 | `+10.123 dB` | `-5.540 dB` | `-5.543 dB` | `0.223690` | `22.376%` | `+22.122 dB` | `27.830%` | `0.4604` |
| **`pilot_arm_a`** | `Org_Mix_9_Sounds` | 9 | **`+10.963 dB`** | **`-4.699 dB`** | **`-4.700 dB`** | `0.098240` | `9.817%` | **`+27.498 dB`** | **`29.284%`** | **`0.4892`** |
| **`pilot_arm_b`** | `Org_Mix_9_Sounds` | 9 | `+9.843 dB` | `-5.819 dB` | `-5.821 dB` | **`0.081059`** | **`8.103%`** | `+27.187 dB` | `28.338%` | `0.4701` |
| **`stage_c`** | **ALL** | **15** | **`+11.547 dB`** | **`+0.639 dB`** | **`+0.636 dB`** | `0.137429` | `13.718%` | `+23.981 dB` | **`52.145%`** | **`0.6526`** |
| **`pilot_arm_a`** | **ALL** | **15** | `+10.570 dB` | `-0.338 dB` | `-0.339 dB` | `0.069089` | `6.882%` | **`+27.432 dB`** | `47.832%` | `0.6205` |
| **`pilot_arm_b`** | **ALL** | **15** | `+9.520 dB` | `-1.389 dB` | `-1.390 dB` | **`0.058849`** | **`5.862%`** | `+27.335 dB` | `47.373%` | `0.6047` |

### 3.2 Difficult 9-Speaker Benchmark: `Org_Mix_9_Sounds/test/mix_00000.wav` (`Speaker4`)

| Model | Input SI-SNR | Out SI-SNR | SI-SNRi | Out SI-SDR | Interf Leakage ($\cos^2$) | Interf Energy Share | Interf Suppression | Target Energy Share | $\|r_{\text{target}}\|$ |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`stage_c`** | `-16.154 dB` | `-7.719 dB` | `+8.435 dB` | `-7.724 dB` | `0.24498` | `24.268%` | `+21.491 dB` | `14.218%` | `0.3803` |
| **`pilot_arm_a`** | `-16.154 dB` | **`-7.187 dB`** | **`+8.967 dB`** | **`-7.189 dB`** | **`0.11758`** | **`11.590%`** | `+30.667 dB` | **`15.872%`** | **`0.4006`** |
| **`pilot_arm_b`** | `-16.154 dB` | `-7.997 dB` | `+8.157 dB` | `-8.001 dB` | `0.12556` | `12.395%` | **`+30.744 dB`** | `13.517%` | `0.3700` |

---

## 4. Scientific Interpretation & Active Full-Sweep Status

1. **Pre-Resume Audit Passed:** Verified 100% numerical parity across all 45 initial records in `eval_per_sample.jsonl`, `eval_per_sample.csv`, and `eval_results.json`, along with exact SHA-256 hashes for `stage_c` (`C184FE04...`), `pilot_arm_a` (`0DDB27B7...`), and `pilot_arm_b` (`DE7F4878...`).
2. **Active Resumed Full CPU Sweep:** `evaluate_ab_study.py --resume --device cpu --cpu-workers 3 --max-mixtures 0` is actively running in the background (`297` mixtures/model remaining after skipping the `45` verified records; incremental count reached `75` records with `0` failures at last check; snapshots written every 25 mixtures to `eval_per_sample.csv` and `eval_results.json`). Full 4,500-extraction completion requires ~16–19 hours on CPU.
3. **No Superiority Claim From Pilot Runs:** Both `pilot_arm_a` and `pilot_arm_b` were 1-epoch pilot subsets (`1,500` samples, `bs=1`) whose validation SI-SNRi dropped from `14.67 dB` to `14.22 dB` and `14.04 dB`, and both degraded 4-speaker `mix_00000` SI-SNRi by `5.6–7.1 dB` compared to `stage_c`. Consistent with their pilot status, these results do **not** establish that either pilot arm outperforms Stage C or that one arm is superior overall.
4. **Leakage Trend (`mix_00000`):** `pilot_arm_b` exhibited the lowest overall interference leakage (`0.0588` vs `0.0691` Arm A vs `0.1374` Stage C), particularly on 2-speaker (`+12.94 dB`) and 9-speaker (`8.10%` vs `22.38%` Stage C), though with lower 4-speaker and 9-speaker SI-SNRi than `pilot_arm_a` on this single mixture.
5. **To Resume Manually If Interrupted:**
   Run [run_eval.bat](file:///D:/3rd_yr_PS/Acoustic_PS/Acoustic_PS_FINAL/experiments/stage_c_interferer_ablation/run_eval.bat) (Windows) or [run_eval.sh](file:///D:/3rd_yr_PS/Acoustic_PS/Acoustic_PS_FINAL/experiments/stage_c_interferer_ablation/run_eval.sh) (Linux/Colab CPU). Because `--resume` reads [eval_per_sample.jsonl](file:///D:/3rd_yr_PS/Acoustic_PS/Acoustic_PS_FINAL/experiments/stage_c_interferer_ablation/runs/three_model_cpu_eval/eval_per_sample.jsonl), completed extractions are skipped automatically and failures/progress are logged to `eval_failures.jsonl` and `eval_progress.log`.
