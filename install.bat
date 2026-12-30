@echo off
chcp 65001 >nul 2>&1
title Dicto - Setup
echo.
echo ============================================
echo   Dicto - Windows Setup
echo ============================================
echo.

where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH.
    echo         Download: https://www.python.org/downloads/
    pause
    exit /b 1
)

if not exist "%~dp0venv\Scripts\python.exe" (
    echo Creating virtual environment in venv\ ...
    python -m venv "%~dp0venv"
    if errorlevel 1 (
        echo [ERROR] Failed to create venv.
        pause
        exit /b 1
    )
)

"%~dp0venv\Scripts\python.exe" "%~dp0setup_dicto.py" %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
    echo.
    echo [ERROR] Setup finished with code %RC%. See messages above.
    pause
    exit /b %RC%
)

echo.
pause
