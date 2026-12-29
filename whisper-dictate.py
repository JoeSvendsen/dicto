"""
Whisper Diktiertool - Sprechen & Text einfuegen
================================================
Druecke CTRL+ALT+D zum Starten/Stoppen der Aufnahme.
Laeuft als System Tray Icon (kein Taskleisten-Eintrag).
Nur eine Instanz laeuft gleichzeitig (Mutex-geschuetzt).

Starten:
    pythonw whisper-dictate.py
"""

import sys
import os
import ctypes
from ctypes import wintypes

# Skript-Verzeichnis als Arbeitsverzeichnis setzen (fuer relative Pfade und Silero)
os.chdir(os.path.dirname(os.path.abspath(__file__)))

# Single-Instance: Windows Mutex verhindert Doppelstart
_mutex = None
if __name__ == "__main__":
    _mutex = ctypes.windll.kernel32.CreateMutexW(None, True, "WhisperDiktiertool_Mutex")
    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        sys.exit(0)

# NVIDIA DLLs fuer CUDA sichtbar machen (cublas, cudnn)
_nvidia_base = os.path.join(
    os.path.dirname(sys.executable), "Lib", "site-packages", "nvidia"
)
_dll_dirs = []
for _lib in ("cublas", "cudnn"):
    _dll_dir = os.path.join(_nvidia_base, _lib, "bin")
    if os.path.isdir(_dll_dir):
        os.add_dll_directory(_dll_dir)
        _dll_dirs.append(_dll_dir)
# Auch PATH erweitern (CTranslate2 laedt DLLs ueber LoadLibrary)
if _dll_dirs:
    os.environ["PATH"] = os.pathsep.join(_dll_dirs) + os.pathsep + os.environ.get("PATH", "")

# D-01: РџСЂРµРґРѕС‚РІСЂР°С‰РµРЅРёРµ С„СЂР°РіРјРµРЅС‚Р°С†РёРё VRAM РІ PyTorch

import time
import math
import re
import json
import threading
import numpy as np
import sounddevice as sd
import keyboard
import pyperclip
import subprocess
import pystray
from PIL import Image, ImageDraw, ImageFilter
import winsound
from enum import Enum
from dataclasses import dataclass
from typing import Optional, List, Dict, Any, Tuple

try:
    import win32gui
    import win32process
    import win32clipboard
except ImportError:
    win32gui = None
    win32process = None
    win32clipboard = None
import asr_engines
import post_processor as pp_module
from ipc_server import FileTranscriptionServer

# Р“Р»РѕР±Р°Р»СЊРЅС‹Р№ РїРµСЂРµС…РІР°С‚С‡РёРє РёСЃРєР»СЋС‡РµРЅРёР№ РґР»СЏ РІСЃРµС… РїРѕС‚РѕРєРѕРІ
def _global_exception_handler(exctype, value, tb):
    import traceback
    try:
        log_path = os.path.join(os.path.dirname(__file__), "whisper-error.log")
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"\n[CRASH {time.strftime('%Y-%m-%d %H:%M:%S')}]\n")
            traceback.print_exception(exctype, value, tb, file=f)
    except Exception:
        pass
    sys.__excepthook__(exctype, value, tb)

sys.excepthook = _global_exception_handler
if hasattr(threading, "excepthook"):
    def _thread_exception_handler(args):
        _global_exception_handler(args.exc_type, args.exc_value, args.exc_traceback)
    threading.excepthook = _thread_exception_handler

# ============================================================
# KONFIGURATION - Hier anpassen
# ============================================================
HOTKEY = "ctrl+alt+d"
SAMPLE_RATE = 16000      # Whisper erwartet 16kHz
MODEL_SIZE = "large-v3-turbo"  # Schneller (~3-5s statt ~12-16s), gute Qualitaet
NO_SPEECH_THRESHOLD = None  # Deaktiviert (no_speech_prob ist bei Deutsch unzuverlaessig)
DEBUG_TRANSCRIPTION = True   # Segment-Details ins History-Log schreiben
SHORT_TEXT_MAX_WORDS = 3     # Bei <= N Woertern: trailing Punkt entfernen
PAUSE_PERIOD_THRESHOLD = 0.40  # Pause >= N Sekunden zwischen Segmenten -> Satzende (Punkt setzen)

# Fachbegriffe die Whisper korrekt erkennen soll (biased den Decoder, kein Performance-Impact)
INITIAL_PROMPT = "CLAUDE.md, Whisper, faster-whisper, Python, CUDA, RTX 4060, committe, pushe, Punkt, YOLO, TryoTrix, CMD, committen, pushen, Commit, Push"

# Gesprochene Satzzeichen в†’ echte Zeichen (Regex-Pattern, case-insensitive)
# Kommas/Leerzeichen vor und nach dem Wort werden mit-konsumiert
SPOKEN_PUNCTUATION = {
    r'[,\s]*[-вЂ“]?\s*(?:РґРІРѕРµС‚РѕС‡РёРµ|doppelpunkt)[,\s]*': ': ',
    r'[,\s]*[-вЂ“]?\s*(?:С‚РѕС‡РєР° СЃ Р·Р°РїСЏС‚РѕР№|semikolon)[,\s]*': '; ',
    r'[,\s]*[-вЂ“]?\s*(?:РІРѕСЃРєР»РёС†Р°С‚РµР»СЊРЅС‹Р№ Р·РЅР°Рє|ausrufezeichen)': '!',
    r'[,\s]*[-вЂ“]?\s*(?:РІРѕРїСЂРѕСЃРёС‚РµР»СЊРЅС‹Р№ Р·РЅР°Рє|fragezeichen)': '?',
    r'[,\s]*[-вЂ“]?\s*(?:С‚РёСЂРµ|РґРµС„РёСЃ|gedankenstrich)[,\s]*': ' - ',
    r'[,\s]*[-вЂ“]?\s*(?:РєРѕСЃР°СЏ С‡РµСЂС‚Р°|СЃР»СЏС€|slash|schrГ¤gstrich)[,\s]*': '/',
    r'[,\s]*[-вЂ“]?\s*(?:РєР°РІС‹С‡РєРё|anfГјhrungszeichen)[,\s]*': '"',
    r'[,\s]*[-вЂ“]?\s*(?:С‚РѕС‡РєР°|punkt)': '.',
    r'[,\s]*[-вЂ“]?\s*(?:Р·Р°РїСЏС‚Р°СЏ|komma)': ', ',
}

# Wortkorrekturen: Whisper-Fehlerkennungen в†’ richtige Schreibweise (Regex, case-insensitive)
WORD_CORRECTIONS = {
    r'\bTrial[\s-]?Tricks?\b': 'TryoTrix',
    r'\bTry[\s-]?o[\s-]?Tricks?\b': 'TryoTrix',
    r'\bTryo[\s-]?Tricks?\b': 'TryoTrix',
    r'\bTry[\s-]?your[\s-]?Tricks?\b': 'TryoTrix',
    r'\bTriotricks?\b': 'TryoTrix',
    r'\bTryotricks?\b': 'TryoTrix',
}

# Bekannte Whisper-Halluzinationen bei Stille (lowercase fuer Vergleich)
HALLUCINATION_PHRASES = {
    # Р СѓСЃСЃРєРёРµ РіР°Р»Р»СЋС†РёРЅР°С†РёРё
    "СЂРµРґР°РєС‚РѕСЂ СЃСѓР±С‚РёС‚СЂРѕРІ РЅ.Р·Р°РєРѕРјРѕР»РґРёРЅР°",
    "СЂРµРґР°РєС‚РѕСЂ СЃСѓР±С‚РёС‚СЂРѕРІ РЅ. Р·Р°РєРѕРјРѕР»РґРёРЅР°",
    "СЂРµРґР°РєС‚РѕСЂ СЃСѓР±С‚РёС‚СЂРѕРІ",
    "РЅ.Р·Р°РєРѕРјРѕР»РґРёРЅР°",
    "РЅ. Р·Р°РєРѕРјРѕР»РґРёРЅР°",
    "[РјСѓР·С‹РєР°]",
    "РјСѓР·С‹РєР°",
    "СЃСѓР±С‚РёС‚СЂС‹",
    "РїРѕРґРїРёСЃС‡РёРєРё",
    "РїСЂРѕРґРѕР»Р¶РµРЅРёРµ СЃР»РµРґСѓРµС‚",
    # РќРµРјРµС†РєРёРµ
    "untertitelung von zdf",
    "untertitel von zdf",
    "untertitelung des zdf",
    "untertitel des zdf",
    "untertitel der amara.org-community",
    "copyright wdr",
    "copyright swr",
    "vielen dank fГјrs zuschauen",
    "vielen dank fГјr's zuschauen",
    "danke fГјrs zuschauen",
    "thanks for watching",
    "thank you for watching",
    "bis zum nГ¤chsten mal",
    "ich danke euch fГјrs zuschauen",
    "tschГјss",
    "vielen dank.",
    "vielen dank",
    "untertitelung des zdf, 2020",
    "untertitelung des zdf 2020",
}
# ============================================================

# Win32 API fuer Fensterverwaltung
user32 = ctypes.windll.user32

# Globale Variablen
recording = False
audio_chunks = []
audio_overflow_count = 0
audio_level = 0.0  # RMS-Pegel 0.0-1.0, wird in audio_callback aktualisiert
model = None
stream = None
target_window = None
tray_icon = None
overlay = None
calm_mode = False  # True = statisches Mic-Icon statt Electric Border
post_processor = None  # РРЅСЃС‚Р°РЅСЃ SmartPostProcessor (D-01..D-08)
_dashboard_toggle = threading.Event()  # Signal von Tray (Links-Klick) an tkinter-Thread
_model_lock = threading.Lock()
_live_dictation_active = threading.Event()
_file_server = None

# Состояния записи, мьютекс и потокобезопасный Stop & Drain (D-01, D-02)
_recording_lock = threading.Lock()
_is_draining = False
_is_transcribing = False

# Иерархия локов (D-01): _model_lock -> _engine_state_lock, _recording_lock -> _engine_state_lock.
# Захват _model_lock <-> _recording_lock строго запрещён.
_engine_state_lock = threading.Lock()
_engine_state_cond = threading.Condition(_engine_state_lock)
_is_switching_engine = True  # True до завершения первичной load_model()
_active_file_jobs = 0
configured_engine_name = asr_engines.DEFAULT_ENGINE_NAME  # Сохранённый выбор пользователя (D-08)
active_engine_name: Optional[str] = None  # Фактически активный движок в памяти (или None при двойном сбое)
_engine_error_message: Optional[str] = None


VOICE_EDIT_HOTKEY = "ctrl+alt+f"

class DictationMode(str, Enum):
    IDLE = "idle"
    DICTATION = "dictation"
    VOICE_EDIT = "voice_edit"
    AI_LOOKUP = "ai_lookup"

@dataclass
class VoiceEditContext:
    selected_text: str
    target_hwnd: int
    original_clipboard: Optional[str]
    is_non_text_clipboard: bool
    created_at: float
    mode: DictationMode = DictationMode.VOICE_EDIT

_current_mode = DictationMode.IDLE
_active_voice_edit_context: Optional[VoiceEditContext] = None

@dataclass
class AILookupContext:
    session_id: int
    selected_text: str
    target_hwnd: int
    cursor_x: int
    cursor_y: int
    work_area: tuple[int, int, int, int]
    created_at: float
    original_clipboard: Optional[str] = None
    is_non_text_clipboard: bool = False
    result_copied: bool = False
    mode: DictationMode = DictationMode.AI_LOOKUP

_active_ai_lookup_context: Optional[AILookupContext] = None
_ai_lookup_session_counter: int = 0
_floating_card = None
AI_LOOKUP_HOTKEY = "ctrl+alt+t"

def can_activate_mode(target_mode: DictationMode) -> bool:
    """
    Централизованный шлюз взаимного исключения режимов диктовки (D-06).
    Разрешает активацию только если система находится в состоянии IDLE
    и нет активных процессов записи или транскрипции.
    """
    global _current_mode, recording, _is_draining, _is_transcribing
    if recording or _is_draining or _is_transcribing:
        return False
    if _current_mode != DictationMode.IDLE:
        return False
    return True

def safe_clipboard_copy(text: str, retries: int = 5, initial_delay: float = 0.02) -> bool:
    """Безопасное копирование в буфер обмена с экспоненциальным backoff (D-02)."""
    delay = initial_delay
    for attempt in range(retries):
        try:
            pyperclip.copy(text)
            return True
        except Exception:
            time.sleep(delay)
            delay *= 1.5
    return False

def safe_clipboard_paste(retries: int = 5, initial_delay: float = 0.02) -> Optional[str]:
    """Безопасное чтение буфера обмена с экспоненциальным backoff (D-02)."""
    delay = initial_delay
    for attempt in range(retries):
        try:
            return pyperclip.paste()
        except Exception:
            time.sleep(delay)
            delay *= 1.5
    return None

def is_text_in_clipboard() -> bool:
    """Проверяет наличие текстового формата в системном буфере обмена Windows (D-02)."""
    if win32clipboard is None:
        return True
    try:
        win32clipboard.OpenClipboard()
        has_text = win32clipboard.IsClipboardFormatAvailable(win32clipboard.CF_UNICODETEXT)
        win32clipboard.CloseClipboard()
        return bool(has_text)
    except Exception:
        return True

class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

class RECT_W(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long)
    ]

class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_ulong),
        ("rcMonitor", RECT_W),
        ("rcWork", RECT_W),
        ("dwFlags", ctypes.c_ulong)
    ]

def get_cursor_and_work_area() -> tuple[tuple[int, int], tuple[int, int, int, int]]:
    """
    Захватывает физические экранные координаты курсора мыши и границы рабочей области
    (rcWork) текущего монитора с учетом панели задач и отрицательных координат (D-02).
    """
    pt = POINT()
    if hasattr(user32, "GetCursorPos"):
        user32.GetCursorPos(ctypes.byref(pt))
    cursor_pos = (pt.x, pt.y)

    if hasattr(user32, "MonitorFromPoint"):
        hMonitor = user32.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
        if hMonitor:
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if hasattr(user32, "GetMonitorInfoW") and user32.GetMonitorInfoW(hMonitor, ctypes.byref(mi)):
                rc = mi.rcWork
                return cursor_pos, (rc.left, rc.top, rc.right, rc.bottom)

    screen_w = user32.GetSystemMetrics(0) if hasattr(user32, "GetSystemMetrics") else 1920
    screen_h = user32.GetSystemMetrics(1) if hasattr(user32, "GetSystemMetrics") else 1080
    return cursor_pos, (0, 0, screen_w, screen_h)

def play_ai_lookup_start_sound():
    """Двухтональный восходящий перелив готовности к команде AI Lookup (700 Гц -> 1050 Гц)."""
    try:
        winsound.Beep(700, 60)
        time.sleep(0.015)
        winsound.Beep(1050, 80)
    except Exception:
        pass

def play_voice_edit_start_sound():
    """Двухтональный восходящий перелив готовности к команде Voice Edit (650 Гц -> 900 Гц)."""
    try:
        winsound.Beep(650, 60)
        time.sleep(0.015)
        winsound.Beep(920, 80)
    except Exception:
        pass


def capture_selected_text(config: Optional[dict] = None) -> Optional[VoiceEditContext]:
    """
    Выполняется СТРОГО в изолированном worker thread (D-04).
    Захватывает текущее текстовое выделение активного окна с программным снятием Alt/Ctrl.
    """
    cfg = config or {}
    ve_cfg = cfg.get("voice_edit", {})
    timeout_ms = ve_cfg.get("capture_timeout_ms", 350)
    poll_step_ms = ve_cfg.get("capture_poll_interval_ms", 20)
    max_chars = ve_cfg.get("max_selected_chars", 3500)
    low_beep_freq = ve_cfg.get("low_beep_frequency_hz", 300)
    low_beep_dur = ve_cfg.get("low_beep_duration_ms", 200)

    target_hwnd = user32.GetForegroundWindow() if hasattr(user32, "GetForegroundWindow") else None
    if win32gui is not None:
        target_hwnd = win32gui.GetForegroundWindow()
        if not target_hwnd or not win32gui.IsWindow(target_hwnd):
            append_to_history("[VOICE-EDIT-FAIL] Нет активного целевого окна")
            return None

    # Определение формата буфера перед вмешательством
    has_text = is_text_in_clipboard()
    original_clipboard = safe_clipboard_paste() if has_text else None
    is_non_text = not has_text

    # Очистка буфера для надежной детекции нового Ctrl+C
    safe_clipboard_copy("")

    # Программное снятие зажатых клавиш Alt и Ctrl (устраняет конфликт Ctrl+Alt+C)
    VK_MENU = 0x12       # Alt
    VK_CONTROL = 0x11    # Ctrl
    VK_C = 0x43          # 'C'
    KEYEVENTF_KEYUP = 0x0002

    try:
        user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
        user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)
    except Exception:
        pass

    try:
        keyboard.release('alt')
        keyboard.release('ctrl')
    except Exception:
        pass

    time.sleep(0.04)  # Краткая пауза, чтобы Windows сняла состояние клавиш

    # Посылаем чистое Ctrl+C
    try:
        user32.keybd_event(VK_CONTROL, 0, 0, 0)
        user32.keybd_event(VK_C, 0, 0, 0)
        time.sleep(0.02)
        user32.keybd_event(VK_C, 0, KEYEVENTF_KEYUP, 0)
        user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)
    except Exception:
        keyboard.send("ctrl+c")

    start_time = time.time()
    captured_text = ""
    while (time.time() - start_time) < (timeout_ms / 1000.0):
        time.sleep(poll_step_ms / 1000.0)
        val = safe_clipboard_paste(retries=1)
        if val and val.strip():
            captured_text = val
            break

    # Если ничего не скопировано: предупреждающий сигнал и откат
    if not captured_text or not captured_text.strip():
        append_to_history(f"[VOICE-EDIT-FAIL] Не удалось скопировать выделенный текст (буфер пуст после {timeout_ms}ms)")
        try:
            winsound.Beep(low_beep_freq, low_beep_dur)
        except Exception:
            pass
        if original_clipboard is not None and not is_non_text:
            safe_clipboard_copy(original_clipboard)
        return None

    # Защита VRAM: усечение при аномальном выделении (D-03)
    if len(captured_text) > max_chars:
        captured_text = captured_text[:max_chars]

    preview_clean = captured_text[:40].replace('\n', ' ')
    append_to_history(f"[VOICE-EDIT-READY] Захвачен текст ({len(captured_text)} симв.): '{preview_clean}...'")

    return VoiceEditContext(
        selected_text=captured_text,
        target_hwnd=target_hwnd,
        original_clipboard=original_clipboard,
        is_non_text_clipboard=is_non_text,
        created_at=time.time(),
        mode=DictationMode.VOICE_EDIT
    )


def _handle_paste_focus_failure(transformed_text: str, beep_freq: int, beep_dur: int):
    """Аварийное сохранение текста в буфер без отправки Ctrl+V и звуковое предупреждение (D-01)."""
    safe_clipboard_copy(transformed_text)
    try:
        winsound.Beep(beep_freq, beep_dur)
    except Exception:
        pass

def paste_transformed_text(context: VoiceEditContext, transformed_text: str, config: Optional[dict] = None) -> bool:
    """
    Вставляет трансформированный текст в целевое окно.
    Содержит строгий Focus Guard: блокирует Ctrl+V, если фокус потерян (D-01).
    """
    cfg = config or {}
    ve_cfg = cfg.get("voice_edit", {})
    restore_delay_ms = ve_cfg.get("clipboard_restore_delay_ms", 180)
    error_beep_freq = ve_cfg.get("error_beep_frequency_hz", 250)
    error_beep_dur = ve_cfg.get("error_beep_duration_ms", 300)

    try:
        # Проверка целостности целевого окна
        if win32gui is not None:
            if not context.target_hwnd or not win32gui.IsWindow(context.target_hwnd) or win32gui.IsIconic(context.target_hwnd):
                _handle_paste_focus_failure(transformed_text, error_beep_freq, error_beep_dur)
                return False

            current_hwnd = win32gui.GetForegroundWindow()
            if current_hwnd != context.target_hwnd:
                cur_tid, _ = win32process.GetWindowThreadProcessId(current_hwnd) if win32process else (0, 0)
                target_tid, _ = win32process.GetWindowThreadProcessId(context.target_hwnd) if win32process else (0, 0)
                attached = False
                if win32process and cur_tid != target_tid:
                    try:
                        win32process.AttachThreadInput(cur_tid, target_tid, True)
                        attached = True
                    except Exception:
                        pass

                try:
                    win32gui.SetForegroundWindow(context.target_hwnd)
                    time.sleep(0.025)
                except Exception:
                    pass
                finally:
                    if attached and win32process:
                        try:
                            win32process.AttachThreadInput(cur_tid, target_tid, False)
                        except Exception:
                            pass

                # Финальная верификация фокуса
                if win32gui.GetForegroundWindow() != context.target_hwnd:
                    _handle_paste_focus_failure(transformed_text, error_beep_freq, error_beep_dur)
                    return False

        # Фокус подтвержден: безопасное копирование и эмуляция вставки
        if safe_clipboard_copy(transformed_text):
            time.sleep(0.015)
            keyboard.send("ctrl+v")
            time.sleep(restore_delay_ms / 1000.0)
            return True
        else:
            return False

    finally:
        # Гарантированное восстановление пользовательского буфера
        if not context.is_non_text_clipboard and context.original_clipboard is not None:
            safe_clipboard_copy(context.original_clipboard)


def create_icon_idle():
    """Gruenes Icon = bereit."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse([8, 8, 56, 56], fill="#22c55e")
    return img


def create_icon_recording():
    """Rotes Icon = Aufnahme laeuft."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse([8, 8, 56, 56], fill="#ef4444")
    return img


def create_icon_loading():
    """Graues Icon = Modell wird geladen."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse([8, 8, 56, 56], fill="#9ca3af")
    return img


def get_today_stats():
    """Сбор статистики за сегодня: диктовки, голосовые правки и сэкономленное время."""
    try:
        from datetime import datetime
        today = datetime.now().strftime("%Y-%m-%d")
        log_path = os.path.join(os.path.dirname(__file__), "whisper-history.log")
        if not os.path.exists(log_path):
            return 0, 0, 0.0
        dict_count = 0
        edit_count = 0
        total_seconds = 0.0
        with open(log_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if not line.startswith(f"[{today}"):
                    continue
                if "[VOICE-EDIT]" in line:
                    edit_count += 1
                    total_seconds += 40.0  # Экономия ~40 секунд на каждую умную правку текста
                    continue
                if "[AI-LOOKUP]" in line:
                    edit_count += 1
                    total_seconds += 30.0  # Экономия ~30 секунд на операцию инспекции
                    continue
                m = re.match(r'\[.+?\] \((\d+\.?\d*)s\) .+', line)
                if m:
                    dict_count += 1
                    total_seconds += float(m.group(1))
        return dict_count, edit_count, total_seconds
    except Exception:
        return 0, 0, 0.0


def get_recent_logs(max_entries=20):
    """Последние записи из whisper-history.log для Dashboard-интерфейса.

    Парсит как обычные диктовки, так и правки [VOICE-EDIT].
    """
    log_path = os.path.join(os.path.dirname(__file__), "whisper-history.log")
    if not os.path.exists(log_path):
        return []
    entries = []
    try:
        with open(log_path, "r", encoding="utf-8", errors="ignore") as f:
            lines = f.readlines()
        for line in lines[-500:]:
            if any(tag in line for tag in ("[DEBUG]", "[PERF]", "[STARTUP]", "[FEHLER]", "OVERFLOW", "[POST-PROC")):
                continue

            # Парсинг Voice Edit: [2026-11-04 18:00:00] [VOICE-EDIT] 'исходный' + 'инструкция' -> 'результат'
            m_ve = re.match(r'\[(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})\].*?\[VOICE-EDIT\]\s*\'(.*?)\'\s*\+\s*\'(.*?)\'\s*->\s*\'(.*)\'', line)
            if m_ve:
                entries.append({
                    "type": "edit",
                    "date": m_ve.group(1),
                    "time": m_ve.group(2),
                    "duration": 0,
                    "prompt": m_ve.group(3).strip(),
                    "text": m_ve.group(5).strip(),
                })
                continue

            # Парсинг AI Lookup: [2026-11-04 18:00:00] [AI-LOOKUP] 'исходный' + 'инструкция' -> 'результат'
            m_ai = re.match(r'\[(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})\].*?\[AI-LOOKUP\]\s*\'(.*?)\'\s*\+\s*\'(.*?)\'\s*->\s*\'(.*)\'', line)
            if m_ai:
                entries.append({
                    "type": "lookup",
                    "date": m_ai.group(1),
                    "time": m_ai.group(2),
                    "duration": 0,
                    "prompt": m_ai.group(3).strip(),
                    "text": m_ai.group(5).strip(),
                })
                continue

            # Аудиозапись с длительностью: [2026-02-23 14:32:05] (12.3s) Text...
            m = re.match(r'\[(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})\] \((\d+\.?\d*)s\) (.+)', line)
            if m:
                entries.append({
                    "type": "dictation",
                    "date": m.group(1),
                    "time": m.group(2),
                    "duration": float(m.group(3)),
                    "text": m.group(4).strip()
                })
                continue

            # Аудиозапись без длительности
            m_old = re.match(r'\[(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})\] (.+)', line)
            if m_old:
                text = m_old.group(3).strip()
                if not text.startswith("["):
                    entries.append({
                        "type": "dictation",
                        "date": m_old.group(1),
                        "time": m_old.group(2),
                        "duration": 0,
                        "text": text
                    })
    except Exception:
        pass
    return entries[-max_entries:]


def update_tray(status_text, icon_img):
    """Tray-Icon und Tooltip aktualisieren (abgesichert gegen Windows 128-char Limit)."""
    if tray_icon:
        try:
            tray_icon.icon = icon_img
            dict_count, edit_count, total_sec = get_today_stats()
            total_actions = dict_count + edit_count
            stats = ""
            if total_actions > 0:
                minutes = total_sec / 60
                stats = f" | {total_actions}x, {minutes:.1f} мин"
            raw_title = f"WhisperType - {status_text}{stats}"
            tray_icon.title = raw_title[:120]
        except Exception:
            pass


def play_start_sound():
    """Kurzer hoher Ton = Aufnahme gestartet."""
    winsound.Beep(800, 100)


def play_stop_sound():
    """Kurzer tiefer Ton = Aufnahme gestoppt."""
    winsound.Beep(500, 100)


def play_ready_sound():
    """Sanfter Ready-Chime nach Modell-Laden (nur beim Start)."""
    try:
        sr = 44100
        # Zwei aufsteigende TГ¶ne: G5 в†’ C6 (sanftes "ding-ding")
        t1 = np.linspace(0, 0.12, int(sr * 0.12), False)
        t2 = np.linspace(0, 0.25, int(sr * 0.25), False)
        note1 = np.sin(2 * np.pi * 784 * t1) * np.exp(-t1 * 12)  # G5, kurz
        note2 = np.sin(2 * np.pi * 1047 * t2) * np.exp(-t2 * 6)  # C6, klingt nach
        gap = np.zeros(int(sr * 0.04))  # 40ms Pause
        chime = np.concatenate([note1, gap, note2]) * 0.15  # Leise
        sd.play(chime.astype(np.float32), sr)
    except Exception:
        pass  # Sound ist nice-to-have, kein Crash bei Problemen


def filter_hallucinations(segments):
    """Whisper-Halluzinationen filtern (Stille-Phantome und bekannte Phrasen)."""
    filtered = []
    debug_lines = []
    for seg in segments:
        text = seg.text.strip()
        no_speech = getattr(seg, "no_speech_prob", 0.0)
        # no_speech_prob Filterung deaktiviert: Whisper gibt bei Deutsch oft 0.97
        # fuer klar gesprochene Saetze aus. vad_filter=True macht bereits Audio-VAD.
        if NO_SPEECH_THRESHOLD is not None and no_speech > NO_SPEECH_THRESHOLD:
            if DEBUG_TRANSCRIPTION:
                debug_lines.append(f"  SKIP (no_speech={no_speech:.2f}): {text}")
            continue
        if not text:
            continue
        # Bekannte Halluzinationen pruefen
        text_lower = text.lower().rstrip(".!?,;:")
        if text_lower in HALLUCINATION_PHRASES:
            if DEBUG_TRANSCRIPTION:
                debug_lines.append(f"  SKIP (hallucination): {text}")
            continue
        if DEBUG_TRANSCRIPTION:
            debug_lines.append(f"  KEEP (no_speech={no_speech:.2f}): {text}")
        filtered.append(seg)
    # Debug-Info ins Log schreiben
    if DEBUG_TRANSCRIPTION and debug_lines:
        append_to_history("[DEBUG] Segmente:\n" + "\n".join(debug_lines))
    return filtered


def process_segments_and_punctuation(valid_segments, audio_data=None):
    """Intelligente Zusammenfuehrung von Segmenten mit Pausenerkennung, Punktsetzung und Laya-Hook."""
    if not valid_segments:
        return ""

    formatted_parts = []
    for i, seg in enumerate(valid_segments):
        seg_text = seg.text.strip()
        if not seg_text:
            continue

        # Pruefe Pause zum naechsten Segment
        is_long_pause = False
        if i < len(valid_segments) - 1:
            pause_sec = valid_segments[i + 1].start - seg.end
            if pause_sec >= PAUSE_PERIOD_THRESHOLD:
                is_long_pause = True

        # Falls Pause vorliegt oder es das letzte Segment ist: Satzzeichen ergaenzen
        is_end_of_thought = is_long_pause or (i == len(valid_segments) - 1)
        if is_end_of_thought and seg_text[-1] not in ".?!;:":
            # ========================================================
            # LAYA DECISION ENGINE HOOK (Optional: Intent / Modalitaet)
            # In Phase 2 kann hier Laya in <35ms entscheiden:
            #   is_question = laya_model.predict(seg_text, "question")
            #   seg_text += "?" if is_question else "."
            # ========================================================
            seg_text += "."

        formatted_parts.append(seg_text)

    # Zusammenfuegen
    raw_text = " ".join(formatted_parts).strip()

    # Nach . ! ? naechsten Buchstaben grossschreiben (falls Whisper klein beginnt)
    raw_text = re.sub(
        r'([.!?]\s+)([a-zР°-СЏС‘])',
        lambda m: m.group(1) + m.group(2).upper(),
        raw_text
    )

    # Erste Buchstabe des gesamten Textes immer gross
    if raw_text and raw_text[0].islower():
        raw_text = raw_text[0].upper() + raw_text[1:]

    # Gesprochene Satzzeichen, Wortkorrekturen und Trailing-Period
    text = apply_spoken_punctuation(raw_text)
    text = apply_word_corrections(text)
    text = remove_trailing_period(text)
    return text.strip()


def apply_spoken_punctuation(text):
    """Gesprochene Satzzeichen durch echte Zeichen ersetzen."""
    for pattern, replacement in SPOKEN_PUNCTUATION.items():
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    text = re.sub(r'  +', ' ', text)  # Doppelte Leerzeichen bereinigen
    return text.strip()


def apply_word_corrections(text):
    """Whisper-Fehlerkennungen durch korrekte Schreibweise ersetzen."""
    for pattern, replacement in WORD_CORRECTIONS.items():
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    return text


def remove_trailing_period(text):
    """Trailing Punkt entfernen bei kurzen Texten (1-3 Woerter)."""
    if len(text.split()) <= SHORT_TEXT_MAX_WORDS and text.endswith('.'):
        return text[:-1]
    return text


def append_to_history(text, duration=0):
    """Transkription mit Timestamp und Dauer in whisper-history.log speichern."""
    try:
        from datetime import datetime
        log_path = os.path.join(os.path.dirname(__file__), "whisper-history.log")
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        dur_str = f" ({duration:.1f}s)" if duration > 0 else ""
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"[{timestamp}]{dur_str} {text}\n")
    except Exception:
        pass


CONFIG_PATH = os.path.join(os.path.dirname(__file__), "whisper-config.json")


def load_config() -> dict:
    """Config aus whisper-config.json laden. Gibt Defaults zurueck falls nicht vorhanden (D-06: Preserve Merge)."""
    global calm_mode
    defaults = {
        "calm_mode": False,
        "asr": {
            "engine": asr_engines.DEFAULT_ENGINE_NAME,
        },
        "smart_post_processing": {
            "enabled": True,
            "model": "qwen2.5-0.5b",
            "model_path": "models/qwen2.5-0.5b-instruct-q4_k_m.gguf",
            "backend": "llama_cpp",
            "timeout_sec": 2.5,
            "temperature": 0.1,
            "n_ctx": 1024,
            "min_overlap_ratio": 0.40
        },
        "voice_edit": {
            "enabled": True,
            "hotkey": "ctrl+alt+f",
            "overlay_color": "#8b5cf6",
            "capture_timeout_ms": 120,
            "capture_poll_interval_ms": 15,
            "clipboard_restore_delay_ms": 180,
            "max_selected_chars": 3500,
            "max_tokens": 1200,
            "slm_timeout_sec": 4.5,
            "low_beep_frequency_hz": 300,
            "low_beep_duration_ms": 200,
            "error_beep_frequency_hz": 250,
            "error_beep_duration_ms": 300
        },
        "ai_lookup": {
            "enabled": True,
            "hotkey": "ctrl+alt+t",
            "overlay_color": "#00d2ff",
            "max_tokens": 1024,
            "timeout_sec": 10.0,
            "lock_timeout_sec": 5.0,
            "card_width": 500,
            "loader_height": 96,
            "card_max_height": 480,
            "auto_dismiss_sec": 0,
            "default_action": "Переведи на русский язык"
        }
    }
    if not os.path.exists(CONFIG_PATH):
        calm_mode = defaults["calm_mode"]
        return defaults
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            user_cfg = json.load(f)
        for k, v in defaults.items():
            if k not in user_cfg:
                user_cfg[k] = v
            elif isinstance(v, dict) and isinstance(user_cfg[k], dict):
                for sub_k, sub_v in v.items():
                    if sub_k not in user_cfg[k]:
                        user_cfg[k][sub_k] = sub_v
        calm_mode = user_cfg.get("calm_mode", False)
        return user_cfg
    except Exception:
        calm_mode = defaults["calm_mode"]
        return defaults

def _append_error_log(text: str) -> None:
    """Дописывает ошибку с таймстампом в whisper-error.log (режим append)."""
    try:
        log_path = os.path.join(os.path.dirname(__file__), "whisper-error.log")
        timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"\n[{timestamp}] {text}\n")
    except Exception:
        pass


def _notify_user(title: str, msg: str, sound_type: str = "asterisk") -> None:
    if tray_icon:
        try:
            tray_icon.notify(msg, title)
        except Exception:
            pass
    try:
        if sound_type == "hand":
            winsound.MessageBeep(winsound.MB_ICONHAND)
        else:
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
    except Exception:
        pass


def _engine_display_name(engine_name: Optional[str]) -> str:
    if engine_name == "tinyasr":
        return "TinyASR"
    if engine_name == "whisper":
        return "Whisper Turbo"
    return "Ошибка модели"


def _is_engine_ready_for_input() -> Tuple[bool, str]:
    """Проверяет готовность ASR-движка под leaf-локом _engine_state_lock."""
    with _engine_state_lock:
        if _is_switching_engine:
            return False, "Модель переключается, подождите секунду."
        if model is None:
            return False, "Модель недоступна. Проверьте whisper-error.log и выберите движок повторно."
        return True, ""


def _acquire_model_for_file_job(stop_event: threading.Event):
    """Ожидает окончания переключения на Condition и атомарно регистрирует файловое задание (D-02)."""
    global _active_file_jobs
    with _engine_state_cond:
        while not stop_event.is_set() and _is_switching_engine:
            _engine_state_cond.wait()
        if stop_event.is_set():
            return None
        if model is None or not getattr(model, "is_loaded", False):
            return None
        _active_file_jobs += 1
        return model


def _release_model_for_file_job() -> None:
    """Снимает учёт файлового задания и будит ожидающих при нуле (D-02)."""
    global _active_file_jobs
    with _engine_state_cond:
        _active_file_jobs = max(0, _active_file_jobs - 1)
        if _active_file_jobs == 0:
            _engine_state_cond.notify_all()


def _is_file_job_busy() -> bool:
    with _engine_state_lock:
        return _active_file_jobs > 0


def _refresh_engine_ui() -> None:
    """Обновляет меню трея и открытый Dashboard в UI-потоке."""
    update_tray_status_ready()
    if overlay and getattr(overlay, "root", None) and getattr(overlay, "_dashboard_visible", False):
        def _rebuild_dash():
            try:
                overlay._destroy_dashboard()
                overlay._create_dashboard()
            except Exception:
                pass
        try:
            overlay.root.after(0, _rebuild_dash)
        except Exception:
            pass


def _get_dashboard_engine_ui_state() -> dict:
    """Вычисляет текст/цвета статуса и кликабельного btn_asr для Dashboard."""
    with _engine_state_lock:
        is_switching_ui = _is_switching_engine
        has_model_ui = model is not None
        active_eng_ui = active_engine_name

    if recording:
        dot_color, status_text = "#ef4444", "Запись..."
    elif is_switching_ui and has_model_ui:
        dot_color, status_text = "#f59e0b", "Переключение модели..."
    elif is_switching_ui:
        dot_color, status_text = "#71717a", "Загрузка моделей..."
    elif not has_model_ui:
        dot_color, status_text = "#ef4444", "Ошибка модели"
    else:
        dot_color, status_text = "#10b981", "Готов к работе"

    if is_switching_ui:
        asr_text = "● Переключение..." if has_model_ui else "● Загрузка..."
        asr_fg, asr_bg, asr_hover = "#f59e0b", "#2b2110", "#3a2d15"
        asr_target = None
    elif not has_model_ui:
        retry_target = configured_engine_name or asr_engines.DEFAULT_ENGINE_NAME
        asr_text = f"● Ошибка (⇄ {_engine_display_name(retry_target)})"
        asr_fg, asr_bg, asr_hover = "#ef4444", "#2e1215", "#421a1e"
        asr_target = retry_target
    elif active_eng_ui == "tinyasr":
        asr_text = "● TinyASR (⇄ Whisper)"
        asr_fg, asr_bg, asr_hover = "#22c55e", "#10281b", "#183e29"
        asr_target = "whisper"
    else:
        asr_text = "● Whisper Turbo (⇄ TinyASR)"
        asr_fg, asr_bg, asr_hover = "#00d2ff", "#0a273b", "#103a57"
        asr_target = "tinyasr"

    return {
        "dot_color": dot_color,
        "status_text": status_text,
        "asr_text": asr_text,
        "asr_fg": asr_fg,
        "asr_bg": asr_bg,
        "asr_hover": asr_hover,
        "asr_target": asr_target,
    }


def save_config(updates: dict = None):
    """
    Неразрушающее сохранение настроек: объединяет обновления с текущим файлом,
    сохраняя все неизвестные и вложенные ключи (D-06).
    """
    global calm_mode
    current_calm = calm_mode
    cfg = load_config()
    if updates:
        for k, v in updates.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    else:
        calm_mode = current_calm
        cfg["calm_mode"] = current_calm
    # Всегда сохраняем выбор пользователя (configured_engine_name), а не runtime fallback (D-08)
    updates_asr_engine = (
        isinstance(updates, dict)
        and isinstance(updates.get("asr"), dict)
        and "engine" in updates["asr"]
    )
    if not updates_asr_engine:
        asr_section = cfg.get("asr")
        if not isinstance(asr_section, dict):
            asr_section = {}
            cfg["asr"] = asr_section
        asr_section["engine"] = configured_engine_name
    # Удаляем ключ engine, если он остался от старых версий (D-05)
    cfg.pop("engine", None)
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def update_tray_status_ready():
    """Tray-Status auf 'Bereit' aktualisieren."""
    if tray_icon:
        try:
            tray_icon.menu = build_tray_menu()
            if hasattr(tray_icon, "update_menu"):
                tray_icon.update_menu()
        except Exception:
            pass
    with _engine_state_lock:
        switching = _is_switching_engine
        has_model = model is not None
        active = active_engine_name
    if switching:
        update_tray("Переключение модели...", create_icon_loading())
    elif not has_model:
        update_tray("Ошибка модели - siehe whisper-error.log", create_icon_loading())
    else:
        eng_lbl = _engine_display_name(active)
        update_tray(f"Bereit [{eng_lbl}] (D: Ctrl+Alt+D / F: Ctrl+Alt+F)", create_icon_idle())


def _on_select_engine(target_engine: str):
    def _handler(icon, item):
        switch_engine(target_engine)
    return _handler


def _is_engine_active(target_engine: str) -> bool:
    with _engine_state_lock:
        return active_engine_name == target_engine and model is not None


def _is_engine_switch_allowed() -> bool:
    with _engine_state_lock:
        return not _is_switching_engine


def build_tray_menu():
    """Kontextmenue fuer das System-Tray-Icon."""
    with _engine_state_lock:
        switching = _is_switching_engine
        active = active_engine_name
        has_model = model is not None
    if switching:
        stt_label = "STT: Переключение..."
    elif not has_model:
        stt_label = "STT: Ошибка модели"
    elif active == "tinyasr":
        stt_label = "STT: TinyASR (en-ru-uk)"
    else:
        stt_label = "STT: Whisper large-v3-turbo"

    return pystray.Menu(
        pystray.MenuItem("Панель управления (Dashboard)", on_activate, default=True),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Диктовка: Ctrl+Alt+D (Зеленый)", lambda icon, item: None, enabled=False),
        pystray.MenuItem("Voice Edit: Ctrl+Alt+F (Фиолетовый)", lambda icon, item: None, enabled=False),
        pystray.MenuItem("AI Lookup: Ctrl+Alt+T (Циан)", lambda icon, item: None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(stt_label, lambda icon, item: None, enabled=False),
        pystray.MenuItem(
            "Движок: TinyASR (быстрый)",
            _on_select_engine("tinyasr"),
            checked=lambda item: _is_engine_active("tinyasr"),
            radio=True,
            enabled=lambda item: _is_engine_switch_allowed(),
        ),
        pystray.MenuItem(
            "Движок: Whisper Turbo",
            _on_select_engine("whisper"),
            checked=lambda item: _is_engine_active("whisper"),
            radio=True,
            enabled=lambda item: _is_engine_switch_allowed(),
        ),
        pystray.MenuItem("SLM: Qwen 2.5 (Voice Edit)", lambda icon, item: None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Спокойный режим (Calm Mode)", on_toggle_calm, checked=lambda item: calm_mode),
        pystray.MenuItem("Перезапустить", on_restart),
        pystray.MenuItem("Выход", on_quit),
    )


def switch_engine(target: str, async_mode: bool = True) -> bool:
    """
    Переключает активный ASR-движок на лету без перезапуска.
    Соблюдает ациклический DAG: _recording_lock -> _engine_state_lock,
    далее вне _recording_lock работает под _model_lock -> _engine_state_lock.
    """
    global model, active_engine_name, configured_engine_name, _is_switching_engine, _engine_error_message
    target = str(target).strip().lower()
    if target not in asr_engines.SUPPORTED_ENGINES:
        return False

    with _recording_lock:
        with _engine_state_cond:
            if recording or _is_draining or _is_transcribing:
                busy = True
                busy_msg = "Дождитесь окончания диктовки перед сменой модели."
            elif _active_file_jobs > 0:
                busy = True
                busy_msg = "Дождитесь окончания расшифровки файла перед сменой модели."
            elif _is_switching_engine:
                busy = True
                busy_msg = "Модель уже переключается, подождите."
            else:
                busy = False
                busy_msg = ""

            if not busy:
                if target == active_engine_name and model is not None:
                    if configured_engine_name != target:
                        configured_engine_name = target
                        pin_choice = True
                    else:
                        return True
                else:
                    pin_choice = False
                    old_engine = model
                    prev_engine_name = active_engine_name
                    _is_switching_engine = True
                    _engine_error_message = None

    if busy:
        _notify_user("Whisper-Type", busy_msg, "asterisk")
        return False

    if pin_choice:
        save_config()
        _refresh_engine_ui()
        _notify_user(
            "Whisper-Type",
            f"Выбор модели сохранён: {_engine_display_name(target)}",
            "asterisk",
        )
        return True

    def _perform_switch() -> bool:
        import traceback
        global model, active_engine_name, configured_engine_name, _is_switching_engine, _engine_error_message
        cfg = load_config()
        asr_cfg = asr_engines.resolve_asr_config(cfg)
        switched_ok = False

        try:
            # Pre-flight проверка файлов TinyASR ДО выгрузки рабочей модели Whisper
            if target == "tinyasr":
                try:
                    asr_engines.TinyAsrEngine.validate_artifacts(asr_cfg["tinyasr_dir"])
                except Exception as pre_err:
                    _append_error_log(f"[SWITCH-PREFLIGHT-ERROR] TinyASR недоступен: {pre_err}")
                    _notify_user(
                        "Whisper-Type",
                        f"Не удалось переключиться на TinyASR: {pre_err}",
                        "hand",
                    )
                    return False

            # Выгрузка и загрузка строго под _model_lock (вне _recording_lock)
            with _model_lock:
                with _engine_state_cond:
                    model = None
                    active_engine_name = None

                if old_engine is not None:
                    try:
                        old_engine.unload()
                    except Exception as unl_err:
                        _append_error_log(f"[SWITCH-UNLOAD-WARN] Ошибка выгрузки {prev_engine_name}: {unl_err}")

                new_engine = asr_engines.create_engine(
                    config=cfg,
                    engine_name=target,
                    model_size=MODEL_SIZE,
                    device="cuda",
                    compute_type="int8_float16",
                )
                try:
                    new_engine.load()
                    with _engine_state_cond:
                        model = new_engine
                        active_engine_name = target
                        configured_engine_name = target
                        _engine_error_message = None
                    append_to_history(f"[SWITCH] Активный движок изменён на {target.upper()}")
                    switched_ok = True
                except Exception as load_err:
                    try:
                        new_engine.unload()
                    except Exception:
                        pass
                    _append_error_log(
                        f"[SWITCH-ERROR] Сбой загрузки движка '{target}': {load_err}\n{traceback.format_exc()}"
                    )
                    # configured_engine_name НЕ перезаписываем сломанным target (D-08)
                    if prev_engine_name is not None:
                        rollback_engine = asr_engines.create_engine(
                            config=cfg,
                            engine_name=prev_engine_name,
                            model_size=MODEL_SIZE,
                            device="cuda",
                            compute_type="int8_float16",
                        )
                        try:
                            rollback_engine.load()
                            with _engine_state_cond:
                                model = rollback_engine
                                active_engine_name = prev_engine_name
                                _engine_error_message = None
                            _notify_user(
                                "Whisper-Type",
                                f"Не удалось загрузить {_engine_display_name(target)}. Возврат на {_engine_display_name(prev_engine_name)}.",
                                "hand",
                            )
                        except Exception as rb_err:
                            try:
                                rollback_engine.unload()
                            except Exception:
                                pass
                            # Двойной сбой отката (D-06): честный статус ошибки, модель = None
                            with _engine_state_cond:
                                model = None
                                active_engine_name = None
                                _engine_error_message = f"Двойной сбой: {load_err}; откат: {rb_err}"
                            _append_error_log(
                                f"[SWITCH-DOUBLE-FAULT] Не удалось откатиться на '{prev_engine_name}': {rb_err}\n{traceback.format_exc()}"
                            )
                            _notify_user(
                                "Whisper-Type Ошибка",
                                "Критическая ошибка: не удалось загрузить ни выбранную, ни предыдущую модель. Проверьте whisper-error.log.",
                                "hand",
                            )
                    else:
                        with _engine_state_cond:
                            model = None
                            active_engine_name = None
                            _engine_error_message = str(load_err)
                        _notify_user(
                            "Whisper-Type Ошибка",
                            f"Не удалось загрузить {_engine_display_name(target)}: {load_err}",
                            "hand",
                        )

            # Сохраняем конфиг строго вне всех локов и только после успеха
            if switched_ok:
                save_config()
                _notify_user(
                    "Whisper-Type",
                    f"Активная модель: {_engine_display_name(target)}",
                    "asterisk",
                )
            return switched_ok
        finally:
            with _engine_state_cond:
                _is_switching_engine = False
                _engine_state_cond.notify_all()
            _refresh_engine_ui()

    _refresh_engine_ui()
    if async_mode:
        threading.Thread(target=_perform_switch, daemon=True).start()
        return True
    return _perform_switch()

def ensure_autostart():
    """Registry Run-Key erstellen/aktualisieren + alte .lnk aufraeumen."""
    import winreg
    try:
        # Pfade dynamisch ermitteln
        pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        script = os.path.abspath(__file__)
        expected_value = f'"{pythonw}" "{script}"'

        # Registry Run-Key pruefen und ggf. setzen
        reg_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
        reg_name = "WhisperDiktiertool"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_key, 0,
                            winreg.KEY_READ | winreg.KEY_WRITE) as key:
            try:
                current_value, _ = winreg.QueryValueEx(key, reg_name)
                if current_value == expected_value:
                    # Bereits korrekt, nur Cleanup pruefen
                    _cleanup_old_autostart()
                    return
            except FileNotFoundError:
                pass  # Eintrag existiert noch nicht
            winreg.SetValueEx(key, reg_name, 0, winreg.REG_SZ, expected_value)

        # Alte .lnk und StartupApproved aufraeumen
        _cleanup_old_autostart()
    except Exception:
        pass


def _cleanup_old_autostart():
    """Alte Startup-Verknuepfung und StartupApproved-Geistereintrag entfernen."""
    import winreg
    # Alte .lnk loeschen
    try:
        startup_dir = os.path.join(os.environ["APPDATA"],
                                   "Microsoft", "Windows", "Start Menu", "Programs", "Startup")
        lnk_path = os.path.join(startup_dir, "Whisper Diktiertool.lnk")
        if os.path.exists(lnk_path):
            os.remove(lnk_path)
    except Exception:
        pass
    # StartupApproved-Geistereintrag entfernen (verhindert toten Eintrag im Task Manager)
    try:
        approved_key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, approved_key, 0,
                            winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, "Whisper Diktiertool.lnk")
    except Exception:
        pass


def get_monitors():
    """Alle angeschlossenen Monitore ermitteln (Position und Groesse)."""
    monitors = []

    MonitorEnumProc = ctypes.WINFUNCTYPE(
        ctypes.c_bool,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.POINTER(wintypes.RECT),
        ctypes.c_ulong,
    )

    def callback(hMonitor, hdcMonitor, lprcMonitor, dwData):
        rect = lprcMonitor.contents
        monitors.append((rect.left, rect.top, rect.right, rect.bottom))
        return True

    user32.EnumDisplayMonitors(None, None, MonitorEnumProc(callback), 0)
    return monitors


class RecordingOverlay:
    """РџРѕР»СѓРїСЂРѕР·СЂР°С‡РЅР°СЏ С‡РµСЂРЅР°СЏ РєР°РїСЃСѓР»Р° РІРЅРёР·Сѓ СЌРєСЂР°РЅР° СЃ Р·РµР»РµРЅС‹Рј СЌРєРІР°Р»Р°Р№Р·РµСЂРѕРј."""

    CAPSULE_WIDTH = 220
    CAPSULE_HEIGHT = 48
    TRANS_COLOR = (1, 1, 1)  # RGB РґР»СЏ РїСЂРѕР·СЂР°С‡РЅРѕСЃС‚Рё (Р±СѓРґРµС‚ #010101)

    def __init__(self):
        self.root = None
        self._windows = []  # РЎРѕС…СЂР°РЅСЏРµРј РїСѓСЃС‚С‹Рј РґР»СЏ СЃРѕРІРјРµСЃС‚РёРјРѕСЃС‚Рё
        self._orb_win = None
        self.canvas = None
        self.bars = []
        self._visible = False
        self._dashboard_win = None
        self._dashboard_visible = False

    def start(self):
        """Р—Р°РїСѓСЃРє РѕРІРµСЂР»РµСЏ РІ РѕС‚РґРµР»СЊРЅРѕРј РїРѕС‚РѕРєРµ."""
        thread = threading.Thread(target=self._run, daemon=True)
        thread.start()


    def set_theme_color(self, color_hex: str):
        """Динамическое переключение акцентного цвета эквалайзера (#00ff66 / #8b5cf6)."""
        self._theme_color = color_hex
        if hasattr(self, "root") and self.root and self.canvas and self.bars:
            def _apply():
                for line_id, _, _ in self.bars:
                    try:
                        self.canvas.itemconfig(line_id, fill=color_hex)
                    except Exception:
                        pass
            try:
                self.root.after(0, _apply)
            except Exception:
                pass


    def _run(self):
        import tkinter as tk

        self.root = tk.Tk()
        self.root.withdraw()

        monitors = get_monitors()
        primary = monitors[0] if monitors else (0, 0, 1920, 1080)
        
        # РЎРѕР·РґР°РµРј РѕРєРЅРѕ РєР°РїСЃСѓР»С‹
        orb_win = tk.Toplevel(self.root)
        orb_title = "WhisperORB"
        orb_win.title(orb_title)
        orb_win.overrideredirect(True)
        orb_win.attributes("-topmost", True)
        
        # РџСЂРѕР·СЂР°С‡РЅС‹Р№ С„РѕРЅ РґР»СЏ РєР»РёРєР°Р±РµР»СЊРЅРѕСЃС‚Рё Рё РѕРєСЂСѓРіР»РѕСЃС‚Рё
        trans = "#{:02x}{:02x}{:02x}".format(*self.TRANS_COLOR)
        orb_win.configure(bg=trans)
        orb_win.attributes("-transparentcolor", trans)
        # РЈСЂРѕРІРµРЅСЊ РЅРµРїСЂРѕР·СЂР°С‡РЅРѕСЃС‚Рё СЃР°РјРѕР№ РєР°РїСЃСѓР»С‹
        orb_win.attributes("-alpha", 0.85)

        # Р’С‹С‡РёСЃР»СЏРµРј РїРѕР·РёС†РёСЋ: РІРЅРёР·Сѓ РїРѕ С†РµРЅС‚СЂСѓ РѕСЃРЅРѕРІРЅРѕРіРѕ СЌРєСЂР°РЅР°
        primary_width = primary[2] - primary[0]
        primary_height = primary[3] - primary[1]
        
        x = primary[0] + (primary_width - self.CAPSULE_WIDTH) // 2
        # 80px РѕС‚СЃС‚СѓРї СЃРЅРёР·Сѓ (С‡СѓС‚СЊ РІС‹С€Рµ СЃС‚Р°РЅРґР°СЂС‚РЅРѕР№ РїР°РЅРµР»Рё Р·Р°РґР°С‡ Windows)
        y = primary[1] + primary_height - self.CAPSULE_HEIGHT - 80
        
        orb_win.geometry(f"{self.CAPSULE_WIDTH}x{self.CAPSULE_HEIGHT}+{x}+{y}")

        # РЎРѕР·РґР°РµРј Canvas РґР»СЏ СЂРёСЃРѕРІР°РЅРёСЏ РєР°РїСЃСѓР»С‹ Рё СЌРєРІР°Р»Р°Р№Р·РµСЂР°
        self.canvas = tk.Canvas(
            orb_win,
            width=self.CAPSULE_WIDTH,
            height=self.CAPSULE_HEIGHT,
            bg=trans,
            highlightthickness=0
        )
        self.canvas.pack()

        # Р РёСЃСѓРµРј Р°РєРєСѓСЂР°С‚РЅСѓСЋ РєР°РїСЃСѓР»Сѓ СЃ РїРѕРјРѕС‰СЊСЋ С‚РѕР»СЃС‚РѕР№ СЃРєСЂСѓРіР»РµРЅРЅРѕР№ Р»РёРЅРёРё
        # Р’РЅРµС€РЅСЏСЏ РіСЂР°РЅРёС†Р° (border)
        self.canvas.create_line(
            24, 24, self.CAPSULE_WIDTH - 24, 24,
            width=50, capstyle="round", fill="#202020"
        )
        # Р’РЅСѓС‚СЂРµРЅРЅСЏСЏ РѕР±Р»Р°СЃС‚СЊ РєР°РїСЃСѓР»С‹ (РїРѕР»СѓРїСЂРѕР·СЂР°С‡РЅС‹Р№ С‡РµСЂРЅС‹Р№/РѕС‡РµРЅСЊ С‚РµРјРЅС‹Р№ С†РІРµС‚)
        self.canvas.create_line(
            24, 24, self.CAPSULE_WIDTH - 24, 24,
            width=48, capstyle="round", fill="#0b0b0b"
        )

        # РЎРѕР·РґР°РµРј РїРѕР»РѕСЃС‹ СЌРєРІР°Р»Р°Р№Р·РµСЂР° (11 С€С‚СѓРє)
        factors = [0.2, 0.4, 0.6, 0.8, 1.0, 1.1, 1.0, 0.8, 0.6, 0.4, 0.2]
        spacing = 10
        start_x = (self.CAPSULE_WIDTH // 2) - ((len(factors) - 1) * spacing) // 2
        
        self.bars = []
        for i, factor in enumerate(factors):
            bx = start_x + i * spacing
            # РќР°С‡Р°Р»СЊРЅС‹Рµ Р»РёРЅРёРё РјРёРЅРёРјР°Р»СЊРЅРѕР№ РІС‹СЃРѕС‚С‹
            line_id = self.canvas.create_line(
                bx, 24 - 3, bx, 24 + 3,
                width=4, capstyle="round", fill=getattr(self, "_theme_color", "#00ff66")
            )
            self.bars.append((line_id, bx, factor))

        # РќР°СЃС‚СЂРѕР№РєР° Win32 layered window РґР»СЏ click-through
        orb_win.update_idletasks()
        hwnd_orb = user32.FindWindowW(None, orb_title)
        if hwnd_orb:
            GWL_EXSTYLE = -20
            WS_EX_TRANSPARENT = 0x20
            WS_EX_LAYERED = 0x80000
            ex_style = user32.GetWindowLongW(hwnd_orb, GWL_EXSTYLE)
            user32.SetWindowLongW(
                hwnd_orb,
                GWL_EXSTYLE,
                ex_style | WS_EX_TRANSPARENT | WS_EX_LAYERED
            )

        orb_win.withdraw()
        self._orb_win = orb_win

        self._poll()
        self.root.mainloop()

    def _poll(self):
        """РџСЂРѕРІРµСЂРєР° СЃС‚Р°С‚СѓСЃР° Р·Р°РїРёСЃРё Рё СѓРїСЂР°РІР»РµРЅРёРµ РѕС‚РѕР±СЂР°Р¶РµРЅРёРµРј РѕРєРЅР°."""
        if recording and not self._visible:
            if self._orb_win:
                self._orb_win.deiconify()
            self._visible = True
            self._animate()
        elif not recording and self._visible:
            if self._orb_win:
                self._orb_win.withdraw()
            self._visible = False

        if _dashboard_toggle.is_set():
            _dashboard_toggle.clear()
            self._toggle_dashboard()

        if recording and self._dashboard_visible:
            self._destroy_dashboard()

        self.root.after(100, self._poll)

    def _animate(self):
        """РђРЅРёРјР°С†РёСЏ СЌРєРІР°Р»Р°Р№Р·РµСЂР° СЃ С‡Р°СЃС‚РѕС‚РѕР№ ~40 РєР°РґСЂРѕРІ РІ СЃРµРєСѓРЅРґСѓ."""
        if not self._visible:
            return

        t = time.time()
        for line_id, x, factor in self.bars:
            if calm_mode:
                # Р’ СЃРїРѕРєРѕР№РЅРѕРј СЂРµР¶РёРјРµ РјРµРґР»РµРЅРЅР°СЏ РїР»Р°РІРЅР°СЏ РїСѓР»СЊСЃР°С†РёСЏ
                variation = 0.1 * math.sin(t * 3.0 + x * 0.05)
                level = audio_level * 0.5
            else:
                # Р’ Р°РєС‚РёРІРЅРѕРј СЂРµР¶РёРјРµ РґРёРЅР°РјРёС‡РЅС‹Рµ РєРѕР»РµР±Р°РЅРёСЏ
                variation = 0.25 * math.sin(t * 8.0 + x * 0.1) + 0.08 * math.sin(t * 17.0 - x * 0.2)
                level = audio_level

            # Р’С‹С‡РёСЃР»СЏРµРј С„РёРЅР°Р»СЊРЅСѓСЋ РІС‹СЃРѕС‚Сѓ
            val = level * factor * (0.8 + variation)
            
            # РњРёРєСЂРѕ-РґС‹С…Р°РЅРёРµ РІРѕ РІСЂРµРјСЏ С‚РёС€РёРЅС‹, С‡С‚РѕР±С‹ СЌРєРІР°Р»Р°Р№Р·РµСЂ РєР°Р·Р°Р»СЃСЏ "Р¶РёРІС‹Рј"
            if level < 0.02:
                val = 0.03 + 0.03 * math.sin(t * 4.0 + x * 0.2)

            val = max(0.0, min(1.0, val))
            # РњР°РєСЃРёРјР°Р»СЊРЅР°СЏ РІС‹СЃРѕС‚Р° 28px (СЃ СѓС‡РµС‚РѕРј РѕС‚СЃС‚СѓРїРѕРІ СЃРІРµСЂС…Сѓ/СЃРЅРёР·Сѓ)
            h = 4 + val * 24

            # РћР±РЅРѕРІР»СЏРµРј РєРѕРѕСЂРґРёРЅР°С‚С‹ Р»РёРЅРёРё РѕС‚РЅРѕСЃРёС‚РµР»СЊРЅРѕ С†РµРЅС‚СЂР° (y=24)
            self.canvas.coords(line_id, x, 24 - h / 2, x, 24 + h / 2)
        self.root.after(25, self._animate)

    # ================================================================
    # Dashboard Popup
    # ================================================================

    def _toggle_dashboard(self):
        """Dashboard ein-/ausblenden."""
        if self._dashboard_visible:
            self._destroy_dashboard()
        else:
            self._create_dashboard()

    def _destroy_dashboard(self):
        """Dashboard schliessen und aufraeumen."""
        if self._dashboard_win:
            try:
                self._dashboard_win.destroy()
            except Exception:
                pass
            self._dashboard_win = None
        self._dashboard_visible = False

    def _create_dashboard(self):
        """Премиальный Dashboard Dicto AI в стиле Liquid Glass с хоткеями, историей и свитчером моделей."""
        import tkinter as tk
        try:
            from floating_card import apply_liquid_glass_style
        except Exception:
            apply_liquid_glass_style = None

        if self._dashboard_win:
            self._destroy_dashboard()
            return

        # -- Design Tokens --
        BG = "#0b0c16"
        CARD = "#121424"
        CARD_BORDER = "#1f2238"
        BORDER = "#252846"
        ACCENT = "#00d2ff"      # Неоновый циан Dicto
        GREEN = "#10b981"       # Зеленый диктовки
        AMBER = "#f59e0b"       # Оранжевый времени
        PURPLE = "#a855f7"      # Фиолетовый Voice Edit
        PURPLE_BG = "#261b40"
        CYAN_BG = "#0a273b"
        GREEN_BG = "#10281b"
        TEXT = "#f8fafc"
        TEXT2 = "#94a3b8"
        TEXT3 = "#64748b"
        DIVIDER = "#181a2e"
        BTN = "#15172b"
        BTN_HOVER = "#242746"
        CALM_ON_BG = "#10281b"
        CALM_ON_HOVER = "#183e29"
        LOG_ROW_HOVER = "#13152c"
        COPIED_BG = "#133824"
        WIDTH = 410

        win = tk.Toplevel(self.root)
        win.title("Dicto AI Dashboard")
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.attributes("-alpha", 0.95)
        win.configure(bg=BORDER)

        if apply_liquid_glass_style:
            apply_liquid_glass_style(win)

        # Drag & Drop окна за шапку
        drag_state = {"x": 0, "y": 0}

        def on_dash_drag_start(event):
            drag_state["x"] = event.x_root - win.winfo_x()
            drag_state["y"] = event.y_root - win.winfo_y()

        def on_dash_drag_motion(event):
            nx = event.x_root - drag_state["x"]
            ny = event.y_root - drag_state["y"]
            win.geometry(f"+{nx}+{ny}")

        # Внешний контейнер (1px Border)
        inner = tk.Frame(win, bg=BG)
        inner.pack(fill="both", expand=True, padx=1, pady=1)

        # Верхняя акцентная полоска в стиле Dicto
        accent_stripe = tk.Frame(inner, bg=ACCENT, height=2, cursor="fleur")
        accent_stripe.pack(fill="x")
        accent_stripe.bind("<Button-1>", on_dash_drag_start)
        accent_stripe.bind("<B1-Motion>", on_dash_drag_motion)

        # Главная область
        main = tk.Frame(inner, bg=BG)
        main.pack(fill="both", expand=True, padx=18, pady=(14, 16))

        # Минимальная ширина
        spacer = tk.Frame(main, bg=BG, height=0, width=WIDTH - 36)
        spacer.pack(fill="x")
        spacer.pack_propagate(False)

        # -- Header с брендом Dicto --
        hdr = tk.Frame(main, bg=BG, cursor="fleur")
        hdr.pack(fill="x", pady=(0, 4))
        hdr.bind("<Button-1>", on_dash_drag_start)
        hdr.bind("<B1-Motion>", on_dash_drag_motion)

        title_box = tk.Frame(hdr, bg=BG, cursor="fleur")
        title_box.pack(side="left")
        title_box.bind("<Button-1>", on_dash_drag_start)
        title_box.bind("<B1-Motion>", on_dash_drag_motion)

        lbl_title = tk.Label(title_box, text="Dicto",
                             font=("Segoe UI", 14, "bold"), fg=TEXT, bg=BG, cursor="fleur")
        lbl_title.pack(side="left")
        lbl_title.bind("<Button-1>", on_dash_drag_start)
        lbl_title.bind("<B1-Motion>", on_dash_drag_motion)

        badge_ai = tk.Label(title_box, text="✦ AI v2.0", font=("Segoe UI", 8, "bold"),
                            fg=ACCENT, bg=CYAN_BG, padx=6, pady=1)
        badge_ai.pack(side="left", padx=(8, 0))

        close_btn = tk.Label(hdr, text="\u2715", font=("Segoe UI", 11),
                             fg=TEXT3, bg=BG, cursor="hand2", padx=6, pady=2)
        close_btn.pack(side="right")
        close_btn.bind("<Button-1>", lambda e: self._destroy_dashboard())
        close_btn.bind("<Enter>", lambda e: close_btn.configure(fg=ACCENT))
        close_btn.bind("<Leave>", lambda e: close_btn.configure(fg=TEXT3))

        # -- Status Row --
        status_f = tk.Frame(main, bg=BG)
        status_f.pack(fill="x", pady=(2, 8))

        dot_cv = tk.Canvas(status_f, width=10, height=10, bg=BG, highlightthickness=0)
        dot_cv.pack(side="left", padx=(0, 7), pady=3)

        eng_ui = _get_dashboard_engine_ui_state()
        dot_color, status_text = eng_ui["dot_color"], eng_ui["status_text"]

        dot_cv.create_oval(1, 1, 9, 9, fill=dot_color, outline=dot_color)

        tk.Label(status_f, text=status_text, font=("Segoe UI", 9, "bold"),
                 fg=TEXT2, bg=BG).pack(side="left")

        # -- Блок РЕЖИМЫ И ХОТКЕИ (соответствие цветам эквалайзера) --
        modes_box = tk.Frame(main, bg=CARD, padx=10, pady=8)
        modes_box.pack(fill="x", pady=(4, 10))

        def make_mode_row(parent, key_txt, name_txt, desc_txt, fg_chip, bg_chip):
            r = tk.Frame(parent, bg=CARD)
            r.pack(fill="x", pady=2)

            k_lbl = tk.Label(r, text=key_txt, font=("Consolas", 8, "bold"),
                             fg=fg_chip, bg=bg_chip, padx=6, pady=1, width=11, anchor="center")
            k_lbl.pack(side="left")

            title_lbl = tk.Label(r, text=name_txt, font=("Segoe UI", 8, "bold"),
                                 fg=TEXT, bg=CARD)
            title_lbl.pack(side="left", padx=(8, 4))

            desc_lbl = tk.Label(r, text=f"• {desc_txt}", font=("Segoe UI", 8),
                                fg=TEXT3, bg=CARD)
            desc_lbl.pack(side="left")

        make_mode_row(modes_box, "Ctrl+Alt+D", "Диктовка", "вставка речи на месте", GREEN, GREEN_BG)
        make_mode_row(modes_box, "Ctrl+Alt+F", "Voice Edit", "исправление текста", PURPLE, PURPLE_BG)
        make_mode_row(modes_box, "Ctrl+Alt+T", "AI Lookup", "перевод у курсора", ACCENT, CYAN_BG)

        # -- Компактная полоска СЕГОДНЯ (TODAY) --
        dict_count, edit_count, total_sec = get_today_stats()
        minutes = total_sec / 60

        stats_strip = tk.Frame(main, bg=BG)
        stats_strip.pack(fill="x", pady=(0, 10))

        tk.Label(stats_strip, text="СЕГОДНЯ:", font=("Segoe UI", 7, "bold"),
                 fg=TEXT3, bg=BG).pack(side="left", padx=(0, 6))

        tk.Label(stats_strip, text=f"● {dict_count}", font=("Segoe UI", 8, "bold"),
                 fg=GREEN, bg=BG).pack(side="left")
        tk.Label(stats_strip, text="диктов.", font=("Segoe UI", 7),
                 fg=TEXT2, bg=BG).pack(side="left", padx=(2, 8))

        tk.Label(stats_strip, text=f"● {edit_count}", font=("Segoe UI", 8, "bold"),
                 fg=PURPLE, bg=BG).pack(side="left")
        tk.Label(stats_strip, text="AI действий", font=("Segoe UI", 7),
                 fg=TEXT2, bg=BG).pack(side="left", padx=(2, 8))

        tk.Label(stats_strip, text=f"● {minutes:.1f} мин", font=("Segoe UI", 8, "bold"),
                 fg=AMBER, bg=BG).pack(side="left")
        tk.Label(stats_strip, text="сэкономлено", font=("Segoe UI", 7),
                 fg=TEXT2, bg=BG).pack(side="left", padx=(2, 0))

        # -- Разделитель --
        tk.Frame(main, bg=DIVIDER, height=1).pack(fill="x", pady=(0, 8))

        # -- История ИСТОРИЯ (увеличенная, 12 записей) --
        logs = get_recent_logs(12)

        history_hdr = tk.Frame(main, bg=BG)
        history_hdr.pack(fill="x", pady=(0, 6))

        tk.Label(history_hdr, text="ИСТОРИЯ", font=("Segoe UI", 8, "bold"),
                 fg=TEXT3, bg=BG).pack(side="left")

        tk.Label(history_hdr, text="кликните для копирования", font=("Segoe UI", 7),
                 fg=TEXT3, bg=BG).pack(side="right")

        if logs:
            from datetime import datetime
            today_str = datetime.now().strftime("%Y-%m-%d")

            for entry in reversed(logs):
                row = tk.Frame(main, bg=BG, cursor="hand2")
                row.pack(fill="x", pady=1)

                is_today = entry.get("date") == today_str
                time_display = entry["time"][:5] if is_today else entry.get("date", "")[5:] + " " + entry["time"][:5]
                time_width = 5 if is_today else 10

                tk.Label(row, text=time_display, font=("Consolas", 8),
                         fg=TEXT3, bg=BG, width=time_width, anchor="w").pack(side="left")

                entry_type = entry.get("type")
                if entry_type == "lookup":
                    tk.Label(row, text="✦ Lookup", font=("Segoe UI", 7, "bold"),
                             fg=ACCENT, bg=CYAN_BG, padx=4, pady=0).pack(side="left", padx=(4, 6))
                    prompt_txt = entry.get("prompt", "")
                    res_txt = entry.get("text", "")
                    preview = f"{prompt_txt} \u2192 {res_txt}" if prompt_txt else res_txt
                elif entry_type == "edit":
                    tk.Label(row, text="✦ Edit", font=("Segoe UI", 7, "bold"),
                             fg=PURPLE, bg=PURPLE_BG, padx=4, pady=0).pack(side="left", padx=(4, 6))
                    prompt_txt = entry.get("prompt", "")
                    res_txt = entry.get("text", "")
                    preview = f"\u00ab{prompt_txt}\u00bb \u2192 {res_txt}"
                else:
                    dur = f"{entry.get('duration', 0):.0f}s" if entry.get("duration", 0) > 0 else ""
                    if dur:
                        tk.Label(row, text=dur, font=("Consolas", 8),
                                 fg="#f97316", bg=BG, width=3, anchor="e").pack(side="left", padx=(3, 6))
                    else:
                        tk.Frame(row, bg=BG, width=28).pack(side="left")
                    preview = entry.get("text", "")

                max_chars = 38 if is_today else 32
                if len(preview) > max_chars:
                    preview = preview[:max_chars] + "\u2026"

                tk.Label(row, text=preview, font=("Segoe UI", 8),
                         fg=TEXT2, bg=BG, anchor="w").pack(side="left", fill="x")

                full_text = entry.get("text", "")
                all_widgets = [row] + list(row.winfo_children())

                def copy_text(e, txt=full_text, ws=all_widgets):
                    pyperclip.copy(txt)
                    for w in ws:
                        w.configure(bg=COPIED_BG)
                    row_ref = ws[0]
                    row_ref.after(350, lambda: [
                        w.configure(bg=BG) for w in ws if w.winfo_exists()])

                for w in all_widgets:
                    w.bind("<Button-1>", copy_text)
                    w.bind("<Enter>", lambda e, ws=all_widgets: [
                        x.configure(bg=LOG_ROW_HOVER) for x in ws])
                    w.bind("<Leave>", lambda e, ws=all_widgets: [
                        x.configure(bg=BG) for x in ws])
        else:
            tk.Label(main, text="Записей пока нет",
                     font=("Segoe UI", 8), fg=TEXT3, bg=BG).pack(anchor="w", pady=(0, 4))

        # -- Разделитель --
        tk.Frame(main, bg=DIVIDER, height=1).pack(fill="x", pady=(10, 8))

        # -- Блок ДВИЖКИ (с переключателем моделей Qwen 1.5B ⇄ 0.5B) --
        eng_header = tk.Frame(main, bg=BG)
        eng_header.pack(fill="x", pady=(0, 4))

        tk.Label(eng_header, text="ДВИЖКИ (STT & SLM)", font=("Segoe UI", 8, "bold"),
                 fg=TEXT3, bg=BG).pack(side="left")

        eng_btns = tk.Frame(main, bg=BG)
        eng_btns.pack(fill="x", pady=(0, 10))

        btn_asr = tk.Label(
            eng_btns,
            text=eng_ui["asr_text"],
            font=("Segoe UI", 8, "bold"),
            fg=eng_ui["asr_fg"],
            bg=eng_ui["asr_bg"],
            padx=6,
            pady=5,
            cursor="hand2" if eng_ui["asr_target"] else "arrow",
        )
        btn_asr.pack(side="left", expand=True, fill="x", padx=(0, 3))
        if eng_ui["asr_target"]:
            btn_asr.bind("<Button-1>", lambda e, tgt=eng_ui["asr_target"]: switch_engine(tgt))
            btn_asr.bind("<Enter>", lambda e, b=btn_asr, h=eng_ui["asr_hover"]: b.configure(bg=h))
            btn_asr.bind("<Leave>", lambda e, b=btn_asr, c=eng_ui["asr_bg"]: b.configure(bg=c))

        curr_cfg = load_config()
        curr_model = curr_cfg.get("smart_post_processing", {}).get("model", "qwen2.5-1.5b")
        is_15b = "1.5b" in curr_model
        model_display = "● Qwen 2.5-1.5B (⇄ 0.5B)" if is_15b else "● Qwen 2.5-0.5B (⇄ 1.5B)"

        def toggle_slm_model():
            target_model = "qwen2.5-0.5b" if is_15b else "qwen2.5-1.5b"
            target_path = "models/qwen2.5-0.5b-instruct-q4_k_m.gguf" if is_15b else "models/qwen2.5-1.5b-instruct-q4_k_m.gguf"
            save_config({
                "smart_post_processing": {
                    "model": target_model,
                    "model_path": target_path
                }
            })
            self._dash_restart()

        btn_slm = tk.Label(eng_btns, text=model_display, font=("Segoe UI", 8, "bold"),
                           fg=PURPLE, bg=PURPLE_BG, padx=6, pady=5, cursor="hand2")
        btn_slm.pack(side="left", expand=True, fill="x", padx=(3, 0))
        btn_slm.bind("<Button-1>", lambda e: toggle_slm_model())
        btn_slm.bind("<Enter>", lambda e: btn_slm.configure(bg="#3a2562"))
        btn_slm.bind("<Leave>", lambda e: btn_slm.configure(bg=PURPLE_BG))

        # -- Кнопки действий --
        btns = tk.Frame(main, bg=BG)
        btns.pack(fill="x")

        def make_action_btn(parent, text, command, bg_c=BTN, hover_c=BTN_HOVER, fg_c=TEXT):
            btn = tk.Label(parent, text=text, font=("Segoe UI Semibold", 8),
                           fg=fg_c, bg=bg_c, padx=8, pady=6, cursor="hand2")
            btn.pack(side="left", expand=True, fill="x", padx=2)
            btn.bind("<Button-1>", lambda e: command())
            btn.bind("<Enter>", lambda e: btn.configure(bg=hover_c))
            btn.bind("<Leave>", lambda e: btn.configure(bg=bg_c))
            return btn

        def open_logs():
            try:
                log_path = os.path.join(os.path.dirname(__file__), "whisper-history.log")
                if os.path.exists(log_path):
                    os.startfile(log_path)
            except Exception:
                pass

        if calm_mode:
            make_action_btn(btns, "✓ Calm", self._dash_toggle_calm,
                            CALM_ON_BG, CALM_ON_HOVER)
        else:
            make_action_btn(btns, "Calm Mode", self._dash_toggle_calm)

        make_action_btn(btns, "Логи", open_logs)
        make_action_btn(btns, "⟳ Перезапуск", self._dash_restart)
        make_action_btn(btns, "✕ Выход", self._dash_quit)

        # -- Позиционирование и анимация --
        win.update_idletasks()
        win_w = max(WIDTH, win.winfo_reqwidth())
        win_h = win.winfo_reqheight()

        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()

        x = screen_w - win_w - 18
        y_end = screen_h - win_h - 52
        y_start = y_end + 20

        win.geometry(f"{win_w}x{win_h}+{x}+{y_start}")
        win.attributes("-alpha", 0.0)

        self._dashboard_win = win
        self._dashboard_visible = True

        # Slide-up + Fade-in
        self._dash_animate(x, win_w, win_h, y_end, y_start, 0)

    def _dash_animate(self, x, w, h, y_end, y_start, step):
        """Ease-out Slide-up + Fade-in Animation."""
        if not self._dashboard_win:
            return
        total = 8
        if step > total:
            return

        t = step / total
        ease = 1 - (1 - t) ** 3  # Ease-out cubic

        y = int(y_start + (y_end - y_start) * ease)
        alpha = min(1.0, ease * 1.3)

        try:
            self._dashboard_win.geometry(f"{w}x{h}+{x}+{y}")
            self._dashboard_win.attributes("-alpha", alpha)
        except Exception:
            return

        if step < total:
            self.root.after(18, self._dash_animate, x, w, h, y_end, y_start, step + 1)

    def _dash_toggle_calm(self):
        """Calm Mode umschalten und Dashboard neu aufbauen."""
        global calm_mode
        calm_mode = not calm_mode
        save_config()
        self._destroy_dashboard()
        self.root.after(50, self._create_dashboard)

    def _dash_restart(self):
        """Neustart aus Dashboard."""
        self._destroy_dashboard()
        if tray_icon:
            on_restart(tray_icon, None)

    def _dash_quit(self):
        """Beenden aus Dashboard."""
        self._destroy_dashboard()
        if tray_icon:
            on_quit(tray_icon, None)


def load_model():
    """ASR-Modell und SmartPostProcessor последовательно при старте загрузить (D-02, D-04, D-06)."""
    global model, post_processor, active_engine_name, configured_engine_name, _is_switching_engine, _engine_error_message
    import traceback

    with _engine_state_cond:
        _is_switching_engine = True
        model = None
        active_engine_name = None
        _engine_error_message = None

    error_log_path = os.path.join(os.path.dirname(__file__), "whisper-error.log")
    cfg = load_config()
    configured_engine_name = asr_engines.resolve_asr_config(cfg)["engine"]

    def _on_fallback(err: Exception) -> None:
        _notify_user(
            "Whisper-Type",
            f"Не удалось загрузить TinyASR ({err}). Запущен запасной движок Whisper.",
            "hand",
        )

    try:
        t0 = time.time()
        with _model_lock:
            loaded_engine = asr_engines.load_engine_with_fallback(
                config=cfg,
                error_log_path=error_log_path,
                on_fallback=_on_fallback,
                model_size=MODEL_SIZE,
                device="cuda",
                compute_type="int8_float16",
            )
            with _engine_state_cond:
                model = loaded_engine
                active_engine_name = loaded_engine.name
                _engine_error_message = None

        load_time = time.time() - t0
        eng_tag = loaded_engine.name.upper()
        append_to_history(f"[STARTUP] Движок {eng_tag} geladen in {load_time:.1f}s")

        # Сброс кэша PyTorch перед инициализацией LLM
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

        # Инициализация и прогрев LLM
        if post_processor:
            update_tray("Lade LLM...", create_icon_loading())
            t_llm_init = time.time()
            post_processor.initialize()
            append_to_history(f"[STARTUP] SmartPostProcessor готов за {time.time() - t_llm_init:.1f}s")

        play_ready_sound()
    except Exception as err:
        with _engine_state_cond:
            model = None
            active_engine_name = None
            _engine_error_message = str(err)
        _append_error_log(f"[STARTUP-ERROR] Критический сбой загрузки ASR:\n{traceback.format_exc()}")
        _notify_user(
            "Whisper-Type Ошибка",
            "Не удалось загрузить ни основную, ни запасную модель распознавания. Проверьте whisper-error.log.",
            "hand",
        )
    finally:
        with _engine_state_cond:
            _is_switching_engine = False
            _engine_state_cond.notify_all()
        _refresh_engine_ui()

def apply_tail_fade_and_padding(
    audio_raw: np.ndarray,
    sample_rate: int = SAMPLE_RATE,
    fade_samples: int = 160,
    pad_sec: float = 0.25
) -> np.ndarray:
    """
    Применяет 10 мс линейный Fade-Out (C0-непрерывность) и добавляет 250 мс тишины (D-04, H-04).
    Предотвращает спектральное растекание и отсечение безударных согласных Silero VAD.
    """
    if len(audio_raw) == 0:
        return np.zeros(int(sample_rate * pad_sec), dtype=np.float32)

    audio_copy = audio_raw.copy().astype(np.float32)
    fade_len = min(fade_samples, len(audio_copy))
    if fade_len > 0:
        fade_curve = np.linspace(1.0, 0.0, fade_len, dtype=np.float32)
        audio_copy[-fade_len:] = audio_copy[-fade_len:] * fade_curve

    tail_padding = np.zeros(int(sample_rate * pad_sec), dtype=np.float32)
    return np.concatenate([audio_copy, tail_padding])


def audio_callback(indata, frames, time_info, status):
    """Wird aufgerufen waehrend der Aufnahme."""
    global audio_overflow_count, audio_level
    if status:
        # Input overflow = Audio-Daten gingen verloren (Buffer zu klein)
        audio_overflow_count += 1
    if recording or _is_draining:
        audio_chunks.append(indata.copy())
        # RMS-Pegel fuer Orb-Animation berechnen (0.0-1.0)
        audio_level = min(1.0, np.sqrt(np.mean(indata**2)) * 5.0)


def start_recording(play_sound: bool = True) -> bool:
    """Aufnahme starten. Возвращает False при недоступности/переключении модели или ошибке аудиопотока."""
    global recording, audio_chunks, audio_overflow_count, stream, target_window
    reject_msg = ""
    with _recording_lock:
        with _engine_state_lock:
            if _is_switching_engine:
                reject_msg = "Модель переключается, подождите секунду."
            elif model is None:
                reject_msg = "Модель недоступна. Проверьте whisper-error.log."
        if not reject_msg:
            if recording or _is_draining or _is_transcribing:
                return False

            target_window = user32.GetForegroundWindow()
            _live_dictation_active.set()

            # Sound VOR der Aufnahme (damit der Beep nicht mitaufgenommen wird)
            if play_sound:
                play_start_sound()

            audio_chunks = []
            audio_overflow_count = 0
            recording = True

            try:
                try:
                    stream = sd.InputStream(
                        samplerate=SAMPLE_RATE,
                        channels=1,
                        dtype="float32",
                        callback=audio_callback,
                        blocksize=512,
                        latency="low",
                    )
                except (sd.PortAudioError, Exception) as e:
                    try:
                        from datetime import datetime
                        log_path = os.path.join(os.path.dirname(__file__), "whisper-history.log")
                        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        with open(log_path, "a", encoding="utf-8") as f:
                            f.write(f"[{timestamp}] Low latency audio init failed ({e}), falling back to default latency.\n")
                    except Exception:
                        pass
                    stream = sd.InputStream(
                        samplerate=SAMPLE_RATE,
                        channels=1,
                        dtype="float32",
                        callback=audio_callback,
                        blocksize=1024,
                        latency=None,
                    )
                stream.start()
            except Exception as stream_err:
                recording = False
                stream = None
                _live_dictation_active.clear()
                append_to_history(f"[FEHLER] Не удалось открыть аудиопоток: {stream_err}")
                return False

    if reject_msg:
        _notify_user("Whisper-Type", reject_msg, "asterisk")
        return False

    update_tray("Aufnahme...", create_icon_recording())
    return True


def stop_recording_and_transcribe():
    """Aufnahme stoppen, transkribieren, Text einfuegen."""
    global recording, stream, audio_level, _is_draining, _is_transcribing, _current_mode, _active_voice_edit_context, _active_ai_lookup_context
    with _recording_lock:
        if not recording or _is_draining or _is_transcribing:
            return

        recording = False
        _is_draining = True
        audio_level = 0.0

    try:
        if stream:
            stream.stop()
            stream.close()
    except Exception as e:
        pass
    finally:
        stream = None
        with _recording_lock:
            _is_draining = False
            _is_transcribing = True

    # Sound NACH dem Stoppen (Aufnahme ist bereits beendet)
    play_stop_sound()

    update_tray("Transkribiere...", create_icon_loading())

    if not audio_chunks:
        with _recording_lock:
            _is_transcribing = False
        _live_dictation_active.clear()
        _current_mode = DictationMode.IDLE
        _active_voice_edit_context = None
        _active_ai_lookup_context = None
        update_tray_status_ready()
        return

    chunk_count = len(audio_chunks)
    audio_raw = np.concatenate(audio_chunks, axis=0).flatten()
    duration = len(audio_raw) / SAMPLE_RATE

    # 10 мс линейное затухание (160 сэмплов) и 250 мс тишины (H-04)
    audio = apply_tail_fade_and_padding(audio_raw, SAMPLE_RATE, 160, 0.25)

    # Overflow-Warnung ins Log schreiben
    if audio_overflow_count > 0:
        try:
            from datetime import datetime
            log_path = os.path.join(os.path.dirname(__file__), "whisper-history.log")
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(f"[{timestamp}] вљ  OVERFLOW: {audio_overflow_count}x Input-Overflow, "
                        f"{chunk_count} Chunks, {duration:.1f}s Audio\n")
        except Exception:
            pass

    if duration < 0.3:
        with _recording_lock:
            _is_transcribing = False
        _live_dictation_active.clear()
        _current_mode = DictationMode.IDLE
        _active_voice_edit_context = None
        update_tray_status_ready()
        return

    try:
        t_start = time.time()
        context = {
            "initial_prompt": INITIAL_PROMPT,
            "filter_hallucinations": filter_hallucinations,
            "process_segments_and_punctuation": process_segments_and_punctuation,
            "apply_spoken_punctuation": apply_spoken_punctuation,
            "apply_word_corrections": apply_word_corrections,
            "remove_trailing_period": remove_trailing_period,
        }

        def on_fallback_notify(title, msg):
            if tray_icon:
                try:
                    tray_icon.notify(msg, title)
                except Exception:
                    pass

        model_missing = False
        with _model_lock:
            with _engine_state_lock:
                current_model = model
                current_eng_name = active_engine_name
            if current_model is None:
                model_missing = True
            else:
                raw_name = getattr(current_model, "name", None)
                if not isinstance(raw_name, str) or not raw_name.strip():
                    raw_name = current_eng_name or "whisper"
                eng_tag = raw_name.strip().upper()
                text = current_model.transcribe(
                    audio,
                    duration,
                    context,
                )
        if model_missing:
            append_to_history("[FEHLER] Модель недоступна для транскрибации.")
            _notify_user("Whisper-Type Ошибка", "Модель недоступна. Проверьте whisper-error.log.", "hand")
            return
        t_transcribe = time.time() - t_start

        # Семантическая постобработка через SmartPostProcessor (D-01..D-05)
        if post_processor and post_processor.enabled and post_processor.is_ready and text:
            t_llm_start = time.time()
            try:
                processed_text = post_processor.process(text, audio_duration=duration)
                t_llm = time.time() - t_llm_start
                if processed_text != text:
                    append_to_history(f"[POST-PROC] {t_llm:.2f}s: '{text}' -> '{processed_text}'")
                    text = processed_text
                else:
                    append_to_history(f"[POST-PROC-BYPASS/UNCHANGED] {t_llm:.2f}s")
            except Exception as pp_err:
                append_to_history(f"[POST-PROC-ERROR] Fallback РЅР° РёСЃС…РѕРґРЅС‹Р№ С‚РµРєСЃС‚: {pp_err}")

        # Performance-Log
        ratio = duration / t_transcribe if t_transcribe > 0 else 0
        append_to_history(f"[PERF-{eng_tag}] {duration:.1f}s Audio в†’ {t_transcribe:.1f}s Transkription ({ratio:.1f}x Echtzeit)")

        if _current_mode == DictationMode.AI_LOOKUP and _active_ai_lookup_context:
            lookup_ctx = _active_ai_lookup_context
            instruction = text.strip() if text else ""
            cfg = load_config()
            ai_cfg = cfg.get("ai_lookup", {})
            default_action = ai_cfg.get("default_action", "Переведи на русский язык")

            if overlay and overlay.root:
                def _show_card_loader():
                    global _floating_card
                    if _floating_card is None:
                        from floating_card import FloatingCardWindow
                        _floating_card = FloatingCardWindow(overlay.root, ai_cfg)
                    _floating_card.show_loading(
                        session_id=lookup_ctx.session_id,
                        cursor_x=lookup_ctx.cursor_x,
                        cursor_y=lookup_ctx.cursor_y,
                        work_area=lookup_ctx.work_area,
                        context=lookup_ctx
                    )
                overlay.root.after(0, _show_card_loader)

            def _run_lookup_inference(ctx, inst):
                global _floating_card
                if post_processor:
                    res = post_processor.lookup(
                        selected_text=ctx.selected_text,
                        instruction=inst,
                        default_action=default_action,
                        lock_timeout=float(ai_cfg.get("lock_timeout_sec", 5.0))
                    )
                else:
                    res = "Ошибка: SmartPostProcessor не инициализирован."

                def _display():
                    global _floating_card
                    if _floating_card and _floating_card.is_alive() and _floating_card.current_session_id == ctx.session_id:
                        _floating_card.show_content(ctx.session_id, "AI LOOKUP", res)

                if overlay and overlay.root:
                    overlay.root.after(0, _display)

                clean_sel = (ctx.selected_text or "").replace("\r", "").replace("\n", " ").strip()
                clean_inst = (inst or "").replace("\r", "").replace("\n", " ").strip()
                clean_res = (res or "").replace("\r", "").replace("\n", " ").strip()
                append_to_history(f"[AI-LOOKUP] '{clean_sel}' + '{clean_inst}' -> '{clean_res}'")

            threading.Thread(target=_run_lookup_inference, args=(lookup_ctx, instruction), daemon=True).start()
            _active_ai_lookup_context = None
            _current_mode = DictationMode.IDLE
            return

        if text:
            if _current_mode == DictationMode.VOICE_EDIT and _active_voice_edit_context:
                cfg = load_config()
                if post_processor:
                    transformed = post_processor.transform(
                        selected_text=_active_voice_edit_context.selected_text,
                        instruction=text,
                        timeout_sec=cfg.get("voice_edit", {}).get("slm_timeout_sec", 4.5)
                    )
                else:
                    transformed = _active_voice_edit_context.selected_text

                paste_transformed_text(_active_voice_edit_context, transformed, cfg)
                append_to_history(f"[VOICE-EDIT] '{_active_voice_edit_context.selected_text}' + '{text}' -> '{transformed}'")
                _active_voice_edit_context = None
                _current_mode = DictationMode.IDLE
                return
            if target_window:
                user32.SetForegroundWindow(target_window)
                for _ in range(8):
                    if user32.GetForegroundWindow() == target_window:
                        break
                    time.sleep(0.005)
                time.sleep(0.015)

            old_clipboard = ""
            try:
                old_clipboard = pyperclip.paste()
            except Exception:
                pass

            pyperclip.copy(text)
            time.sleep(0.01)  # Optimiert (vorher 0.05s)
            keyboard.send("ctrl+v")

            time.sleep(0.06)  # Optimiert (vorher 0.15s)
            try:
                pyperclip.copy(old_clipboard)
            except Exception:
                pass

            append_to_history(text, duration)

    except Exception as e:
        append_to_history(f"[FEHLER] Transkription fehlgeschlagen: {e}")
    finally:
        with _recording_lock:
            _is_transcribing = False
        _live_dictation_active.clear()
        _current_mode = DictationMode.IDLE
        _active_voice_edit_context = None
        _active_ai_lookup_context = None

    update_tray_status_ready()


def handle_dictation_hotkey():
    threading.Thread(target=_toggle_dictation_worker, daemon=True).start()

def handle_voice_edit_hotkey():
    threading.Thread(target=_toggle_voice_edit_worker, daemon=True).start()

def handle_ai_lookup_hotkey():
    threading.Thread(target=_toggle_ai_lookup_worker, daemon=True).start()

def _reset_pending_mode_start(
    prev_mode: DictationMode,
    prev_ve_ctx: Optional[VoiceEditContext],
    prev_ai_ctx: Optional[AILookupContext],
    prev_color: Optional[str],
) -> None:
    """Откатывает режим, контекст и цвет оверлея при отказе start_recording() (D-03)."""
    global _current_mode, _active_voice_edit_context, _active_ai_lookup_context
    _current_mode = prev_mode
    _active_voice_edit_context = prev_ve_ctx
    _active_ai_lookup_context = prev_ai_ctx
    if overlay and prev_color is not None:
        overlay.set_theme_color(prev_color)


def _check_engine_ready_before_capture() -> bool:
    """Единый pre-check готовности движка ДО capture_selected_text(cfg) (D-03)."""
    ready, msg = _is_engine_ready_for_input()
    if not ready:
        _notify_user("Whisper-Type", msg, "asterisk")
        return False
    return True


def _toggle_ai_lookup_worker():
    global _current_mode, _active_ai_lookup_context, _ai_lookup_session_counter
    if not recording:
        if not _check_engine_ready_before_capture():
            return
        if not can_activate_mode(DictationMode.AI_LOOKUP):
            try:
                winsound.Beep(200, 150)
            except Exception:
                pass
            return
        cfg = load_config()
        cursor_pos, work_area = get_cursor_and_work_area()
        ctx = capture_selected_text(cfg)
        if not ctx:
            return
        prev_mode = _current_mode
        prev_ve_ctx = _active_voice_edit_context
        prev_ai_ctx = _active_ai_lookup_context
        prev_color = getattr(overlay, "_theme_color", "#00ff66") if overlay else None
        _ai_lookup_session_counter += 1
        lookup_ctx = AILookupContext(
            session_id=_ai_lookup_session_counter,
            selected_text=ctx.selected_text,
            target_hwnd=ctx.target_hwnd,
            cursor_x=cursor_pos[0],
            cursor_y=cursor_pos[1],
            work_area=work_area,
            created_at=time.time(),
            original_clipboard=ctx.original_clipboard,
            is_non_text_clipboard=ctx.is_non_text_clipboard,
            result_copied=False,
            mode=DictationMode.AI_LOOKUP
        )
        _active_ai_lookup_context = lookup_ctx
        _current_mode = DictationMode.AI_LOOKUP
        if overlay:
            overlay.set_theme_color(cfg.get("ai_lookup", {}).get("overlay_color", "#00d2ff"))
        play_ai_lookup_start_sound()
        if not start_recording(play_sound=False):
            _reset_pending_mode_start(prev_mode, prev_ve_ctx, prev_ai_ctx, prev_color)
    else:
        if _current_mode == DictationMode.AI_LOOKUP:
            stop_recording_and_transcribe()
        else:
            try:
                winsound.Beep(200, 150)
            except Exception:
                pass

def _toggle_dictation_worker():
    global _current_mode
    if not recording:
        if not _check_engine_ready_before_capture():
            return
        prev_mode = _current_mode
        prev_ve_ctx = _active_voice_edit_context
        prev_ai_ctx = _active_ai_lookup_context
        prev_color = getattr(overlay, "_theme_color", "#00ff66") if overlay else None
        _current_mode = DictationMode.DICTATION
        if overlay:
            overlay.set_theme_color("#00ff66")
        if not start_recording():
            _reset_pending_mode_start(prev_mode, prev_ve_ctx, prev_ai_ctx, prev_color)
    else:
        stop_recording_and_transcribe()

def _toggle_voice_edit_worker():
    global _current_mode, _active_voice_edit_context
    if not recording:
        if not _check_engine_ready_before_capture():
            return
        cfg = load_config()
        ctx = capture_selected_text(cfg)
        if not ctx:
            return  # Ничего не выделено, сигнал Low Beep уже прозвучал
        prev_mode = _current_mode
        prev_ve_ctx = _active_voice_edit_context
        prev_ai_ctx = _active_ai_lookup_context
        prev_color = getattr(overlay, "_theme_color", "#00ff66") if overlay else None
        _active_voice_edit_context = ctx
        _current_mode = DictationMode.VOICE_EDIT
        if overlay:
            overlay.set_theme_color(cfg.get("voice_edit", {}).get("overlay_color", "#8b5cf6"))
        play_voice_edit_start_sound()
        if not start_recording(play_sound=False):
            _reset_pending_mode_start(prev_mode, prev_ve_ctx, prev_ai_ctx, prev_color)
    else:
        stop_recording_and_transcribe()

def hotkey_loop():
    """Неблокирующий диспетчер глобальных хоткеев (D-04: < 1 ms в потоке хука)."""
    while model is None:
        time.sleep(0.1)

    cfg = load_config()
    ve_hotkey = cfg.get("voice_edit", {}).get("hotkey", VOICE_EDIT_HOTKEY)

    keyboard.add_hotkey(HOTKEY, handle_dictation_hotkey)
    keyboard.add_hotkey(ve_hotkey, handle_voice_edit_hotkey)
    ai_hotkey = cfg.get("ai_lookup", {}).get("hotkey", AI_LOOKUP_HOTKEY)
    keyboard.add_hotkey(ai_hotkey, handle_ai_lookup_hotkey)

    while True:
        time.sleep(1.0)

def _unused_clean():
    return
    pass
    pass
    pass
    pass
    pass

    while True:
        break
        if not recording:
            start_recording()
        else:
            stop_recording_and_transcribe()
        while False:
            time.sleep(0.01)


def on_restart(icon, item):
    global _file_server
    if _file_server:
        _file_server.stop()
    """Neustart ueber Tray-Menue: neue Instanz starten, dann aktuelle beenden.

    Verwendet pythonw (nicht cmd.exe) fuer den verzГ¶gerten Start,
    damit kein Terminal-Fenster sichtbar wird.
    """
    script_dir = os.path.dirname(os.path.abspath(__file__))
    script_path = os.path.join(script_dir, "whisper-dictate.py")
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    # pythonw -c fuer den Sleep: komplett unsichtbar, kein cmd.exe noetig
    restart_code = (
        "import time,subprocess;"
        f"time.sleep(2);"
        f"subprocess.Popen([r'{pythonw}',r'{script_path}'],cwd=r'{script_dir}')"
    )
    CREATE_NEW_PROCESS_GROUP = 0x00000200
    DETACHED_PROCESS = 0x00000008
    CREATE_NO_WINDOW = 0x08000000
    subprocess.Popen(
        [pythonw, "-c", restart_code],
        creationflags=CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS | CREATE_NO_WINDOW,
        close_fds=True,
    )
    icon.stop()
    os._exit(0)


def on_toggle_calm(icon, item):
    """Calm Mode umschalten (statisches Mic-Icon statt Electric Border)."""
    global calm_mode
    calm_mode = not calm_mode
    save_config()


def on_activate(icon, item):
    """Dashboard oeffnen/schliessen bei Links-Klick auf Tray-Icon."""
    _dashboard_toggle.set()


def on_quit(icon, item):
    global _file_server
    if _file_server:
        _file_server.stop()
    """Beenden ueber Tray-Menue."""
    icon.stop()
    os._exit(0)


def main():
    global tray_icon

    # Autostart sicherstellen (Registry Run-Key setzen, alte .lnk aufraeumen)
    ensure_autostart()

    # Config laden (calm_mode, smart_post_processing etc.)
    config = load_config()
    global configured_engine_name
    configured_engine_name = asr_engines.resolve_asr_config(config)["engine"]

    # SmartPostProcessor РёРЅСЃС‚Р°РЅС†РёСЂРѕРІР°РЅРёРµ (D-01..D-08)
    try:
        global post_processor
        post_processor = pp_module.create_post_processor(config)
    except Exception as e:
        post_processor = None

    # Tray-Icon mit vollstaendigem Kontextmenue (Engine-Switcher, Calm Mode, Dashboard)
    menu = build_tray_menu()
    tray_icon = pystray.Icon(
        "whisper-dictate",
        create_icon_loading(),
        "Whisper Diktiertool - Lade Modell...",
        menu,
    )

    # Links-Klick oeffnet Dashboard, Rechts-Klick oeffnet das native Kontextmenue
    _original_on_notify = tray_icon._on_notify
    def _patched_on_notify(wparam, lparam):
        if lparam == 0x0202:  # WM_LBUTTONUP: Dashboard
            _dashboard_toggle.set()
        else:
            _original_on_notify(wparam, lparam)
    tray_icon._on_notify = _patched_on_notify
    if hasattr(tray_icon, "_message_handlers"):
        tray_icon._message_handlers[pystray._win32.win32.WM_NOTIFY] = _patched_on_notify

    # Recording-Overlay (floating "REC" Anzeige)
    global overlay
    overlay = RecordingOverlay()
    overlay.start()

    # Hotkey-Loops und Modell-Laden in Hintergrund-Threads
    hotkey_thread = threading.Thread(target=hotkey_loop, daemon=True)
    hotkey_thread.start()


    model_thread = threading.Thread(target=load_model, daemon=True)
    model_thread.start()

    def _notify_tray(title: str, msg: str, sound_type: str = 'asterisk'):
        if tray_icon:
            try:
                tray_icon.notify(msg, title)
            except Exception:
                pass
        try:
            if sound_type == 'hand':
                winsound.MessageBeep(winsound.MB_ICONHAND)
            else:
                winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except Exception:
            pass

    global _file_server
    _file_server = FileTranscriptionServer(
        model_getter=lambda: model if (model and model.is_loaded) else None,
        model_lock=_model_lock,
        live_dictation_event=_live_dictation_active,
        on_notify=_notify_tray,
        acquire_model=_acquire_model_for_file_job,
        release_model=_release_model_for_file_job,
        engine_state_cond=_engine_state_cond,
        is_busy_getter=_is_file_job_busy,
    )
    _file_server.start()

    # Tray-Icon blockiert den Hauptthread (muss so sein)
    try:
        append_to_history("[MAIN] Starting tray_icon.run()...")
        tray_icon.run()
    except Exception as e:
        import traceback
        append_to_history(f"[TRAY-EXCEPTION] {e}\n{traceback.format_exc()}")
    finally:
        append_to_history("[MAIN] tray_icon.run() exited -> os._exit(0)")
        os._exit(0)


if __name__ == "__main__":
    main()
