"""
whisper-transcribe.py - Клиент-диспетчер транскрибации файлов из Проводника.
Проверяет мьютекс диктовщика Windows. При наличии - отправляет задачу в сокет
127.0.0.1:48123 (без дублирования VRAM). Если диктовщик выключен - выполняет
одиночную автономную транскрибацию под защитой WhisperStandalone_Mutex.
"""

import sys
import os
import time
import socket
import json
import ctypes
from pathlib import Path

MUTEX_NAME = "WhisperDiktiertool_Mutex"
STANDALONE_MUTEX_NAME = "WhisperStandalone_Mutex"
IPC_HOST = "127.0.0.1"
IPC_PORT = 48123


def show_alert(title: str, message: str, icon: int = 0x10) -> None:
    """Win32 GUI диалог с ошибкой/предупреждением (для pythonw)."""
    try:
        MB_OK = 0x00000000
        MB_TOPMOST = 0x00040000
        ctypes.windll.user32.MessageBoxW(0, message, title, MB_OK | icon | MB_TOPMOST)
    except Exception:
        print(f"[{title}] {message}", file=sys.stderr)


def is_dictation_tool_running() -> bool:
    """Проверяет наличие системного мьютекса запущенного диктовщика."""
    SYNCHRONIZE = 0x00100000
    try:
        h_mutex = ctypes.windll.kernel32.OpenMutexW(SYNCHRONIZE, False, MUTEX_NAME)
        if h_mutex:
            ctypes.windll.kernel32.CloseHandle(h_mutex)
            return True
    except Exception:
        pass
    return False


def send_to_server(file_path: str) -> bool:
    """Ожидает готовности сокета до 12 секунд и отправляет задачу в очередь."""
    req = {
        "action": "transcribe_file",
        "file_path": os.path.abspath(file_path),
        "language": "ru",
        "vad_filter": True,
    }
    payload = json.dumps(req).encode("utf-8") + b"\n"

    t_start = time.time()
    while time.time() - t_start < 12.0:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(2.0)
            s.connect((IPC_HOST, IPC_PORT))
            s.sendall(payload)
            data = s.recv(4096)
            s.close()
            resp = json.loads(data.decode("utf-8"))
            if resp.get("status") == "queued":
                return True
            else:
                show_alert("Whisper-Type", f"Ошибка сервера: {resp.get('message')}", 0x10)
                return False
        except (ConnectionRefusedError, socket.timeout, OSError):
            time.sleep(0.5)

    show_alert("Whisper-Type", "Диктовщик запускается, но сервер сокета не ответил за 12 секунд.", 0x30)
    return False


def _load_app_config(script_dir: Path) -> dict:
    """Читает whisper-config.json относительно папки скрипта (работает с любого CWD)."""
    cfg_path = script_dir / "whisper-config.json"
    if not cfg_path.exists():
        return {}
    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def run_standalone(file_path: str) -> None:
    """Автономная транскрибация при выключенном диктовщике (с защитой от параллелизма)."""
    h_mutex = None
    engine = None
    try:
        h_mutex = ctypes.windll.kernel32.CreateMutexW(None, True, STANDALONE_MUTEX_NAME)
        if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            show_alert("Whisper-Type", "Другой процесс локальной транскрибации уже выполняется.", 0x30)
            sys.exit(0)

        script_dir = Path(__file__).resolve().parent
        if str(script_dir) not in sys.path:
            sys.path.insert(0, str(script_dir))

        from asr_engines import load_engine_with_fallback
        from file_transcriber import transcribe_file

        config = _load_app_config(script_dir)
        error_log_path = script_dir / "whisper-error.log"

        def _on_fallback(err: Exception) -> None:
            show_alert(
                "Whisper-Type",
                f"Не удалось загрузить TinyASR ({err}). Используется запасной движок Whisper.",
                0x30,
            )

        engine = load_engine_with_fallback(
            config=config,
            error_log_path=error_log_path,
            on_fallback=_on_fallback,
        )
        res = transcribe_file(model=engine, file_path=file_path, language="ru")
        show_alert("Whisper-Type", f"Транскрибация завершена: {os.path.basename(file_path)}", 0x40)
    except Exception as e:
        show_alert("Whisper-Type Ошибка", f"Ошибка локальной транскрибации: {e}", 0x10)
    finally:
        if engine is not None:
            try:
                engine.unload()
            except Exception:
                pass
        if h_mutex:
            ctypes.windll.kernel32.CloseHandle(h_mutex)


def main() -> None:
    try:
        if len(sys.argv) < 2:
            show_alert("Whisper-Type", "Не указан файл для транскрибации.\nИспользуйте контекстное меню Проводника.", 0x30)
            sys.exit(1)

        file_path = sys.argv[1].strip('"')
        if not os.path.exists(file_path):
            show_alert("Whisper-Type", f"Файл не найден:\n{file_path}", 0x10)
            sys.exit(1)

        if is_dictation_tool_running():
            # Диктовщик активен или грузится: переход в fallback категорически запрещен (D-02)
            success = send_to_server(file_path)
            sys.exit(0 if success else 1)
        else:
            # Автономный режим
            run_standalone(file_path)
            sys.exit(0)
    except Exception as e:
        show_alert("Whisper-Type Непредвиденная ошибка", str(e), 0x10)
        sys.exit(1)


if __name__ == "__main__":
    main()
