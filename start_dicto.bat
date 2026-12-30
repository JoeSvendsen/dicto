@echo off
chcp 65001 >nul 2>&1
set "ROOT=%~dp0"
if exist "%ROOT%venv\Scripts\pythonw.exe" (
    start "" "%ROOT%venv\Scripts\pythonw.exe" -m dicto
) else (
    start "" pythonw -m dicto
)
