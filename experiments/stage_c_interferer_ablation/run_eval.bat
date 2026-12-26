@echo off
SET EXP_DIR=%~dp0
SET PYTHON=python
SET DATASETS_DIR=D:\3rd_yr_PS\Acoustic_PS\SANADA_final_Project\datasets
SET STAGE_C_CKPT=%EXP_DIR%..\..\the_actual_frontend_backend\usef tse project\backend\checkpoints\best_stage_c_sanada.pt
SET ARM_A_CKPT=%EXP_DIR%..\..\SANADA_PROJECT_BACKUP\checkpoints\AB_TRAINING_RECOVERY\pilot_arm_a_original\latest_checkpoint.pt
SET ARM_B_CKPT=%EXP_DIR%..\..\SANADA_PROJECT_BACKUP\checkpoints\AB_TRAINING_RECOVERY\pilot_arm_b_fixed\latest_checkpoint.pt
SET OUT_DIR=%EXP_DIR%runs\three_model_cpu_eval

"%PYTHON%" "%EXP_DIR%src_exp\evaluate_ab_study.py" ^
  --ckpt "stage_c=%STAGE_C_CKPT%" ^
  --ckpt "pilot_arm_a=%ARM_A_CKPT%" ^
  --ckpt "pilot_arm_b=%ARM_B_CKPT%" ^
  --mix-types Org_Mix_2_Sounds Org_Mix_4_Sounds Org_Mix_9_Sounds ^
  --max-mixtures 0 ^
  --use-vad ^
  --device cpu ^
  --cpu-workers 3 ^
  --resume ^
  --datasets-dir "%DATASETS_DIR%" ^
  --out-dir "%OUT_DIR%"
