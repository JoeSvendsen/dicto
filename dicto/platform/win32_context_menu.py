"""Управление контекстным меню Проводника Windows (HKCU, без прав администратора)."""

from __future__ import annotations

import os
import sys
import winreg
from pathlib import Path
from typing import Optional

from dicto.constants import CONTEXT_MENU_KEY_NAME, CONTEXT_MENU_LABEL, MEDIA_EXTENSIONS as _CONST_EXTENSIONS

MEDIA_EXTENSIONS = list(_CONST_EXTENSIONS)
SUBKEY_NAME = CONTEXT_MENU_KEY_NAME
BASE_KEY = r"Software\Classes\SystemFileAssociations"


def get_command_line(
    python_exe: Optional[Path] = None,
    script_path: Optional[Path] = None,
) -> str:
    """Генерирует экранированную командную строку запуска клиента транскрибации."""
    project_root = Path(__file__).resolve().parent.parent.parent

    if python_exe is not None:
        pythonw = str(python_exe)
    else:
        venv_pythonw = project_root / "venv" / "Scripts" / "pythonw.exe"
        if venv_pythonw.exists():
            pythonw = str(venv_pythonw)
        else:
            candidate = Path(sys.executable).parent / "pythonw.exe"
            pythonw = str(candidate if candidate.exists() else sys.executable)

    target_script = str(script_path if script_path is not None else (project_root / "whisper-transcribe.py"))
    return f'"{pythonw}" "{target_script}" "%1"'


def is_registered() -> bool:
    """Проверяет, зарегистрирован ли пункт контекстного меню хотя бы для первого расширения."""
    key_path = fr"{BASE_KEY}\{MEDIA_EXTENSIONS[0]}\shell\{SUBKEY_NAME}"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_READ):
            return True
    except OSError:
        return False


def register_menu(
    python_exe: Optional[Path] = None,
    script_path: Optional[Path] = None,
    label: str = CONTEXT_MENU_LABEL,
) -> int:
    """Регистрирует пункт контекстного меню для 12 медиа-расширений в HKCU."""
    command_str = get_command_line(python_exe=python_exe, script_path=script_path)
    count = 0

    for ext in MEDIA_EXTENSIONS:
        try:
            key_path = fr"{BASE_KEY}\{ext}\shell\{SUBKEY_NAME}"
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, label)
                winreg.SetValueEx(key, "Icon", 0, winreg.REG_SZ, r"%SystemRoot%\System32\shell32.dll,168")
                winreg.SetValueEx(key, "MultiSelectModel", 0, winreg.REG_SZ, "Single")

            cmd_key_path = fr"{key_path}\command"
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, cmd_key_path, 0, winreg.KEY_SET_VALUE) as cmd_key:
                winreg.SetValueEx(cmd_key, "", 0, winreg.REG_SZ, command_str)
            count += 1
        except Exception as e:
            print(f"Ошибка регистрации для {ext}: {e}", file=sys.stderr)

    return count


def unregister_menu() -> int:
    """Чисто удаляет ключи контекстного меню для всех 12 расширений из HKCU."""
    count = 0
    for ext in MEDIA_EXTENSIONS:
        try:
            key_path = fr"{BASE_KEY}\{ext}\shell\{SUBKEY_NAME}"
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, fr"{key_path}\command")
            except FileNotFoundError:
                pass
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)
                count += 1
            except FileNotFoundError:
                pass
        except Exception as e:
            print(f"Ошибка удаления для {ext}: {e}", file=sys.stderr)

    return count
