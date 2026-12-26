#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATASETS_DIR="${DATASETS_DIR:-/content/drive/MyDrive/SANADA}"
INIT_CKPT="${INIT_CKPT:-${SCRIPT_DIR}/../../the_actual_frontend_backend/usef tse project/backend/checkpoints/best_stage_c_sanada.pt}"
SAVE_DIR="${SAVE_DIR:-${SCRIPT_DIR}/runs/arm_a_original}"
EPOCHS="${EPOCHS:-2}"

python3 "${SCRIPT_DIR}/src_exp/train_ab.py" \
  --arm arm_a_original \
  --epochs "${EPOCHS}" \
  --lr 2e-5 \
  --batch-size 4 \
  --accum-steps 2 \
  --seed 42 \
  --num-workers 2 \
  --device cuda \
  --mix-type curriculum \
  --loss-type composite \
  --stft-loss-weight 0.5 \
  --leakage-loss-weight 0.1 \
  --num-enroll-samples 2 \
  --use-vad \
  --datasets-dir "${DATASETS_DIR}" \
  --init-checkpoint "${INIT_CKPT}" \
  --save-dir "${SAVE_DIR}"
