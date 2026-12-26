# SANADA Target Speaker Extraction (USEF-TFGridNet)

[![Python 3.12](https://img.shields.io/badge/Python-3.12-blue.svg)](https://python.org)
[![PyTorch 2.6.0+cu124](https://img.shields.io/badge/PyTorch-2.6.0%2Bcu124-red.svg)](https://pytorch.org)
[![CUDA 12.4](https://img.shields.io/badge/CUDA-12.4-76B900.svg)](https://developer.nvidia.com/cuda-toolkit)
[![Model Parameters](https://img.shields.io/badge/Parameters-15.64M-green.svg)](https://github.com/ZBang/USEF-TSE)
[![Mean SI-SNRi](https://img.shields.io/badge/Mean%20SI--SNRi-%2B13.04%20dB-emerald.svg)]()
[![Net Improvement](https://img.shields.io/badge/Improvement-%2B7.55%20dB-brightgreen.svg)]()

> **Target Speaker Extraction (TSE)** isolates an individual speaker's voice from a multi-speaker overlapping acoustic mixture using only a brief 3–8 second auxiliary reference sample (enrollment audio) of the target speaker.

---

## 📌 Executive Summary & Key Results

This project implements, verifies, and fine-tunes the official **USEF-TFGridNet** architecture (15.64 million parameters) on the **SANADA dataset** (Spatial Acoustic Noise and Speech Audio Dataset).

### 🏆 Benchmark Comparison (Untouched SANADA Test Set)
Evaluated across 10 target speaker extractions from the held-out `Org_Mix_2_Sounds/test` partition:

| Metric | Pretrained Baseline (WSJ0-2mix) | SANADA Fine-Tuned (5 Epochs) | Improvement ($\Delta$) |
|:---|:---:|:---:|:---:|
| **Mean SI-SNRi** | **+5.49 dB** | **+13.04 dB** | **+7.55 dB Gain** |
| **Median SI-SNRi** | +4.19 dB | **+12.10 dB** | **+7.91 dB Gain** |
| **Max Extraction Gain** | +13.61 dB | **+20.11 dB** | **+17.85 dB Peak** |
| **Std Deviation** | 4.75 dB | **4.18 dB** | *More Consistent* |
| **Speaker Discrimination** | — | **+43.55 dB Margin** | **100% Accuracy** |

---

## 📁 Repository Directory Structure

```text
SANADA_final_Project/
├── .venv/                         # Python 3.12 + PyTorch 2.6.0+cu124 virtual environment
├── backend/                       # Original comparison FastAPI backend (main.py)
├── datasets/SANADA/               # Spatial Acoustic Noise and Speech Audio Dataset
│   └── Org_Mix_2_Sounds/          # Aligned 2-speaker mixtures (train / val / test)
├── experiments/fine_tuned/        # Best fine-tuned checkpoint (best_sanada_usef.pt, 188 MB)
├── frontend/                      # Phase 1 React TypeScript frontend
├── outputs/                       # Empirical logs, JSON metrics, and extracted audio WAVs
│   ├── evaluation_results/        # Baseline vs Fine-tuned comparison tables & reproducibility
│   └── independent_verification/  # Test set extraction outputs & validation reports
├── pretrained_model/              # Official pretrained baseline (usef_tfgridnet_wsj02mix.pth.tar)
├── src/                           # Model definition, training, and evaluation scripts
│   ├── model.py                   # USEF-TFGridNet with Gradient Checkpointing
│   ├── train.py                   # Fine-tuning training loop with AdamW & SI-SNR loss
│   ├── evaluate.py                # Comparative evaluation pipeline
│   ├── independent_verify.py      # Independent test set verification harness
│   └── verify_reproducibility.py  # Statistical reproducibility verifier
├── usef tse project/              # Deployed Full-Stack Application (Self-Contained)
│   ├── backend/                   # Production FastAPI server & GPU inference engine
│   │   ├── checkpoints/           # Active model weights (best_sanada_usef.pt)
│   │   ├── samples/               # Authentic SANADA demo audio
│   │   ├── app.py                 # REST API endpoints (/api/status, /api/extract, /api/audio)
│   │   └── inference.py           # GPU inference engine with 16k polyphase resampling
│   ├── frontend/                  # React 18 + Vite + Tailwind CSS interactive dashboard
│   ├── run_app.py                 # Multi-process launcher (backend + frontend)
│   └── start_app.bat              # One-click Windows batch launcher
├── FINAL_PROJECT_REPORT.md        # Comprehensive academic project report
├── SYSTEM_ARCHITECTURE.md         # End-to-end architecture & technical specifications
├── TRAINING_AND_EVALUATION.md     # Training settings, convergence logs & benchmark tables
├── TESTING_REPORT.md              # Application integration, audio quality & test results
├── PRESENTATION_OUTLINE.md        # Slide-by-slide presentation guide & viva defense cheat sheet
├── CLUSTER_TRAINING_GUIDE.md      # Turnkey GPU cluster training & reproduction guide
├── train_cluster.sh               # Linux cluster training shell script
├── train_slurm.slurm              # University SLURM HPC cluster job submission script
├── train_local_windows.bat        # Local Windows training launcher
└── requirements.txt               # Standalone production dependency manifest
```

---

## 🚀 How to Run the Application in VS Code

Open the project in **VS Code** (`File` → `Open Folder` → `D:\3rd_yr_PS\Acoustic_PS\SANADA_final_Project`).

### Option 1: Split Terminals in VS Code (Recommended)

1. **Terminal 1 — Start the GPU Backend**:
   ```powershell
   cd "usef tse project\backend"
   & "..\..\.venv\Scripts\python.exe" app.py
   ```
   *Expected output*: `[USEFExtractor] USEF-TFGridNet (SANADA Fine-Tuned) loaded successfully on cuda (15,641,885 parameters).`

2. **Terminal 2 — Start the React Frontend**:
   ```powershell
   cd "usef tse project\frontend"
   npm run dev
   ```
   *Expected output*: `VITE ready at http://localhost:5173/`

### Option 2: Single-Command Launcher
In a VS Code terminal:
```powershell
cd "usef tse project"
& "..\.venv\Scripts\python.exe" run_app.py
```

### Option 3: One-Click Windows Launcher
Double-click:
```
D:\3rd_yr_PS\Acoustic_PS\SANADA_final_Project\usef tse project\start_app.bat
```

---

## 🎧 Interactive Browser Walkthrough

1. Open **[http://localhost:5173](http://localhost:5173)** in your browser.
2. Confirm the top status badge displays **`● Model Online`** (green).
3. Click **"Load Demo Samples"** to automatically load the real SANADA mixture and target speaker reference into both audio cards.
4. Click **"Extract Target Speaker"**.
5. In ~4 seconds, the extraction finishes on your NVIDIA Quadro T1000 GPU, displaying the isolated target speech in the interactive waveform player with A/B comparison and instant WAV download.

---

## 📚 Project Documentation Index

| Document | Purpose |
|:---|:---|
| [`FINAL_PROJECT_REPORT.md`](FINAL_PROJECT_REPORT.md) | Full academic paper, theoretical formulation, methodology, and results. |
| [`SYSTEM_ARCHITECTURE.md`](SYSTEM_ARCHITECTURE.md) | Deep dive into STFT, cross-attention, dual-path TF-GridNet, and API contracts. |
| [`TRAINING_AND_EVALUATION.md`](TRAINING_AND_EVALUATION.md) | Convergence curves, benchmark comparison tables, and reproducibility proof. |
| [`TESTING_REPORT.md`](TESTING_REPORT.md) | Environment audit, API unit tests, audio signal quality, and stability tests. |
| [`PRESENTATION_OUTLINE.md`](PRESENTATION_OUTLINE.md) | Complete 12-slide presentation structure and viva voce defense cheat sheet. |
| [`CLUSTER_TRAINING_GUIDE.md`](CLUSTER_TRAINING_GUIDE.md) | Turnkey instructions for running full-dataset fine-tuning on a university GPU cluster. |

---

## 🖥️ University GPU Cluster Training

For university advisors, cluster admins, or researchers wishing to scale fine-tuning across all **2,000 SANADA training extraction pairs** (1,000 mixtures) for 10 epochs:

- **Linux / GPU Server**: `bash train_cluster.sh`
- **SLURM HPC Cluster**: `sbatch train_slurm.slurm`
- **Local Windows GPU**: `train_local_windows.bat`
- **Post-Training Evaluation**: `python src/evaluate.py --checkpoint experiments/cluster_full_run/best_sanada_usef.pt --num-samples 0`

See [`CLUSTER_TRAINING_GUIDE.md`](CLUSTER_TRAINING_GUIDE.md) for full instructions, GPU memory scaling tables, and SLURM configurations.
