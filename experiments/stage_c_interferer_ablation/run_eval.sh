#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATASETS_DIR="${DATASETS_DIR:-/content/SANADA_DATA}"
STAGE_C_CKPT="${STAGE_C_CKPT:-${SCRIPT_DIR}/../../the_actual_frontend_backend/usef tse project/backend/checkpoints/best_stage_c_sanada.pt}"
ARM_A_CKPT="${ARM_A_CKPT:-${SCRIPT_DIR}/../../SANADA_PROJECT_BACKUP/checkpoints/AB_TRAINING_RECOVERY/pilot_arm_a_original/latest_checkpoint.pt}"
ARM_B_CKPT="${ARM_B_CKPT:-${SCRIPT_DIR}/../../SANADA_PROJECT_BACKUP/checkpoints/AB_TRAINING_RECOVERY/pilot_arm_b_fixed/latest_checkpoint.pt}"
OUT_DIR="${OUT_DIR:-${SCRIPT_DIR}/runs/three_model_cpu_eval}"

python3 "${SCRIPT_DIR}/src_exp/evaluate_ab_study.py" \
  --ckpt "stage_c=${STAGE_C_CKPT}" \
  --ckpt "pilot_arm_a=${ARM_A_CKPT}" \
  --ckpt "pilot_arm_b=${ARM_B_CKPT}" \
  --mix-types Org_Mix_2_Sounds Org_Mix_4_Sounds Org_Mix_9_Sounds \
  --max-mixtures 0 \
  --use-vad \
  --device cpu \
  --cpu-workers 3 \
  --resume \
  --datasets-dir "${DATASETS_DIR}" \
  --out-dir "${OUT_DIR}"
