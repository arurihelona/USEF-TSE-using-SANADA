# SANADA Target Speaker Extraction: GPU Cluster Training & Reproduction Guide

This guide is prepared for faculty advisors, cluster administrators, and researchers who wish to inspect, reproduce, or run **full-dataset fine-tuning** of the **USEF-TFGridNet** model on the **SANADA** acoustic dataset.

---

## 1. Executive Summary & Current Status

- **Task**: Target Speaker Extraction (TSE) — isolate an enrollment speaker's voice from a 2-speaker mixed acoustic recording using a clean reference sample of the target speaker.
- **Model Architecture**: **USEF-TFGridNet** (Universal Speaker Extraction Front-end combined with Time-Frequency GridNet).
  - Pretrained Base: Official WSJ0-2mix weights (`pretrained_model/usef_tfgridnet_wsj02mix.pth.tar`, 11.23M parameters).
  - Fine-Tuned Checkpoint: `experiments/fine_tuned/best_sanada_usef.pt` (188 MB).
- **Completed Baseline vs. Fine-Tuned Results**:
  - Baseline Mean SI-SNRi: **+6.79 dB**
  - Fine-Tuned Mean SI-SNRi: **+14.35 dB**
  - **Net Gain on SANADA**: **+7.55 dB** improvement.
  - Functional Test Suite: 10/10 test extractions passed (Mean SI-SNRi: **+13.04 dB**, Speaker Discrimination Margin: **+43.55 dB**, zero audio clipping, zero silent outputs).
- **Current Motivation for Cluster Run**:
  - The preliminary fine-tuning was performed using a curriculum cap of 400 samples/epoch over 5 epochs.
  - The complete dataset contains **2,000 extraction pairs** (1,000 mixtures). Running an un-capped 10-epoch training run on a university GPU cluster allows the model to learn the full diversity of acoustic environments and speaker combinations for final thesis/publication benchmarks.

---

## 2. Dataset Architecture & Split Partitioning

The SANADA dataset in `datasets/SANADA/Org_Fsd_Mix/Org_Mix_2_Sounds/` is strictly partitioned as follows:

| Split | Mixtures | Extraction Pairs | Audio Length | Sampling Rate | Status |
|---|---|---|---|---|---|
| **train** | 1,000 | **2,000** | 8.0 s | 16,000 Hz | Used for model optimization |
| **val** | 100 | **200** | 8.0 s | 16,000 Hz | Used for ReduceLROnPlateau & checkpoint selection |
| **test** | 100 | **200** | 8.0 s | 16,000 Hz | **Strictly held-out & untouched** |

> [!IMPORTANT]
> The test set (`Org_Mix_2_Sounds/test`) is completely isolated and is **never** presented during training or validation. All evaluation scripts compute metrics exclusively on this untouched partition.

---

## 3. Hardware Requirements & GPU Memory Scaling

The model integrates **PyTorch Gradient Checkpointing** on CUDA devices, dramatically lowering activation memory overhead:

| Batch Size | Accumulation Steps | Effective Batch Size | Peak VRAM | Recommended Hardware |
|---|---|---|---|---|
| **1** | 4 | 4 | **2.25 GB** | GTX 1660, RTX 2060, RTX 3050 |
| **2** | 4 | 8 | **3.80 GB** | RTX 3060, RTX 2080, T4 |
| **4** | 2 | 8 | **5.50 GB** | RTX 3080/3090/4090, V100, A5000 |
| **8** | 1 | 8 | **9.50 GB** | A100, H100, RTX A6000 |

*Note: The architecture uses GroupNorm and LayerNorm (no BatchNorm), so varying the batch size will not cause batch normalization collapse or instability.*

---

## 4. Environment Setup

### Prerequisites
- Python 3.9, 3.10, 3.11, or 3.12
- NVIDIA GPU with CUDA 11.8+ or 12.x (or CPU for testing)

### Installation
```bash
# 1. Clone or extract the SANADA_final_Project directory
cd SANADA_final_Project

# 2. Create virtual environment or Conda environment
python3 -m venv .venv
source .venv/bin/activate    # Linux / macOS
# or: .venv\Scripts\activate # Windows

# 3. Install dependencies
pip install --upgrade pip
pip install -r requirements.txt
```

Verify GPU availability:
```bash
python -c "import torch; print('CUDA Available:', torch.cuda.is_available(), '| Device:', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU')"
```

---

## 5. How to Run Cluster Training

Two execution modes are supported:

### Mode 1: Fresh Full-Dataset Training (Recommended for Thesis Benchmark)
Trains the model from the official pretrained WSJ0-2mix weights across all 2,000 training extraction pairs for 10 epochs.

#### On Linux / GPU Server:
```bash
bash train_cluster.sh
```

Or run directly with customized parameters:
```bash
python src/train.py \
    --epochs 10 \
    --batch-size 4 \
    --accum-steps 2 \
    --lr 1e-4 \
    --num-workers 4 \
    --device cuda \
    --max-train-samples 0 \
    --max-val-samples 0 \
    --init-checkpoint pretrained_model/usef_tfgridnet_wsj02mix.pth.tar \
    --save-dir experiments/cluster_full_run
```

#### On SLURM HPC Cluster:
```bash
sbatch train_slurm.slurm
```
Monitor job progress:
```bash
squeue -u $USER
tail -f logs/slurm_*.out
```

#### On Windows Local Machine:
```cmd
train_local_windows.bat
```

---

### Mode 2: Resume & Refine from Existing Fine-Tuned Checkpoint
Continues optimization starting from the student's existing 5-epoch checkpoint (`best_sanada_usef.pt`):

```bash
python src/train.py \
    --epochs 10 \
    --batch-size 4 \
    --accum-steps 2 \
    --lr 5e-5 \
    --num-workers 4 \
    --device cuda \
    --resume \
    --init-checkpoint experiments/fine_tuned/best_sanada_usef.pt \
    --save-dir experiments/cluster_resumed_run
```

---

## 6. Training Command-Line Reference

| Argument | Default | Description |
|---|---|---|
| `--epochs` | `5` | Total number of training epochs (10 recommended for full dataset). |
| `--batch-size` | `1` | Batch size per GPU step (set to 4 on 8GB+ GPUs, 8 on 16GB+ GPUs). |
| `--accum-steps` | `4` | Gradient accumulation steps (Effective Batch = `batch_size * accum_steps`). |
| `--lr` | `1e-4` | Initial Adam learning rate (`5e-5` recommended when resuming). |
| `--num-workers` | `0` | PyTorch DataLoader worker threads (set to 4 on Linux cluster). |
| `--device` | `auto` | Execution device (`cuda`, `cuda:0`, or `cpu`). |
| `--max-train-samples` | `0` | Training samples cap per epoch (`0` = un-capped full 2,000 pairs). |
| `--max-val-samples` | `0` | Validation samples cap per epoch (`0` = un-capped full 200 pairs). |
| `--init-checkpoint` | `wsj02mix` | Initial weights (`pretrained_model/usef_tfgridnet_wsj02mix.pth.tar` or any `.pt` file). |
| `--resume` | `False` | Flag to restore optimizer state and advance epoch counter. |
| `--save-dir` | `experiments/fine_tuned` | Output folder for `best_sanada_usef.pt`, `latest_checkpoint.pt`, and `training_log.json`. |

---

## 7. Evaluating Trained Models on the Test Set

After training completes, evaluate the newly trained checkpoint against the baseline on the untouched test partition:

```bash
# Evaluate on 10 test samples (20 extractions)
python src/evaluate.py --checkpoint experiments/cluster_full_run/best_sanada_usef.pt --num-samples 10

# Evaluate on ALL 100 test mixtures (200 extractions)
python src/evaluate.py --checkpoint experiments/cluster_full_run/best_sanada_usef.pt --num-samples 0
```

The script outputs:
1. Per-sample SI-SNR, SI-SNRi, and Delta Improvement in dB.
2. Summary statistics (Mean, Median, Standard Deviation, Max Gain).
3. JSON report: `outputs/evaluation_results/comparison_baseline_vs_finetuned.json`.
4. CSV table: `outputs/evaluation_results/comparison_baseline_vs_finetuned.csv`.
5. Extracted WAV recordings: `outputs/extracted_audio/fine_tuned/`.

---

## 8. Preserving the Working Full-Stack Application

The working web application (FastAPI backend + Vite/React frontend) is located in `usef tse project/`.
- It currently references `best_sanada_usef.pt` in `backend/checkpoints/`.
- If a new, superior checkpoint is trained on the cluster, deploy it to the web application simply by copying:
  ```bash
  cp experiments/cluster_full_run/best_sanada_usef.pt "usef tse project/backend/checkpoints/best_sanada_usef.pt"
  ```
- The existing working checkpoint and web application remain completely operational and untouched.
