"""Настройка логирования и глобальных перехватчиков исключений (без side-effects на импорте)."""

from __future__ import annotations

import logging
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Optional

from dicto.constants import CRASH_LOG_FILENAME, HISTORY_LOG_FILENAME, LOG_FILENAME

_crash_log_path: Optional[Path] = None


def append_error_log(log_path: Optional[Path], message: str) -> None:
    """Дописывает ошибку с таймстампом в указанный лог-файл (режим append)."""
    if log_path is None:
        return
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"\n[{ts}] {message}\n")
    except Exception:
        pass


def append_history_log(data_dir: Path, text: str, duration: float = 0.0, tag: str = "") -> None:
    """Дописывает запись диктовки/режима в журнал истории."""
    path = Path(data_dir) / HISTORY_LOG_FILENAME
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        suffix = f" [{tag}]" if tag else ""
        dur_part = f" ({duration:.1f}s)" if duration > 0 else ""
        single_line = " ".join(text.splitlines()).strip()
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"[{ts}]{suffix}{dur_part} {single_line}\n")
    except Exception as exc:
        logging.getLogger("dicto.history").warning("Не удалось записать историю: %s", exc)


def _sys_excepthook(exctype, value, tb) -> None:
    formatted = "".join(traceback.format_exception(exctype, value, tb))
    append_error_log(_crash_log_path, f"UNHANDLED EXCEPTION:\n{formatted}")
    sys.__excepthook__(exctype, value, tb)


def _thread_excepthook(args: threading.ExceptHookArgs) -> None:
    formatted = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
    name = args.thread.name if args.thread else "unknown"
    append_error_log(_crash_log_path, f"UNHANDLED THREAD EXCEPTION ({name}):\n{formatted}")


def setup_logging(data_dir: Path, level: int = logging.INFO) -> tuple[Path, Path]:
    """Инициализирует файловый и консольный логгер в <data_dir>/ без импорт-сайд-эффектов."""
    global _crash_log_path
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)

    log_path = data_dir / LOG_FILENAME
    crash_path = data_dir / CRASH_LOG_FILENAME
    _crash_log_path = crash_path

    root = logging.getLogger()
    root.setLevel(level)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    existing_files = {
        Path(h.baseFilename).resolve()
        for h in root.handlers
        if isinstance(h, logging.FileHandler)
    }
    if log_path.resolve() not in existing_files:
        fh = logging.FileHandler(log_path, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)

    sys.excepthook = _sys_excepthook
    threading.excepthook = _thread_excepthook
    return log_path, crash_path
