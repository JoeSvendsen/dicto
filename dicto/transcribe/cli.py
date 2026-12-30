"""CLI-диспетчер транскрибации медиафайлов Dicto (без прямых Win32-импортов)."""

from __future__ import annotations

import json
import os
import socket
import sys
import time
from pathlib import Path
from typing import Optional

from dicto.asr.manager import load_engine_with_fallback
from dicto.config import load_config
from dicto.constants import (
    APP_NAME,
    DEFAULT_LANGUAGE,
    IPC_HOST,
    IPC_PORT,
    IPC_READY_TIMEOUT_SEC,
    IPC_RETRY_INITIAL_DELAY_SEC,
    IPC_RETRY_MAX_DELAY_SEC,
    LOG_FILENAME,
    SINGLE_INSTANCE_MUTEX_NAME,
    STANDALONE_MUTEX_NAME,
)
from dicto.platform import PlatformAdapter, get_platform
from dicto.transcribe.file_transcriber import transcribe_file


def _resolve_platform(platform: Optional[PlatformAdapter] = None) -> PlatformAdapter:
    return platform if platform is not None else get_platform()


def send_to_server(
    file_path: str,
    *,
    host: str = IPC_HOST,
    port: int = IPC_PORT,
    language: str = DEFAULT_LANGUAGE,
    timeout_sec: float = IPC_READY_TIMEOUT_SEC,
    initial_delay_sec: float = IPC_RETRY_INITIAL_DELAY_SEC,
    max_delay_sec: float = IPC_RETRY_MAX_DELAY_SEC,
    platform: Optional[PlatformAdapter] = None,
) -> bool:
    """Отправляет задачу в работающий IPC-сервер Dicto с exponential backoff."""
    plat = _resolve_platform(platform)
    req = {
        "action": "transcribe_file",
        "file_path": os.path.abspath(file_path),
        "language": language,
        "vad_filter": True,
    }
    payload = json.dumps(req).encode("utf-8") + b"\n"

    deadline = time.monotonic() + max(0.0, timeout_sec)
    delay = max(0.005, initial_delay_sec)

    while True:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(2.0)
                s.connect((host, port))
                s.sendall(payload)
                data = s.recv(4096)
            resp = json.loads(data.decode("utf-8"))
            if resp.get("status") == "queued":
                return True
            plat.show_alert(APP_NAME, f"Ошибка сервера: {resp.get('message')}", level="error")
            return False
        except (ConnectionRefusedError, socket.timeout, OSError):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(delay, remaining))
            delay = min(delay * 2.0, max_delay_sec)

    plat.show_alert(
        APP_NAME,
        f"Диктовщик запускается, но сервер не ответил за {timeout_sec:.0f} секунд.",
        level="warning",
    )
    return False


def run_standalone(
    file_path: str,
    *,
    app_dir: Optional[Path] = None,
    platform: Optional[PlatformAdapter] = None,
) -> bool:
    """Автономная транскрибация при выключенном диктовщике под защитой single-instance."""
    plat = _resolve_platform(platform)
    guard = plat.acquire_single_instance(STANDALONE_MUTEX_NAME)
    if guard is None:
        plat.show_alert(APP_NAME, "Другой процесс локальной транскрибации уже выполняется.", level="warning")
        return False

    engine = None
    try:
        base_dir = Path(app_dir) if app_dir is not None else Path(__file__).resolve().parent.parent.parent
        data_dir = plat.get_app_data_dir(base_dir)
        config = load_config(data_dir)
        language = str(config.get("whisper", {}).get("language", DEFAULT_LANGUAGE) or DEFAULT_LANGUAGE)
        error_log_path = data_dir / LOG_FILENAME

        def _on_fallback(err: Exception) -> None:
            plat.show_alert(
                APP_NAME,
                f"Не удалось загрузить основной движок ({err}). Выполнен переход на запасной движок.",
                level="warning",
            )

        engine = load_engine_with_fallback(
            config=config,
            error_log_path=error_log_path,
            on_fallback=_on_fallback,
            language=language,
            platform=plat,
        )
        transcribe_file(model=engine, file_path=file_path, language=language)
        plat.show_alert(APP_NAME, f"Транскрибация завершена: {os.path.basename(file_path)}", level="info")
        return True
    except Exception as exc:
        plat.show_alert(f"{APP_NAME} Ошибка", f"Ошибка локальной транскрибации: {exc}", level="error")
        return False
    finally:
        if engine is not None:
            try:
                engine.unload()
            except Exception:
                pass
        guard.release()


def main(argv: Optional[list[str]] = None, platform: Optional[PlatformAdapter] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    plat = _resolve_platform(platform)
    try:
        if not args:
            plat.show_alert(
                APP_NAME,
                "Не указан файл для транскрибации.\nИспользуйте контекстное меню Проводника.",
                level="warning",
            )
            return 1

        file_path = args[0].strip('"')
        if not os.path.exists(file_path):
            plat.show_alert(APP_NAME, f"Файл не найден:\n{file_path}", level="error")
            return 1

        app_dir = Path(__file__).resolve().parent.parent.parent
        cfg = load_config(plat.get_app_data_dir(app_dir))
        language = str(cfg.get("whisper", {}).get("language", DEFAULT_LANGUAGE) or DEFAULT_LANGUAGE)

        if plat.is_instance_running(SINGLE_INSTANCE_MUTEX_NAME):
            ok = send_to_server(file_path, language=language, platform=plat)
            return 0 if ok else 1

        ok = run_standalone(file_path, app_dir=app_dir, platform=plat)
        return 0 if ok else 1
    except Exception as exc:
        plat.show_alert(f"{APP_NAME} Ошибка", str(exc), level="error")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
