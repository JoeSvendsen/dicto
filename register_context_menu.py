"""
register_context_menu.py - Регистрация пункта "Транскрибировать (Whisper)"
в контекстном меню Проводника Windows без прав администратора (в ветке HKCU).
Поддерживает флаги --register и --unregister.
"""

import sys
import os
import winreg

MEDIA_EXTENSIONS = [
    ".mp3", ".m4a", ".wav", ".ogg", ".opus", ".flac",
    ".aac", ".wma", ".mp4", ".mkv", ".mov", ".webm"
]

SUBKEY_NAME = "WhisperTranscribe"
BASE_KEY = r"Software\Classes\SystemFileAssociations"


def get_command_line() -> str:
    """Генерирует экранированную командную строку запуска клиента."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    venv_pythonw = os.path.join(script_dir, "venv", "Scripts", "pythonw.exe")
    if os.path.exists(venv_pythonw):
        pythonw = venv_pythonw
    else:
        python_dir = os.path.dirname(sys.executable)
        pythonw = os.path.join(python_dir, "pythonw.exe")
        if not os.path.exists(pythonw):
            pythonw = sys.executable

    script_path = os.path.join(script_dir, "whisper-transcribe.py")
    return f'"{pythonw}" "{script_path}" "%1"'


def register_menu() -> int:
    """Регистрирует пункт контекстного меню для 12 медиа-расширений в HKCU."""
    command_str = get_command_line()
    count = 0

    for ext in MEDIA_EXTENSIONS:
        try:
            key_path = fr"{BASE_KEY}\{ext}\shell\{SUBKEY_NAME}"
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "Транскрибировать (Whisper)")
                winreg.SetValueEx(key, "Icon", 0, winreg.REG_SZ, r"%SystemRoot%\System32\shell32.dll,168")
                winreg.SetValueEx(key, "MultiSelectModel", 0, winreg.REG_SZ, "Single")

            cmd_key_path = fr"{key_path}\command"
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, cmd_key_path, 0, winreg.KEY_SET_VALUE) as cmd_key:
                winreg.SetValueEx(cmd_key, "", 0, winreg.REG_SZ, command_str)
            count += 1
        except Exception as e:
            print(f"Ошибка регистрации для {ext}: {e}", file=sys.stderr)

    print(f"Успешно зарегистрировано контекстное меню для {count}/{len(MEDIA_EXTENSIONS)} расширений в HKCU.")
    print("Внимание для Windows 11: Пункт меню доступен через Shift+F10 или 'Показать дополнительные параметры'.")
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

    print(f"Успешно удалено контекстное меню для {count} расширений из HKCU.")
    return count


if __name__ == "__main__":
    if "--unregister" in sys.argv:
        unregister_menu()
    else:
        register_menu()
