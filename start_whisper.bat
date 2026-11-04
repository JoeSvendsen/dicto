@echo off
cd /d "%~dp0"
echo ==================================================
echo         WhisperType AI - Startup
echo ==================================================
echo.
echo Terminating previous Whisper instance if any...
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"CommandLine LIKE '%%whisper-dictate.py%%'\" | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }" >nul 2>&1
timeout /t 1 /nobreak >nul

echo Launching WhisperType in background...
start "" "venv\Scripts\pythonw.exe" whisper-dictate.py

echo.
echo WhisperType is starting up!
echo Model loading takes ~8-10 seconds.
echo Please look for the microphone icon in the system tray near the clock.
echo.
timeout /t 3 >nul
