@echo off
cd /d "%~dp0"
echo ============================================================
echo  Durg-Raipur Smart Traffic - Real API Data Collector
echo ============================================================
echo.
python collect_real_dataset.py --interval 900 --loops 0 --require-api --auto-train
pause
