@echo off
SET EXP_DIR=%~dp0
SET PYTHON=D:\3rd_yr_PS\Acoustic_PS\SANADA_final_Project\.venv\Scripts\python.exe
SET DATASETS_DIR=D:\3rd_yr_PS\Acoustic_PS\SANADA_final_Project\datasets
SET INIT_CKPT=%EXP_DIR%..\..\the_actual_frontend_backend\usef tse project\backend\checkpoints\best_stage_c_sanada.pt
SET SAVE_DIR=%EXP_DIR%runs\arm_a_original

"%PYTHON%" "%EXP_DIR%src_exp\train_ab.py" ^
  --arm arm_a_original ^
  --epochs 2 ^
  --lr 2e-5 ^
  --batch-size 1 ^
  --accum-steps 8 ^
  --seed 42 ^
  --num-workers 0 ^
  --device cuda ^
  --mix-type curriculum ^
  --loss-type composite ^
  --stft-loss-weight 0.5 ^
  --leakage-loss-weight 0.1 ^
  --num-enroll-samples 2 ^
  --use-vad ^
  --datasets-dir "%DATASETS_DIR%" ^
  --init-checkpoint "%INIT_CKPT%" ^
  --save-dir "%SAVE_DIR%"
