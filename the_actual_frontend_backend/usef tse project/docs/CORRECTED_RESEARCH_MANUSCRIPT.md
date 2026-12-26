# Multi-Speaker Target Speech Extraction Using a Fine-Tuned Speaker-Embedding-Free USEF-TFGridNet Framework

## Abstract

Target speaker extraction (TSE) aims to isolate the speech of a desired speaker from an audio mixture containing multiple overlapping speakers. This task becomes increasingly challenging as the number of simultaneous speakers increases, particularly in complex acoustic environments. This study investigates the adaptation of a pretrained Universal Speaker Embedding-Free Target Speaker Extraction (USEF-TSE) framework using a TF-GridNet-based architecture for multi-speaker speech extraction.

The proposed implementation adapts a pretrained USEF-TFGridNet model (`15,641,885` trainable parameters) via progressive fine-tuning on the SANADA dataset. The dataset comprises `3,600` speech-mixture recordings distributed evenly across two-, four- and nine-speaker configurations (`1,200` mixtures each), partitioned into `3,000` training, `300` validation and `300` test mixtures (`1,500` held-out target extraction cases). A three-stage fine-tuning strategy is employed on an NVIDIA L4 GPU, progressing from two-speaker training (Stage A) to four-speaker training (Stage B) and finally to mixed-speaker `ConcatDataset` training (Stage C) containing `15,000` training pairs (`13.3%` two-speaker, `26.7%` four-speaker and `60.0%` nine-speaker).

Two held-out evaluation protocols are reported separately. Under the earlier 1,500-case baseline-comparison evaluation, Stage C achieved a mean Scale-Invariant Signal-to-Noise Ratio improvement (SI-SNRi) of `11.68 dB`, compared with `1.71 dB` for the pretrained baseline (`+9.97 dB` difference). Under the subsequent three-model CPU evaluation with energy-based VAD (`use_vad=True`)—comprising `4,500` model-case evaluations across `1,500` shared held-out target-extraction cases (`1,500` evaluations per model)—Stage C achieved `11.043 dB` overall mean SI-SNRi (`13.996 dB`, `14.749 dB` and `8.739 dB` for two-, four- and nine-speaker mixtures, respectively), compared with `9.697 dB` and `9.340 dB` for two single-epoch continuation pilots (`pilot_arm_a` and `pilot_arm_b`), while the pilot models exhibited lower overall mean squared-cosine interferer leakage (`0.086157` and `0.077236` vs. `0.116652` for Stage C).

Additionally, the fine-tuned Stage C model was integrated into a locally running web application using React, FastAPI and PyTorch, supporting mixture and reference audio uploads and playback of extracted speech. The findings demonstrate the feasibility of adapting a pretrained speaker-embedding-free framework across diverse speaker counts, while highlighting that speaker-disjoint generalization, controlled architectural ablations and cross-dataset evaluation remain necessary for broader generalization claims.

**Keywords:** Target Speaker Extraction, USEF-TSE, USEF-TFGridNet, TF-GridNet, Speaker Conditioning, Multi-Speaker Speech Processing, SANADA, Fine-Tuning.

---

## 1. INTRODUCTION

### 1.1 Background
Speech communication systems frequently operate in environments where multiple individuals speak simultaneously, such as meetings, classrooms, public spaces, teleconferencing systems and voice-controlled applications. Overlapping speech degrades intelligibility and downstream speech processing, a challenge commonly known as the cocktail party problem.

Blind speech separation aims to recover all individual speech sources from an observed mixture, but does not directly specify which speaker should be retained for a downstream user. Target Speaker Extraction (TSE) addresses this limitation by conditioning the extraction network on auxiliary enrollment (reference) audio belonging to the desired speaker.

Given a multi-speaker mixture and a reference recording of the target speaker, a TSE system estimates the speech waveform corresponding to the selected individual. Representative speech signal representations used in this pipeline—including time-domain waveforms, Short-Time Fourier Transform (STFT) magnitude spectrograms, Mel spectrograms and STFT/iSTFT reconstruction—are illustrated in Figures 1.1–1.4.

> **[Insert Figure 1.1 here]** (`docs/figures/figure_1_1_waveform.png`)  
> *Figure 1.1: Time-domain waveform of a selected SANADA two-speaker mixture recording (`mix_00000.wav`, resampled to 8 kHz).*

> **[Insert Figure 1.2 here]** (`docs/figures/figure_1_2_stft.png`)  
> *Figure 1.2: STFT magnitude spectrogram of the selected mixture recording (`n_fft=128`, `hop_length=64`, Hann window).*

> **[Insert Figure 1.3 here]** (`docs/figures/figure_1_3_mel.png`)  
> *Figure 1.3: Mel spectrogram (64 Mel bands, `n_fft=512`, `hop_length=128`) of the selected mixture recording.*

> **[Insert Figure 1.4 here]** (`docs/figures/figure_1_4_reconstruction.png`)  
> *Figure 1.4: Original vs. inverse-STFT reconstructed waveform verification (`RMSE = 5.82e-09`, mathematical STFT/iSTFT check).*

### 1.2 Motivation
Traditional TSE approaches frequently rely on a pretrained speaker-recognition network to compute a fixed-dimensional speaker embedding from enrollment speech. While effective in many settings, performance can be constrained by the generalization of the external speaker encoder and by compressing time-varying enrollment cues into a single static vector.

The Universal Speaker Embedding-Free Target Speaker Extraction (USEF-TSE) framework eliminates the separate speaker-embedding network by using multi-head cross-attention to extract frame-level target-speaker cues directly from enrollment speech [1]. Combined with TF-GridNet—which integrates intra-frame full-band modeling, sub-band temporal modeling and cross-frame self-attention [2]—USEF-TFGridNet provides a strong pretrained foundation for adapting to mixtures with varying numbers of simultaneous speakers.

### 1.3 Research Problem
Pretrained TSE models evaluated on two-speaker benchmarks (such as WSJ0-2mix) do not automatically maintain comparable performance when applied to mixtures with higher speaker counts or different acoustic characteristics. The extraction model must preserve the target speaker while suppressing interference from up to eight competing speakers. This study investigates the progressive adaptation of a pretrained USEF-TFGridNet framework to the SANADA dataset across two-, four- and nine-speaker mixtures.

### 1.4 Research Objectives
1. To adapt a pretrained USEF-TFGridNet model for target speaker extraction using the SANADA dataset.
2. To investigate progressive fine-tuning across two-speaker, four-speaker and mixed-speaker `ConcatDataset` training.
3. To evaluate the adapted model across two-, four- and nine-speaker mixtures using SI-SNRi and interferer-leakage metrics.
4. To compare the Stage C model against both the pretrained baseline and controlled single-epoch continuation pilots under their respective recorded protocols.
5. To integrate the trained Stage C checkpoint into a local web application for interactive target speech extraction.

### 1.5 Research Contributions
- **Pretrained model adaptation:** Empirical adaptation of a speaker-embedding-free USEF-TFGridNet model to the SANADA multi-speaker dataset.
- **Progressive fine-tuning:** Implementation and analysis of a three-stage training pipeline (Stages A, B and C), including documentation of actual mixed-speaker `ConcatDataset` proportions.
- **Multi-protocol evaluation:** Quantitative evaluation across 1,500 held-out target extraction cases under both the baseline-comparison protocol and a three-model evaluation comprising 4,500 model-case evaluations with interferer-leakage analysis.
- **Application integration:** Integration of the Stage C checkpoint into a local web application using React, FastAPI and PyTorch for interactive target speech extraction.

The study focuses on model adaptation, experimental verification and system integration rather than proposing a new neural network architecture.

### 1.6 Organization of the Paper
Section 2 reviews related work. Section 3 details the methodology, dataset, architecture, progressive fine-tuning and evaluation protocols. Section 4 describes the experimental setup. Section 5 reports the quantitative results. Section 6 discusses the findings. Section 7 presents the web application. Section 8 outlines limitations and future work, and Section 9 concludes the paper.

---

## 2. LITERATURE REVIEW AND RELATED WORK

### 2.1 Speech Separation and Target Speaker Extraction
Speech separation recovers individual speech sources from overlapping mixtures without specifying a speaker of interest. Target speaker extraction extends this formulation by conditioning extraction on reference speech from the desired speaker. Zhao et al. investigated time-domain target-speaker speech separation using waveform-based speaker cues [3], demonstrating the utility of reference-guided extraction.

### 2.2 Speaker-Embedding-Based Target Speaker Extraction
A common TSE paradigm extracts a fixed-dimensional speaker embedding from enrollment audio via a pretrained speaker-verification backbone and fuses it with mixture features. However, compressing enrollment utterances into a static vector can discard fine-grained temporal and spectral cues, motivating frame-level conditioning mechanisms.

### 2.3 Speaker-Embedding-Free Target Speaker Extraction
Zeng and Li introduced USEF-TSE [1], replacing the external speaker-recognition encoder with multi-head cross-attention operating directly on enrollment features. This allows the extraction backbone to attend to frame-level speaker characteristics and contextual cues without relying on a frozen external embedding extractor.

### 2.4 Time-Frequency Speech Separation and TF-GridNet
Time-frequency methods model speech via STFT representations. Wang et al. proposed TF-GridNet [2], combining full-band spectral modeling, sub-band BiLSTM temporal modeling and cross-frame self-attention across stacked blocks. Hao et al. further explored TF-GridNet-based target speaker extraction via X-TF-GridNet [4].

### 2.5 Research Gap and Motivation
While USEF-TFGridNet is effective on standard two-speaker benchmarks, its adaptation across two-, four- and nine-speaker mixtures in the SANADA dataset—and the trade-offs between SI-SNRi and interferer leakage under high speaker overlap—require empirical investigation. This study addresses that gap as an implementation and adaptation study.

---

## 3. METHODOLOGY

### 3.1 Problem Formulation
Given an observed multi-speaker mixture waveform `x(t)` containing `N` simultaneous speakers:

```text
x(t) = ∑_{i=1}^{N} g_i s_i(t)
```

where `s_i(t)` is the speech signal of speaker `i` and `g_i` is the linear gain applied to source slot `i` during mixture generation (noting that stored waveforms may also reflect finite-precision mixing, quantization and clipping), and an enrollment reference waveform `r(t)` belonging to the desired speaker, the USEF-TFGridNet model `f_θ` estimates the desired source from the gain-adjusted mixture and its enrollment reference:

```text
s_hat(t) = f_θ(x(t), r(t))
```

### 3.2 Dataset Description and Preparation
The system is fine-tuned and evaluated on the SANADA multi-speaker speech dataset, which contains `3,600` mixture recordings (`1,200` each for two-, four- and nine-speaker configurations). Each configuration is partitioned into `1,000` training, `100` validation and `100` test mixtures, totaling `3,000` training, `300` validation and `300` test mixtures (Figures 2.1 and 2.2). Mixture recordings are 16 kHz mono WAV files of uniform `8.000 s` duration (`8.0 hours` total across all mixtures) and are resampled to `8 kHz` for compatibility with the pretrained USEF-TFGridNet model. The dataset contains `13` unique speaker identities (`Speaker_4_1`–`Speaker_4_4` for two- and four-speaker sets; `Speaker1`–`Speaker9` for nine-speaker sets).

> **[Insert Figure 2.1 here]** (`docs/figures/figure_2_1_distribution.png`)  
> *Figure 2.1: Distribution of SANADA mixture recordings across speaker configurations and train/validation/test splits (`3,600` mixtures total).*

> **[Insert Figure 2.2 here]** (`docs/figures/figure_2_2_duration.png`)  
> *Figure 2.2: Duration distribution of SANADA mixture audio files (`3,600` files uniformly at `8.000 s`, 16 kHz mono WAV).*

The training data pipeline (`dataset.py`, seed `42`) applies:
- `4.0 s` mixture training chunks and `3.0 s` enrollment reference segments at `8 kHz`.
- `2` pooled enrollment utterances per target speaker (`--num-enroll-samples 2`).
- Energy-based Voice Activity Detection (VAD) on enrollment audio (`30 ms` frame length, `10 ms` hop length, `-30 dB` relative energy threshold, `200 ms` minimum active speech).

**Mixture and Target Scaling Note:** Inspection of `SANADA/Code/MIX_GENERATOR.ipynb` confirms that mixtures were generated using `pydub.AudioSegment.overlay(next_clip - 3.0)`: source slot `0` (`s_idx == 0`) has linear gain `1.0` (`0 dB`), whereas subsequent slots (`s_idx >= 1`) have linear gain `10^(-3/20) ≈ 0.70795` (`-3.0 dB`). In the original `dataset.py`, the interference residual was formed as `i(t) = x(t) - s_unscaled(t)`, which subtracts unscaled target speech from a `-3 dB` scaled target in slots `s_idx >= 1` and thus leaves a residual target component in `i(t)`. In `dataset_fixed.py` (used by `pilot_arm_b`), this is corrected via `i(t) = x(t) - g_s s_unscaled(t)` with `g_s = 1.0` for `s_idx == 0` and `g_s = 10^(-3/20)` for `s_idx >= 1` (noting that `pydub` integer mixing may still introduce minor quantization/clipping when peaks exceed full scale).

### 3.3 Model Architecture
The adapted model uses the `Tar_Model` (USEF-TFGridNet) architecture (`15,641,885` trainable parameters), as illustrated in Figure 3.1. Mixture and VAD-processed reference signals pass through `CleanSTFT` (`n_fft=128`, `hop_length=64`, `win_length=128`, `65` frequency bins) and Conv2D encoders (`emb_dim=128`), followed by `TF_gridnet_attentionblock` cross-attention (`n_head=4`, `approx_qk_dim=512`, `PReLU`), `6` TF-GridNet blocks (`hidden_channels=256`, `emb_dim=128`), a Deconv2D decoder, and `CleaniSTFT`.

> **[Insert Figure 3.1 here]** (`docs/figures/figure_3_1_architecture.png`)  
> *Figure 3.1: Overall USEF-TFGridNet (`Tar_Model`) processing architecture (`15,641,885` trainable parameters).*

### 3.4 Progressive Fine-Tuning Strategy
The pretrained WSJ0-2mix checkpoint (`usef_tfgridnet_wsj02mix.pth.tar`) is adapted through three sequential stages:
- **Stage A (Two-speaker fine-tuning):** `Org_Mix_2_Sounds` (`2,000` training pairs), `lr = 5e-5`, `10` completed epochs, best validation SI-SNRi = `17.49 dB`.
- **Stage B (Four-speaker fine-tuning):** Initialized from Stage A best checkpoint; `Org_Mix_4_Sounds` (`4,000` training pairs), `lr = 3e-5`, `5` completed epochs, best validation SI-SNRi = `14.15 dB`.
- **Stage C (Mixed-speaker fine-tuning):** Initialized from Stage B best checkpoint; `lr = 2e-5`, planned for `5` epochs, with `3` completed epochs in the executed run. Checkpoints were selected by minimum validation composite loss (`val_loss` in `train.py`, without using the test set); Epoch 3 achieved the lowest `val_loss` (`0.1902`, corresponding to validation SI-SNRi `12.56 dB`).

**Actual Stage C Sample Distribution:** Although `CURRICULUM_RATIOS` in `dataset.py` declared `50% / 30% / 20%` ratios, the executed `build_dataset(..., mix_type="curriculum")` instantiated `torch.utils.data.ConcatDataset([ds2, ds4, ds9])` with fixed proportions, yielding the actual mixed-speaker training distribution below:

| Configuration | Training Extractions | Actual Proportion |
| :--- | :---: | :---: |
| 2 speakers (`Org_Mix_2_Sounds`) | `2,000` | `13.3%` |
| 4 speakers (`Org_Mix_4_Sounds`) | `4,000` | `26.7%` |
| 9 speakers (`Org_Mix_9_Sounds`) | `9,000` | `60.0%` |
| **Total** | **`15,000`** | **`100.0%`** |

Stage C (`best_stage_c_sanada.pt`, SHA-256 `C184FE04C7C1FEC9C5B1FA00D405365AEEEABFA253EE9B926874E6D000F2A7D6`) is selected for inference in the local web application because its training set spans all three speaker configurations.

### 3.5 Training Objective and Optimization
All three main stages optimize `CompositeTSELoss`:

```text
L_total = -1.0 * SI-SDR(s_hat, s) + 0.5 * L_MR-STFT(s_hat, s) + 0.1 * L_leakage(s_hat, i)
```

The leakage loss penalizes normalized cross-correlation between the estimated output and the training-time interference residual `i(t) = x(t) - s_unscaled(t)`. Because the original residual construction does not account for target-source gain in all source slots, this training-time residual may contain a component of the target speech and should not be interpreted as perfectly isolated interference.

Optimization uses **`torch.optim.Adam`** (verified via `decoupled_weight_decay=False` in `best_stage_c_sanada.pt` `optimizer_state_dict`, not `AdamW`) with `weight_decay=1e-5`, `betas=(0.9, 0.999)`, `ReduceLROnPlateau(mode="min", factor=0.5, patience=1)`, and gradient norm clipping `clip_grad_norm_(model.parameters(), max_norm=5.0)`.

### 3.6 Evaluation Protocols
All held-out evaluations cover `300` test mixtures yielding `1,500` target extraction cases (`200` two-speaker, `400` four-speaker, `900` nine-speaker). Two distinct evaluation protocols are reported separately:
1. **Protocol 1 (`evaluate.py`, earlier baseline comparison):** Compares the pretrained WSJ0-2mix baseline against Stage C using SI-SNRi across all `1,500` test extractions. In `evaluate.py` (`find_reference_file`), enrollment utterances are guaranteed to belong to the target speaker and exclude the target source clip inside the mixture, searching `Multichannel4SpeakersTrim` (`test` -> `val` -> `train`) then `Multichannel9SpeakersTrim` (`test` -> `val` -> `train`) and selecting the first sorted non-target `.wav` file. Because SANADA's two-speaker mixtures are constructed from the four-speaker pool (`Speaker_4_1`–`Speaker_4_4`), two-speaker references are drawn from `Multichannel4SpeakersTrim`. Verification against the test manifests confirms that `1,500 / 1,500` (`100%`) of enrollment references (`200` two-speaker and `400` four-speaker from `Multichannel4SpeakersTrim/test`; `900` nine-speaker from `Multichannel9SpeakersTrim/test`) came from the `test` split (`0` from `val` or `train`). Accordingly, both protocols constitute a **target-clip-held-out, closed-speaker evaluation** rather than a speaker-disjoint evaluation.
2. **Protocol 2 (`evaluate_ab_study.py --use-vad --device cpu`, three-model evaluation):** Evaluates `stage_c` alongside two 1-epoch Stage C continuation pilots (`1,500` training samples, `batch_size=1`, `accum_steps=2`, `lr=2e-5`, `seed=42`, initialized from `best_stage_c_sanada.pt`), comprising `4,500` model-case evaluations across `1,500` shared held-out target-extraction cases (`1,500` evaluations per model, `0` failures) using identical VAD conditioning (`use_vad=True`) and `find_heldout_reference` (`test` -> `val`, likewise resolving `1,500 / 1,500` from `test` and excluding the target source clip).
   - **`pilot_arm_a` (`dataset_orig.py`):** Continues Stage C with the original unscaled interference construction (`interferer_chunk = mix_chunk - target_chunk`).
   - **`pilot_arm_b` (`dataset_fixed.py`):** Continues Stage C with the corrected interference-gain construction (`target_mix_gain = 1.0 if s_idx == 0 else 10**(-3/20)`).
   This comparison is designed to investigate the effect of the interference-residual correction during short continuation training. Since each arm was evaluated using a single run and random seed, the results should be interpreted as preliminary rather than definitive causal evidence, and do not constitute an architectural ablation of the USEF-TFGridNet backbone.

**Evaluation Metric Definitions:** Let `s_hat` denote the estimated target waveform, `m` the mixture, `s_t` the clean target, and `s_i` the true composite interference (evaluated at `16 kHz` in `evaluate_ab_study.py`). The numerical stabilizer `ε` is `1e-8` in the training/loss implementation (`losses.py`) and `1e-12` in the evaluation projection metrics (`compute_projection_metrics`):
- **SI-SNR and SI-SNRi:** Given zero-mean signals `s_t_zm = s_t - mean(s_t)` and `y_zm = s_hat - mean(s_hat)`, target projection `s_proj = (⟨y_zm, s_t_zm⟩ / (‖s_t_zm‖₂² + ε)) · s_t_zm`:
  ```text
  SI-SNR(s_hat, s_t) = 10 * log10( ‖s_proj‖₂² / (‖y_zm - s_proj‖₂² + ε) )
  SI-SNRi = SI-SNR(s_hat, s_t) - SI-SNR(m, s_t)
  ```
- **SI-SDR:** Same projection ratio computed without mean subtraction (`zero_mean=False` in `losses.py`).
- **Mean Squared-Cosine Interferer Leakage:**
  ```text
  Leak_cos2(s_hat, s_i) = |⟨s_hat, s_i⟩|² / (‖s_hat‖₂² * ‖s_i‖₂² + ε)   ∈ [0, 1]
  ```
  (computed via `interferer_leakage_loss` with `ε = 1e-8` in both training and evaluation; `compute_projection_metrics` uses `ε = 1e-12` for projection-based metrics below).
- **Interferer Suppression (dB):** Least-squares projection of `m` and `s_hat` onto basis `[s_t, s_i]` yielding mixture interference coefficient `b_mix,1` and extracted-output interference coefficient `b_out,1`:
  ```text
  Supp_dB = 10 * log10( (b_mix,1² + ε) / (b_out,1² + ε) )
  ```
  (with evaluation stabilizer `ε = 1e-12` in `compute_projection_metrics`).

Because Protocol 1 and Protocol 2 differ in evaluation script, conditioning flags and compared checkpoints, their results are reported in separate tables and are not merged.

---

## 4. EXPERIMENTAL SETUP

### 4.1 Computing Environment
Executed Colab training logs (`SANADA_TSE_Training.ipynb`, Cell 2 `nvidia-smi` output) confirm an **`NVIDIA L4` GPU (`23.66 GB` VRAM, CUDA `13.0`, Driver `580.82.07`)** as the training accelerator for Stages A–C. Local application inference and the three-model CPU evaluation ran on a Windows 10 Pro workstation (`Intel Core i7-10850H`, `31.72 GB` RAM, `Python 3.14.2`, `torch 2.13.0+cpu`, CPU execution). Training and local inference hardware are separate and should not be compared directly.

### 4.2 Software Frameworks
Verified local Python runtime packages: `Python 3.14.2`, `PyTorch 2.13.0+cpu`, `torchaudio 2.11.0+cpu`, `NumPy 2.4.3`, `SciPy 1.17.1`, `soundfile 0.14.0`, `FastAPI 0.135.3`, and `Uvicorn 0.44.0`. Declared frontend package dependency ranges in `frontend-user/package.json` (not independently checked against `node_modules` lockfile): `React ^19.3.1`, `Vite ^8.3.5`, and `Tailwind CSS ^4.3.3`.

### 4.3 Training Configuration
Executed hyperparameter settings from `SANADA_TSE_Training.ipynb` (Cells 15, 19, 21) and `train.py`:

| Parameter | Stage A | Stage B | Stage C |
| :--- | :---: | :---: | :---: |
| Mixture configuration | `Org_Mix_2_Sounds` | `Org_Mix_4_Sounds` | Mixed-speaker `ConcatDataset` training (`13.3% / 26.7% / 60.0%`; implemented using `mix_type="curriculum"`) |
| Learning rate | `5e-5` | `3e-5` | `2e-5` |
| Completed epochs | `10` | `5` | `3` (of 5 planned) |
| Physical batch size | `4` | `4` | `4` |
| Gradient accumulation | `2` | `2` | `2` |
| Effective batch size | `8` | `8` | `8` |
| Enrollment utterances | `2` (`--num-enroll-samples 2`) | `2` | `2` |
| Reference VAD | Enabled (`--use-vad`) | Enabled | Enabled |
| Loss objective | Composite (`1.0 / 0.5 / 0.1`) | Composite (`1.0 / 0.5 / 0.1`) | Composite (`1.0 / 0.5 / 0.1`) |
| Optimizer | `Adam` (`weight_decay=1e-5`) | `Adam` (`weight_decay=1e-5`) | `Adam` (`weight_decay=1e-5`) |
| Gradient clipping | `max_norm=5.0` | `max_norm=5.0` | `max_norm=5.0` |

*(Note: `train.py` CLI defaults are `batch_size=1`, `accum_steps=4`, `loss_type="sisnr"`; the executed Stage A–C notebook explicitly overrode these flags as tabulated above. Later AB recovery pilots used `batch_size=1`, `accum_steps=2`, effective batch size `2`.)*

---

## 5. RESULTS AND EVALUATION

### 5.1 Training Validation Performance
Best recorded validation SI-SNRi values from `training_log.json`: Stage A (`17.49 dB`), Stage B (`14.15 dB`), Stage C (`12.56 dB`). Because each stage used a different validation mixture distribution, these numbers track stage-specific convergence rather than a controlled cross-stage comparison.

### 5.2 Protocol 1: Pretrained Baseline vs. Stage C (1,500 Test Extractions)

| Configuration | Target Extractions | Baseline SI-SNRi | Stage C SI-SNRi | Difference |
| :--- | :---: | :---: | :---: | :---: |
| 2 speakers | `200` | `2.17 dB` | `13.97 dB` | `+11.80 dB` |
| 4 speakers | `400` | `3.55 dB` | `14.35 dB` | `+10.80 dB` |
| 9 speakers | `900` | `0.79 dB` | `9.99 dB` | `+9.20 dB` |
| **Overall Mean** | **`1,500`** | **`1.71 dB`** | **`11.68 dB`** | **`+9.97 dB`** |

### 5.3 Protocol 2: Three-Model Evaluation with Energy VAD (`4,500` Model-Case Evaluations Across `1,500` Shared Cases, `0` Failures)
Under `evaluate_ab_study.py --use-vad --device cpu` (`eval_results.json`, verified against the frozen `eval_per_sample.jsonl` and its tabular export `eval_per_sample.csv`):

| Model | Category | Count | Mean SI-SNRi (dB) | Mean Output SI-SNR (dB) | Mean Squared-Cosine Leakage | Mean Interf. Suppression (dB) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **`stage_c`** | 2-spk | 200 | `13.996` | `14.000` | `0.001266` | `27.606` |
| **`stage_c`** | 4-spk | 400 | `14.749` | `8.108` | `0.011694` | `27.397` |
| **`stage_c`** | 9-spk | 900 | `8.739` | `-7.036` | `0.188942` | `23.581` |
| **`stage_c`** | **ALL** | **1,500** | **`11.043`** | **`-0.193`** | **`0.116652`** | **`25.135`** |
| **`pilot_arm_a`** | 2-spk | 200 | `14.208` | `14.211` | `0.000593` | `31.695` |
| **`pilot_arm_a`** | 4-spk | 400 | `12.940` | `6.299` | `0.011989` | `29.396` |
| **`pilot_arm_a`** | 9-spk | 900 | `7.253` | `-8.522` | `0.138135` | `26.270` |
| **`pilot_arm_a`** | **ALL** | **1,500** | **`9.697`** | **`-1.539`** | **`0.086157`** | **`27.827`** |
| **`pilot_arm_b`** | 2-spk | 200 | `14.220` | `14.223` | `0.000613` | `31.326` |
| **`pilot_arm_b`** | 4-spk | 400 | `10.612` | `3.970` | `0.017108` | `28.386` |
| **`pilot_arm_b`** | 9-spk | 900 | `7.690` | `-8.086` | `0.120987` | `27.052` |
| **`pilot_arm_b`** | **ALL** | **1,500** | **`9.340`** | **`-1.896`** | **`0.077236`** | **`27.978`** |

### 5.4 Statistical Considerations
Because multiple target extraction cases originate from each mixture file, target-level rows within a mixture are not independent observations. Results are therefore reported as descriptive means; formal confidence intervals require mixture-clustered bootstrap resampling from the frozen `eval_per_sample.jsonl` / `eval_per_sample.csv` records.

---

## 6. DISCUSSION

### 6.1 Effect of Progressive Fine-Tuning
Across both protocols, Stage C substantially outperforms the pretrained baseline (`11.68 dB` vs. `1.71 dB` in Protocol 1) and achieves the highest overall mean SI-SNRi (`11.043 dB`) among the three models in Protocol 2.

### 6.2 SI-SNRi vs. Interferer Leakage Trade-off
Protocol 2 reveals an informative trade-off in this single-epoch controlled continuation experiment: while `stage_c` achieves higher overall SI-SNRi (`11.043 dB` vs. `9.697 dB` and `9.340 dB`), both continuation pilots achieve lower overall mean squared-cosine interferer leakage (`0.086157` for `pilot_arm_a` and `0.077236` for `pilot_arm_b` vs. `0.116652` for `stage_c`) and stronger overall interferer suppression (`27.827 dB` and `27.978 dB` vs. `25.135 dB`). However, this leakage reduction is not uniform across speaker configurations: both pilots exhibit lower leakage in the two-speaker (`0.000593` and `0.000613` vs. `0.001266`) and nine-speaker (`0.138135` and `0.120987` vs. `0.188942`) conditions, whereas leakage is slightly higher for `pilot_arm_a` (`0.011989`) and noticeably higher for `pilot_arm_b` (`0.017108`) than for `stage_c` (`0.011694`) in the four-speaker condition. The aggregate reduction is therefore driven primarily by the two- and nine-speaker results. Because each pilot arm was trained for a single epoch on a single seed (`42`), these findings indicate a speaker-count-dependent trade-off that requires multi-seed runs and statistical testing before making causal claims. Nine-speaker mixtures remain the hardest condition across all models (negative mean output SI-SNR despite positive SI-SNRi).

### 6.3 Relevance of Speaker-Embedding-Free Conditioning and Generalization Scope
Because no architectural ablation against a fixed-embedding baseline was conducted, observed gains are attributed to the complete adapted USEF-TFGridNet system. Furthermore, because the 13 SANADA speakers overlap across splits and enrollment references come from the test split, results reflect a **target-clip-held-out, closed-speaker evaluation** rather than unseen-speaker generalization.

---

## 7. APPLICATION DEVELOPMENT AND DEMONSTRATION

The Stage C checkpoint (`best_stage_c_sanada.pt`) is integrated into a local client–server web application (Figure 7.1) built with React, Vite and Tailwind CSS (`frontend-user`) communicating via HTTP REST with FastAPI and Uvicorn (`--workers 1`, `backend/app.py`). While the neural network processes audio at its native `8 kHz` rate, `USEFExtractor` in `backend/inference.py` upsamples the extracted waveform from `8 kHz` back to `16 kHz` via band-limited sinc resampling using `torchaudio.transforms.Resample(8000, 16000)` before writing 16-bit PCM WAV output (`OUTPUT_SR = 16000`), matching the `16 kHz` playback and download metadata displayed in Figure 7.3.

> **[Insert Figure 7.1 here]** (`docs/figures/figure_5_1_system_architecture.png`)  
> *Figure 7.1: Client–server architecture of the USEF-TSE web application.*

Verified FastAPI endpoints in `backend/app.py`:

| Endpoint | Function |
| :--- | :--- |
| `/health`, `/api/health` | Health check |
| `/api/status` | Model initialization and readiness status |
| `/api/samples` | List available preset sample mixtures/references |
| `/api/samples/{filename}` | Serve preset sample audio |
| `/api/extract` | Run target speaker extraction on uploaded mixture and reference |
| `/api/audio/{filename}` | Stream/download extracted audio (protected by `_active_audio_lock` and TTL cleanup) |

> **[Insert Figure 7.2 here]** (`docs/figures/figure_5_2_input_interface.png`)  
> *Figure 7.2: Application input interface showing uploaded 8 s mixture (`mixed_speaker.wav`) and reference (`speaker_a_ref.wav`) recordings with the Extract Speaker control.*

> **[Insert Figure 7.3 here]** (`docs/figures/figure_5_3_output_interface.png`)  
> *Figure 7.3: Application output interface showing isolated target speaker playback (`extracted_speaker.wav`), CPU inference latency (`14.83 s` for an `8 s` recording), and download control.*

---

## 8. LIMITATIONS AND FUTURE WORK

### 8.1 Limitations
- **Speaker overlap across partitions:** All `13` speakers appear across train, validation and test splits (closed-speaker evaluation).
- **Dataset scale:** `3,600` mixtures and `13` unique speakers limit demographic and acoustic diversity.
- **Interference residual scaling inconsistency:** In `dataset.py`, the training-time residual can include a target-speech component when the target belongs to a `-3 dB` source slot (`s_idx >= 1`).
- **Protocol differences across evaluations:** Protocol 1 (`11.68 dB`) and Protocol 2 (`11.043 dB`) differ in evaluation script and VAD conditioning and must be interpreted separately.
- **Incomplete Stage C schedule and single seed:** Stage C stopped at 3 of 5 planned epochs on a single random seed (`42`).
- **Perceptual metrics and deployment scope:** Perceptual metrics (PESQ, STOI) and public multi-user load testing are not yet included.

### 8.2 Future Work
- Speaker-disjoint train/test partitioning for unseen-speaker generalization.
- Corrected interferer scaling in leakage loss and completion of full Stage C/D convergence schedules.
- Controlled ablations isolating VAD, enrollment count and loss weights across multiple random seeds.
- Addition of PESQ/STOI perceptual metrics and mixture-clustered bootstrap confidence intervals.
- Cross-dataset evaluation and GPU-accelerated deployment benchmarking.

---

## 9. CONCLUSION

This study adapted a pretrained speaker-embedding-free USEF-TFGridNet model (`15,641,885` trainable parameters) to the SANADA multi-speaker dataset via three-stage progressive fine-tuning on an NVIDIA L4 GPU: Stage A (`2,000` two-speaker training pairs), Stage B (`4,000` four-speaker training pairs), and Stage C (`2,000` two-speaker, `4,000` four-speaker and `9,000` nine-speaker training pairs in mixed-speaker `ConcatDataset` training, giving `15,000` training pairs in total at `13.3% / 26.7% / 60.0%`).

Under the baseline-comparison protocol (`1,500` cases), Stage C achieved `11.68 dB` mean SI-SNRi vs. `1.71 dB` for the pretrained baseline (`+9.97 dB`). Under the three-model CPU evaluation with VAD, comprising `4,500` model-case evaluations across `1,500` shared held-out target-extraction cases, Stage C achieved `11.043 dB` overall mean SI-SNRi (`13.996 dB`, `14.749 dB` and `8.739 dB` across two-, four- and nine-speaker mixtures), outperforming `pilot_arm_a` (`9.697 dB`) and `pilot_arm_b` (`9.340 dB`) in SI-SNRi while highlighting a speaker-count-dependent interferer-leakage trade-off for future optimization. Finally, the Stage C model was integrated into a local React, FastAPI and PyTorch web application for interactive target speaker extraction.

---

## REFERENCES
[1] B. Zeng and M. Li, "USEF-TSE: Universal Speaker Embedding Free Target Speaker Extraction," *IEEE Transactions on Audio, Speech, and Language Processing*, vol. 33, pp. 2110–2124, 2025, doi: 10.1109/TASLPRO.2025.3572756.  
[2] Z.-Q. Wang, S. Cornell, S. Choi, Y. Lee, B.-Y. Kim, and S. Watanabe, "TF-GridNet: Integrating Full- and Sub-Band Modeling for Speech Separation," *IEEE/ACM Transactions on Audio, Speech, and Language Processing*, vol. 31, pp. 3221–3236, 2023, doi: 10.1109/TASLP.2023.3304482.  
[3] J. Zhao, S. Gao, and T. Shinozaki, "Time-Domain Target-Speaker Speech Separation with Waveform-Based Speaker Embedding," in *Proc. Interspeech 2020*, pp. 1436–1440, 2020, doi: 10.21437/Interspeech.2020-2108.  
[4] F. Hao, X. Li, and C. Zheng, "X-TF-GridNet: A Time–Frequency Domain Target Speaker Extraction Network with Adaptive Speaker Embedding Fusion," *Information Fusion*, vol. 112, Art. no. 102550, 2024, doi: 10.1016/j.inffus.2024.102550.  

---

## PUBLICATION DECLARATIONS
- **Data Availability:** The SANADA dataset was used for fine-tuning and evaluation; access terms and licensing should be specified per the dataset provider.
- **Code Availability:** Project repository: `https://github.com/arurihelona/USEF-TSE-using-SANADA.git`.
- **Author Contributions:** *(To be completed by the authors.)*
- **Funding:** *(To be completed; state explicitly if no external funding was received.)*
- **Conflict of Interest:** *(To be completed by the authors.)*
- **Acknowledgements:** *(To be completed if applicable.)*
