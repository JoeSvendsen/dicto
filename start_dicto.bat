@echo off
chcp 65001 >nul 2>&1
set "ROOT=%~dp0"
cd /d "%ROOT%"
if exist "%ROOT%venv\Scripts\pythonw.exe" (
    start "" /D "%ROOT%" "%ROOT%venv\Scripts\pythonw.exe" -m dicto
) else (
    start "" /D "%ROOT%" pythonw -m dicto
)
