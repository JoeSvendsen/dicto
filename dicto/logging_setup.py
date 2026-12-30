"""Настройка логирования и глобальных перехватчиков исключений (без side-effects на импорте)."""

from __future__ import annotations

import logging
import re
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from dicto.constants import CRASH_LOG_FILENAME, HISTORY_LOG_FILENAME, LOG_FILENAME

LEGACY_HISTORY_LOG_FILENAME = "whisper-history.log"
_IGNORED_LOG_TAGS = (
    "[DEBUG]",
    "[PERF]",
    "[STARTUP]",
    "[FEHLER]",
    "OVERFLOW",
    "[POST-PROC",
    "[MAIN]",
    "[TRAY-EXCEPTION]",
)
_RE_NEW_TAGGED = re.compile(
    r"^\[(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})\] \[(DICTATION|VOICE_EDIT|AI_LOOKUP)\](?: \((\d+\.?\d*)s\))? (.+)$"
)
_RE_LEGACY_VE = re.compile(
    r"^\[(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})\].*?\[VOICE-EDIT\]\s*'(.*?)'\s*\+\s*'(.*?)'\s*->\s*'(.*)'$"
)
_RE_LEGACY_AI = re.compile(
    r"^\[(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})\].*?\[AI-LOOKUP\]\s*'(.*?)'\s*\+\s*'(.*?)'\s*->\s*'(.*)'$"
)
_RE_DURATION = re.compile(r"^\[(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})\] \((\d+\.?\d*)s\) (.+)$")
_RE_PLAIN = re.compile(r"^\[(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})\] (.+)$")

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


def _parse_history_line(raw_line: str) -> Optional[dict[str, Any]]:
    """Парсит одну строку из нового (dicto-history.log) или старого (whisper-history.log) журнала."""
    line = raw_line.strip()
    if not line or any(tag in line for tag in _IGNORED_LOG_TAGS):
        return None

    m_new = _RE_NEW_TAGGED.match(line)
    if m_new:
        date_s, time_s, tag, dur_s, payload = m_new.groups()
        duration = float(dur_s) if dur_s else 0.0
        payload = payload.strip()
        if tag == "DICTATION":
            return {
                "type": "dictation",
                "date": date_s,
                "time": time_s,
                "duration": duration,
                "text": payload,
            }
        entry_type = "edit" if tag == "VOICE_EDIT" else "lookup"
        if " -> " in payload:
            prompt, result = payload.split(" -> ", 1)
            return {
                "type": entry_type,
                "date": date_s,
                "time": time_s,
                "duration": duration,
                "prompt": prompt.strip(),
                "text": result.strip(),
            }
        return {
            "type": entry_type,
            "date": date_s,
            "time": time_s,
            "duration": duration,
            "prompt": "",
            "text": payload,
        }

    m_ve = _RE_LEGACY_VE.match(line)
    if m_ve:
        return {
            "type": "edit",
            "date": m_ve.group(1),
            "time": m_ve.group(2),
            "duration": 0.0,
            "prompt": m_ve.group(3).strip(),
            "text": m_ve.group(5).strip(),
        }

    m_ai = _RE_LEGACY_AI.match(line)
    if m_ai:
        return {
            "type": "lookup",
            "date": m_ai.group(1),
            "time": m_ai.group(2),
            "duration": 0.0,
            "prompt": m_ai.group(3).strip(),
            "text": m_ai.group(5).strip(),
        }

    m_dur = _RE_DURATION.match(line)
    if m_dur:
        return {
            "type": "dictation",
            "date": m_dur.group(1),
            "time": m_dur.group(2),
            "duration": float(m_dur.group(3)),
            "text": m_dur.group(4).strip(),
        }

    m_plain = _RE_PLAIN.match(line)
    if m_plain:
        text = m_plain.group(3).strip()
        if not text.startswith("["):
            return {
                "type": "dictation",
                "date": m_plain.group(1),
                "time": m_plain.group(2),
                "duration": 0.0,
                "text": text,
            }
    return None


def _history_log_paths(data_dir: Path) -> list[Path]:
    base = Path(data_dir)
    paths = [base / LEGACY_HISTORY_LOG_FILENAME, base / HISTORY_LOG_FILENAME]
    return [p for p in paths if p.exists() and p.is_file()]


def get_today_stats(data_dir: Path, today_str: Optional[str] = None) -> tuple[int, int, float]:
    """Возвращает (кол-во диктовок, кол-во AI-действий, сэкономленные секунды) за сегодня."""
    target_day = today_str or datetime.now().strftime("%Y-%m-%d")
    dict_count = 0
    edit_count = 0
    total_seconds = 0.0
    try:
        for log_path in _history_log_paths(data_dir):
            with open(log_path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if not line.startswith(f"[{target_day}"):
                        continue
                    entry = _parse_history_line(line)
                    if entry is None:
                        continue
                    etype = entry["type"]
                    if etype == "edit":
                        edit_count += 1
                        total_seconds += 40.0
                    elif etype == "lookup":
                        edit_count += 1
                        total_seconds += 30.0
                    else:
                        dict_count += 1
                        total_seconds += float(entry.get("duration", 0.0))
    except Exception:
        return 0, 0, 0.0
    return dict_count, edit_count, total_seconds


def get_recent_logs(data_dir: Path, max_entries: int = 12) -> list[dict[str, Any]]:
    """Возвращает последние записи истории из whisper-history.log и dicto-history.log."""
    entries: list[dict[str, Any]] = []
    try:
        for log_path in _history_log_paths(data_dir):
            with open(log_path, "r", encoding="utf-8", errors="ignore") as f:
                lines = f.readlines()
            for line in lines[-500:]:
                entry = _parse_history_line(line)
                if entry is not None:
                    entries.append(entry)
    except Exception:
        return []
    entries.sort(key=lambda item: (item.get("date", ""), item.get("time", "")))
    if max_entries <= 0:
        return []
    return entries[-max_entries:]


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
