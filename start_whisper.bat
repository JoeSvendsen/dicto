@echo off
cd /d "%~dp0"
echo ==================================================
echo         WhisperType AI - Startup
echo ==================================================
echo.
echo Launching WhisperType in background...
start "" "venv\Scripts\pythonw.exe" whisper-dictate.py

echo.
echo WhisperType is starting up!
echo Model loading takes ~8-10 seconds.
echo Please look for the microphone icon in the system tray near the clock.
echo.
ping 127.0.0.1 -n 3 >nul
