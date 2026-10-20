@echo off
cd /d "%~dp0"
taskkill /F /IM pythonw.exe >nul 2>&1
ping 127.0.0.1 -n 2 >nul
start "" "%~dp0venv\Scripts\pythonw.exe" "%~dp0whisper-dictate.py"
