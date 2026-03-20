@echo off
REM ─────────────────────────────────────────────────────────────────
REM  Aereo SOH Tool — Windows .exe builder
REM  Run this script from the soh_tool directory.
REM  Requirements: Python 3.10+, pip install -r requirements.txt
REM ─────────────────────────────────────────────────────────────────

echo [1/3] Installing dependencies...
pip install -r requirements.txt --quiet
pip install pyinstaller --quiet

echo [2/3] Building executable...
pyinstaller ^
    --onefile ^
    --windowed ^
    --name "Aereo_SOH_Tool" ^
    --icon NONE ^
    --add-data "baseline.json;." ^
    --hidden-import PyQt6.QtCore ^
    --hidden-import PyQt6.QtGui ^
    --hidden-import PyQt6.QtWidgets ^
    --hidden-import pyqtgraph ^
    --hidden-import scipy.signal ^
    --hidden-import scipy.interpolate ^
    --hidden-import reportlab ^
    --hidden-import reportlab.platypus ^
    --hidden-import reportlab.lib ^
    soh_tool.py

echo [3/3] Done.
echo Output: dist\Aereo_SOH_Tool.exe
pause
