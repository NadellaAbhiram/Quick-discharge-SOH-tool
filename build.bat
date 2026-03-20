@echo off
REM build.bat - PyInstaller build script for Battery SOH Estimator
REM Generates dist/BatterySOH.exe (one-file, windowed app)

echo Building Battery SOH Estimator...
echo.

pyinstaller ^
  --onefile ^
  --windowed ^
  --icon=assets/icon.ico ^
  --name="BatterySOH" ^
  --add-data="assets;assets" ^
  --hidden-import=customtkinter ^
  --hidden-import=msal ^
  --hidden-import=matplotlib ^
  --hidden-import=scipy ^
  src/main.py

echo.
echo Build complete. Check dist/BatterySOH.exe
echo.
pause
