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
ENGINE_SWITCH_HOTKEY = "ctrl+alt+e"
DEFAULT_ENGINE = "whisper"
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
engine_mgr = None
current_engine = "whisper"
stream = None
target_window = None
tray_icon = None
calm_mode = False  # True = statisches Mic-Icon statt Electric Border
post_processor = None  # РРЅСЃС‚Р°РЅСЃ SmartPostProcessor (D-01..D-08)
_dashboard_toggle = threading.Event()  # Signal von Tray (Links-Klick) an tkinter-Thread
_model_lock = threading.Lock()
_live_dictation_active = threading.Event()
_file_server = None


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
    """Heutige Diktate zaehlen und Audio-Dauer summieren aus whisper-history.log."""
    try:
        from datetime import datetime
        today = datetime.now().strftime("%Y-%m-%d")
        log_path = os.path.join(os.path.dirname(__file__), "whisper-history.log")
        if not os.path.exists(log_path):
            return 0, 0.0
        count = 0
        total_seconds = 0.0
        with open(log_path, "r", encoding="utf-8") as f:
            for line in f:
                # Nur echte Diktate: [2026-02-23 15:47:45] (14.8s) Text...
                if not line.startswith(f"[{today}"):
                    continue
                m = re.match(r'\[.+?\] \((\d+\.?\d*)s\) .+', line)
                if m:
                    count += 1
                    total_seconds += float(m.group(1))
        return count, total_seconds
    except Exception:
        return 0, 0.0


def get_recent_logs(max_entries=20):
    """Letzte Diktate aus whisper-history.log fuer Dashboard-Anzeige.

    Filtert DEBUG/PERF/STARTUP-Zeilen heraus, parst nur echte Diktate.
    Liest nur die letzten 500 Zeilen fuer Performance bei grossen Logdateien.
    """
    log_path = os.path.join(os.path.dirname(__file__), "whisper-history.log")
    if not os.path.exists(log_path):
        return []
    entries = []
    try:
        with open(log_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        for line in lines[-500:]:
            if any(tag in line for tag in ("[DEBUG]", "[PERF]", "[STARTUP]", "[FEHLER]", "OVERFLOW")):
                continue
            # Neues Format mit Dauer: [2026-02-23 14:32:05] (12.3s) Text...
            m = re.match(r'\[(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})\] \((\d+\.?\d*)s\) (.+)', line)
            if m:
                entries.append({
                    "date": m.group(1), "time": m.group(2),
                    "duration": float(m.group(3)), "text": m.group(4).strip()
                })
                continue
            # Altes Format ohne Dauer: [2026-02-17 23:47:02] Text...
            m = re.match(r'\[(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})\] (.+)', line)
            if m:
                text = m.group(3).strip()
                if not text.startswith("["):
                    entries.append({
                        "date": m.group(1), "time": m.group(2),
                        "duration": 0, "text": text
                    })
    except Exception:
        pass
    return entries[-max_entries:]


def update_tray(status_text, icon_img):
    """Tray-Icon und Tooltip aktualisieren."""
    if tray_icon:
        tray_icon.icon = icon_img
        count, total_sec = get_today_stats()
        stats = ""
        if count > 0:
            minutes = total_sec / 60
            stats = f" | Heute: {count}x, {minutes:.1f} Min"
        tray_icon.title = f"Whisper Diktiertool - {status_text}{stats}"


def play_start_sound():
    """Kurzer hoher Ton = Aufnahme gestartet."""
    winsound.Beep(800, 100)


def play_stop_sound():
    """Kurzer tiefer Ton = Aufnahme gestoppt."""
    winsound.Beep(500, 100)


def play_engine_switch_sound():
    """Aufsteigender Doppelton beim Umschalten des ASR-Engines."""
    try:
        winsound.Beep(700, 70)
        winsound.Beep(1050, 90)
    except Exception:
        pass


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
    global calm_mode, current_engine
    defaults = {
        "calm_mode": False,
        "engine": "whisper",
        "smart_post_processing": {
            "enabled": True,
            "model": "qwen2.5-0.5b",
            "model_path": "models/qwen2.5-0.5b-instruct-q4_k_m.gguf",
            "backend": "llama_cpp",
            "timeout_sec": 2.5,
            "temperature": 0.1,
            "n_ctx": 1024,
            "min_overlap_ratio": 0.40
        }
    }
    if not os.path.exists(CONFIG_PATH):
        calm_mode = defaults["calm_mode"]
        current_engine = defaults["engine"]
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
        current_engine = "whisper"
        if current_engine not in ("whisper", "gigaam"):
            current_engine = "whisper"
        return user_cfg
    except Exception:
        calm_mode = defaults["calm_mode"]
        current_engine = defaults["engine"]
        return defaults


def save_config(updates: dict = None):
    """
    РќРµСЂР°Р·СЂСѓС€Р°СЋС‰РµРµ СЃРѕС…СЂР°РЅРµРЅРёРµ РЅР°СЃС‚СЂРѕРµРє: РѕР±СЉРµРґРёРЅСЏРµС‚ РѕР±РЅРѕРІР»РµРЅРёСЏ СЃ С‚РµРєСѓС‰РёРј С„Р°Р№Р»РѕРј,
    СЃРѕС…СЂР°РЅСЏСЏ РІСЃРµ РЅРµРёР·РІРµСЃС‚РЅС‹Рµ Рё РІР»РѕР¶РµРЅРЅС‹Рµ РєР»СЋС‡Рё (D-06).
    """
    cfg = load_config()
    if updates:
        for k, v in updates.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    else:
        cfg["calm_mode"] = calm_mode
        cfg["engine"] = current_engine
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def get_engine_display_name():
    """Benutzerfreundlicher Name des aktuellen ASR-Engines."""
    return "Whisper (OpenAI)" if current_engine == "whisper" else "GigaAM (РЎР±РµСЂ + Silero)"


def update_tray_status_ready():
    """Tray-Status auf 'Bereit' mit aktuellem Engine-Tag aktualisieren."""
    eng_tag = "Whisper" if current_engine == "whisper" else "GigaAM"
    if tray_icon:
        try:
            tray_icon.menu = build_tray_menu()
        except Exception:
            pass
    update_tray(f"Bereit [{eng_tag}] (CTRL+ALT+D)", create_icon_idle())


def build_tray_menu():
    """Kontextmenue fuer das System-Tray-Icon."""
    return pystray.Menu(
        pystray.MenuItem("Панель управления (Dashboard)", on_activate, default=True),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Движок: Whisper (OpenAI large-v3-turbo)", lambda icon, item: None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Спокойный режим (Calm Mode)", on_toggle_calm, checked=lambda item: calm_mode),
        pystray.MenuItem("Перезапустить", on_restart),
        pystray.MenuItem("Выход", on_quit),
    )


_switch_lock = threading.Lock()


def switch_engine(engine_name: str, show_sound=True):
    """Dynamisches Umschalten des ASR-Engines (whisper <-> gigaam) mit VRAM-Bereinigung."""
    global current_engine, engine_mgr, model
    if engine_mgr is None:
        return
    if current_engine == engine_name and engine_mgr.get_current_engine().is_loaded:
        return

    # Р—Р°С‰РёС‚Р° РѕС‚ РїР°СЂР°Р»Р»РµР»СЊРЅС‹С… РєР»РёРєРѕРІ
    if not _switch_lock.acquire(blocking=False):
        return

    try:
        try:
            update_tray(f"Lade {engine_name.upper()}...", create_icon_loading())
        except Exception:
            pass

        t0 = time.time()
        engine_mgr.set_engine(engine_name)
        current_engine = engine_name
        model = engine_mgr.get_current_engine()
        save_config()
        elapsed = time.time() - t0
        append_to_history(f"[ENGINE] РђРєС‚РёРІРЅС‹Р№ РґРІРёР¶РѕРє РїРµСЂРµРєР»СЋС‡РµРЅ РЅР°: {current_engine.upper()} Р·Р° {elapsed:.2f}s")
        if show_sound:
            play_engine_switch_sound()
        if tray_icon:
            try:
                tray_icon.notify(f"Активный движок: {current_engine.upper()}", "Whisper-Type")
            except Exception:
                pass
        update_tray_status_ready()
    except Exception as e:
        append_to_history(f"[FEHLER] Fehler beim Umschalten auf {engine_name}: {e}")
        try:
            update_tray_status_ready()
        except Exception:
            pass
    finally:
        _switch_lock.release()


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
                width=4, capstyle="round", fill="#00ff66"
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
        """Premium Dashboard Popup mit Stats, Verlauf und Controls."""
        import tkinter as tk

        if self._dashboard_win:
            self._destroy_dashboard()
            return

        # в”Ђв”Ђ Design Tokens в”Ђв”Ђ
        BG = "#0c0c18"
        CARD = "#13132a"
        CARD_BORDER = "#222244"
        BORDER = "#282850"
        ACCENT = "#ef4444"
        GREEN = "#22c55e"
        AMBER = "#f59e0b"
        TEXT = "#eaeaf2"
        TEXT2 = "#9494b0"
        TEXT3 = "#5c5c78"
        DIVIDER = "#1c1c38"
        BTN = "#181834"
        BTN_HOVER = "#262650"
        CALM_ON_BG = "#14301a"
        CALM_ON_HOVER = "#1e4826"
        LOG_ROW_HOVER = "#12122a"
        WIDTH = 370

        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=BORDER)

        # Aeusserer Rahmen (1px Border)
        inner = tk.Frame(win, bg=BG)
        inner.pack(fill="both", expand=True, padx=1, pady=1)

        # Rote Akzentlinie oben
        tk.Frame(inner, bg=ACCENT, height=2).pack(fill="x")

        # Hauptbereich
        main = tk.Frame(inner, bg=BG)
        main.pack(fill="both", expand=True, padx=24, pady=(20, 20))

        # Mindestbreite erzwingen
        spacer = tk.Frame(main, bg=BG, height=0, width=WIDTH - 50)
        spacer.pack(fill="x")
        spacer.pack_propagate(False)

        # в”Ђв”Ђ Header в”Ђв”Ђ
        hdr = tk.Frame(main, bg=BG)
        hdr.pack(fill="x", pady=(0, 4))

        tk.Label(hdr, text="Whisper Diktiertool",
                 font=("Segoe UI Semibold", 14), fg=TEXT, bg=BG).pack(side="left")

        close_btn = tk.Label(hdr, text="\u2715", font=("Segoe UI", 12),
                             fg=TEXT3, bg=BG, cursor="hand2", padx=4)
        close_btn.pack(side="right")
        close_btn.bind("<Button-1>", lambda e: self._destroy_dashboard())
        close_btn.bind("<Enter>", lambda e: close_btn.configure(fg=ACCENT))
        close_btn.bind("<Leave>", lambda e: close_btn.configure(fg=TEXT3))

        # в”Ђв”Ђ Status-Zeile в”Ђв”Ђ
        status_f = tk.Frame(main, bg=BG)
        status_f.pack(fill="x", pady=(2, 16))

        dot_cv = tk.Canvas(status_f, width=10, height=10, bg=BG, highlightthickness=0)
        dot_cv.pack(side="left", padx=(0, 8), pady=3)

        if recording:
            dot_color, status_text = ACCENT, "Recording..."
        elif model is not None:
            dot_color, status_text = GREEN, "Ready"
        else:
            dot_color, status_text = "#71717a", "Loading model..."

        dot_cv.create_oval(1, 1, 9, 9, fill=dot_color, outline=dot_color)

        tk.Label(status_f, text=status_text, font=("Segoe UI", 10),
                 fg=TEXT2, bg=BG).pack(side="left")

        tk.Label(status_f, text="CTRL+ALT+D", font=("Consolas", 9),
                 fg=TEXT3, bg=BG).pack(side="right")

        # в”Ђв”Ђ Trennlinie в”Ђв”Ђ
        tk.Frame(main, bg=DIVIDER, height=1).pack(fill="x", pady=(0, 16))

        # в”Ђв”Ђ Statistik-Karten в”Ђв”Ђ
        count, total_sec = get_today_stats()
        minutes = total_sec / 60

        tk.Label(main, text="TODAY", font=("Segoe UI Semibold", 9),
                 fg=TEXT3, bg=BG).pack(anchor="w", pady=(0, 10))

        cards_row = tk.Frame(main, bg=BG)
        cards_row.pack(fill="x", pady=(0, 16))

        def make_stat_card(parent, value, label, accent_color, pad_kw):
            wrapper = tk.Frame(parent, bg=CARD_BORDER)
            wrapper.pack(side="left", expand=True, fill="x", **pad_kw)

            card_inner = tk.Frame(wrapper, bg=CARD)
            card_inner.pack(fill="both", expand=True, padx=1, pady=1)

            # Farbiger Akzent-Balken links
            accent_bar = tk.Frame(card_inner, bg=accent_color, width=3)
            accent_bar.pack(side="left", fill="y")
            accent_bar.pack_propagate(False)

            content = tk.Frame(card_inner, bg=CARD, padx=14, pady=10)
            content.pack(side="left", fill="both", expand=True)

            tk.Label(content, text=str(value), font=("Segoe UI", 26, "bold"),
                     fg=TEXT, bg=CARD).pack(anchor="w")
            tk.Label(content, text=label, font=("Segoe UI", 9),
                     fg=TEXT2, bg=CARD).pack(anchor="w", pady=(2, 0))

        make_stat_card(cards_row, count, "Dictations", GREEN, {"padx": (0, 5)})
        make_stat_card(cards_row, f"{minutes:.1f}", "Min Saved", AMBER, {"padx": (5, 0)})

        # в”Ђв”Ђ Trennlinie в”Ђв”Ђ
        tk.Frame(main, bg=DIVIDER, height=1).pack(fill="x", pady=(0, 16))

        # в”Ђв”Ђ Verlauf в”Ђв”Ђ
        logs = get_recent_logs(8)

        history_hdr = tk.Frame(main, bg=BG)
        history_hdr.pack(fill="x", pady=(0, 10))

        tk.Label(history_hdr, text="HISTORY", font=("Segoe UI Semibold", 9),
                 fg=TEXT3, bg=BG).pack(side="left")

        tk.Label(history_hdr, text="click to copy", font=("Segoe UI", 8),
                 fg=TEXT3, bg=BG).pack(side="right")

        if logs:
            from datetime import datetime
            today_str = datetime.now().strftime("%Y-%m-%d")

            COPIED_BG = "#1a2a1a"  # Kurzer gruener Flash nach Kopieren

            for entry in reversed(logs):
                row = tk.Frame(main, bg=BG, cursor="hand2")
                row.pack(fill="x", pady=1)

                # Datums-Prefix fuer aeltere Eintraege
                if entry["date"] == today_str:
                    time_display = entry["time"][:5]
                    time_width = 5
                else:
                    time_display = entry["date"][5:] + " " + entry["time"][:5]
                    time_width = 11

                tk.Label(row, text=time_display, font=("Consolas", 9),
                         fg=TEXT3, bg=BG, width=time_width, anchor="w").pack(side="left")

                if entry["duration"] > 0:
                    dur = f"{entry['duration']:.0f}s"
                    tk.Label(row, text=dur, font=("Consolas", 9),
                             fg=ACCENT, bg=BG, width=4, anchor="e").pack(side="left", padx=(6, 8))
                else:
                    tk.Frame(row, bg=BG, width=52).pack(side="left")

                # Text-Vorschau (gekuerzt)
                preview = entry["text"]
                max_chars = 30 if entry["date"] != today_str else 36
                if len(preview) > max_chars:
                    preview = preview[:max_chars] + "\u2026"
                tk.Label(row, text=preview, font=("Segoe UI", 9),
                         fg=TEXT2, bg=BG, anchor="w").pack(side="left", fill="x")

                # Klick kopiert den vollen Text in die Zwischenablage
                full_text = entry["text"]
                all_widgets = [row] + list(row.winfo_children())

                def copy_text(e, txt=full_text, ws=all_widgets):
                    pyperclip.copy(txt)
                    # Gruener Flash als Bestaetigung
                    for w in ws:
                        w.configure(bg=COPIED_BG)
                    row_ref = ws[0]
                    row_ref.after(400, lambda: [
                        w.configure(bg=BG) for w in ws if w.winfo_exists()])

                for w in all_widgets:
                    w.bind("<Button-1>", copy_text)
                    w.bind("<Enter>", lambda e, ws=all_widgets: [
                        x.configure(bg=LOG_ROW_HOVER) for x in ws])
                    w.bind("<Leave>", lambda e, ws=all_widgets: [
                        x.configure(bg=BG) for x in ws])
        else:
            tk.Label(main, text="No dictations yet",
                     font=("Segoe UI", 9), fg=TEXT3, bg=BG).pack(anchor="w", pady=(0, 4))

        # в”Ђв”Ђ Trennlinie в”Ђв”Ђ
        tk.Frame(main, bg=DIVIDER, height=1).pack(fill="x", pady=(14, 12))

        # в”Ђв”Ђ Р”РІРёР¶РѕРє ASR в”Ђв”Ђ
        eng_header = tk.Frame(main, bg=BG)
        eng_header.pack(fill="x", pady=(0, 6))

        tk.Label(eng_header, text="ASR ENGINE", font=("Segoe UI Semibold", 9),
                 fg=TEXT3, bg=BG).pack(side="left")

        eng_btns = tk.Frame(main, bg=BG)
        eng_btns.pack(fill="x", pady=(0, 14))

        btn = tk.Label(eng_btns, text="\u25cf Whisper (OpenAI large-v3-turbo)", font=("Segoe UI Semibold", 9),
                       fg="#22c55e", bg="#14301a", padx=10, pady=6)
        btn.pack(side="left", expand=True, fill="x")

        # Aktions-Buttons
        btns = tk.Frame(main, bg=BG)
        eng_btns.pack(fill="x", pady=(0, 14))

        def make_engine_card(parent, name, label, is_active):
            bg_col = "#14301a" if is_active else BTN
            fg_col = "#22c55e" if is_active else TEXT2
            hover_col = "#1e4826" if is_active else BTN_HOVER
            dot = "\u25cf " if is_active else "\u25cb "
            btn = tk.Label(parent, text=dot + label, font=("Segoe UI Semibold", 9),
                           fg=fg_col, bg=bg_col, padx=8, pady=6, cursor="hand2")
            btn.pack(side="left", padx=(0, 6), expand=True, fill="x")
            btn.bind("<Button-1>", lambda e: self._dash_switch_engine(name))
            btn.bind("<Enter>", lambda e: btn.configure(bg=hover_col))
            btn.bind("<Leave>", lambda e: btn.configure(bg=bg_col))
            return btn

        make_engine_card(eng_btns, "whisper", "Whisper", current_engine == "whisper")
        make_engine_card(eng_btns, "gigaam", "GigaAM (РЎР±РµСЂ)", current_engine == "gigaam")

        # в”Ђв”Ђ Aktions-Buttons в”Ђв”Ђ
        btns = tk.Frame(main, bg=BG)
        btns.pack(fill="x")

        def make_action_btn(parent, text, command, bg_c=BTN, hover_c=BTN_HOVER, fg_c=TEXT):
            btn = tk.Label(parent, text=text, font=("Segoe UI Semibold", 9),
                           fg=fg_c, bg=bg_c, padx=12, pady=7, cursor="hand2")
            btn.pack(side="left", padx=(0, 6))
            btn.bind("<Button-1>", lambda e: command())
            btn.bind("<Enter>", lambda e: btn.configure(bg=hover_c))
            btn.bind("<Leave>", lambda e: btn.configure(bg=bg_c))
            return btn

        if calm_mode:
            make_action_btn(btns, "\u2713 Calm Mode", self._dash_toggle_calm,
                            CALM_ON_BG, CALM_ON_HOVER)
        else:
            make_action_btn(btns, "Calm Mode", self._dash_toggle_calm)

        make_action_btn(btns, "\u21bb Restart", self._dash_restart)
        make_action_btn(btns, "\u23fb Quit", self._dash_quit)

        # в”Ђв”Ђ Positionierung & Animation в”Ђв”Ђ
        win.update_idletasks()
        win_w = max(WIDTH, win.winfo_reqwidth())
        win_h = win.winfo_reqheight()

        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()

        x = screen_w - win_w - 16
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

    def _dash_switch_engine(self, new_engine):
        """Umschalten des ASR-Engines ueber Dashboard."""
        if current_engine != new_engine:
            threading.Thread(target=switch_engine, args=(new_engine,), daemon=True).start()
            self._destroy_dashboard()
            self.root.after(350, self._create_dashboard)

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
    """ASR-Modell und SmartPostProcessor РїРѕСЃР»РµРґРѕРІР°С‚РµР»СЊРЅРѕ РїСЂРё СЃС‚Р°СЂС‚Рµ Р·Р°РіСЂСѓР·РёС‚СЊ (D-02)."""
    global model, engine_mgr, post_processor
    import traceback
    try:
        t0 = time.time()
        engine_mgr = asr_engines.EngineManager(default_engine=current_engine)
        engine_mgr.set_engine(current_engine)
        model = engine_mgr.get_current_engine()
        load_time = time.time() - t0
        append_to_history(f"[STARTUP] Р”РІРёР¶РѕРє {current_engine.upper()} geladen in {load_time:.1f}s")

        # D-01: РЎР±СЂРѕСЃ РєСЌС€Р° PyTorch РїРµСЂРµРґ РёРЅРёС†РёР°Р»РёР·Р°С†РёРµР№ LLM
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

        # D-02: РРЅРёС†РёР°Р»РёР·Р°С†РёСЏ Рё РїСЂРѕРіСЂРµРІ LLM
        if post_processor:
            update_tray("Lade LLM...", create_icon_loading())
            t_llm_init = time.time()
            post_processor.initialize()
            append_to_history(f"[STARTUP] SmartPostProcessor РіРѕС‚РѕРІ Р·Р° {time.time() - t_llm_init:.1f}s")

        update_tray_status_ready()
        play_ready_sound()
    except Exception:
        # Fehler in Logdatei schreiben (pythonw hat keine Konsole)
        log_path = os.path.join(os.path.dirname(__file__), "whisper-error.log")
        with open(log_path, "w", encoding="utf-8") as f:
            f.write(traceback.format_exc())
        update_tray("FEHLER - siehe whisper-error.log", create_icon_loading())


def audio_callback(indata, frames, time_info, status):
    """Wird aufgerufen waehrend der Aufnahme."""
    global audio_overflow_count, audio_level
    if status:
        # Input overflow = Audio-Daten gingen verloren (Buffer zu klein)
        audio_overflow_count += 1
    if recording:
        audio_chunks.append(indata.copy())
        # RMS-Pegel fuer Orb-Animation berechnen (0.0-1.0)
        audio_level = min(1.0, np.sqrt(np.mean(indata**2)) * 5.0)


def start_recording():
    """Aufnahme starten."""
    global recording, audio_chunks, audio_overflow_count, stream, target_window
    if recording:
        return

    target_window = user32.GetForegroundWindow()
    _live_dictation_active.set()

    # Sound VOR der Aufnahme (damit der Beep nicht mitaufgenommen wird)
    play_start_sound()

    audio_chunks = []
    audio_overflow_count = 0
    recording = True
    stream = sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
        callback=audio_callback,
        blocksize=1024,
        latency="high",
    )
    stream.start()

    update_tray("Aufnahme...", create_icon_recording())


def stop_recording_and_transcribe():
    """Aufnahme stoppen, transkribieren, Text einfuegen."""
    global recording, stream, audio_level
    if not recording:
        return

    recording = False
    audio_level = 0.0

    if stream:
        stream.stop()
        stream.close()
        stream = None

    # Sound NACH dem Stoppen (Aufnahme ist bereits beendet)
    play_stop_sound()

    update_tray("Transkribiere...", create_icon_loading())

    if not audio_chunks:
        _live_dictation_active.clear()
        update_tray_status_ready()
        return

    chunk_count = len(audio_chunks)
    audio = np.concatenate(audio_chunks, axis=0).flatten()
    duration = len(audio) / SAMPLE_RATE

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
        _live_dictation_active.clear()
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

        with _model_lock:
            text = engine_mgr.transcribe_with_fallback(
                audio,
                duration,
                context,
                log_fn=append_to_history,
                notify_fn=on_fallback_notify,
            )
        t_transcribe = time.time() - t_start

        # D-01: РЎР±СЂРѕСЃ РєСЌС€Р° PyTorch РїРѕСЃР»Рµ ASR РїРµСЂРµРґ Р·Р°РїСѓСЃРєРѕРј LLM
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

        # РЎРµРјР°РЅС‚РёС‡РµСЃРєР°СЏ РїРѕСЃС‚РѕР±СЂР°Р±РѕС‚РєР° С‡РµСЂРµР· SmartPostProcessor (D-01..D-05)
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
        eng_tag = current_engine.upper()
        append_to_history(f"[PERF-{eng_tag}] {duration:.1f}s Audio в†’ {t_transcribe:.1f}s Transkription ({ratio:.1f}x Echtzeit)")

        if text:
            if target_window:
                user32.SetForegroundWindow(target_window)
                time.sleep(0.02)  # Optimiert (vorher 0.1s)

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
        _live_dictation_active.clear()

    update_tray_status_ready()


def hotkey_loop():
    """Keyboard-Loop in eigenem Thread fuer Aufnahme (CTRL+ALT+D)."""
    # Warte bis Modell geladen
    while model is None:
        time.sleep(0.1)

    while True:
        keyboard.wait(HOTKEY)
        if not recording:
            start_recording()
        else:
            stop_recording_and_transcribe()
        while keyboard.is_pressed(HOTKEY):
            time.sleep(0.01)


def engine_switch_hotkey_loop():
    """Keyboard-Loop fuer schnelles Umschalten des ASR-Engines (CTRL+ALT+E)."""
    while engine_mgr is None:
        time.sleep(0.1)

    while True:
        keyboard.wait(ENGINE_SWITCH_HOTKEY)
        if not recording:
            new_eng = "gigaam" if current_engine == "whisper" else "whisper"
            threading.Thread(target=switch_engine, args=(new_eng,), daemon=True).start()
        while keyboard.is_pressed(ENGINE_SWITCH_HOTKEY):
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
    overlay = RecordingOverlay()
    overlay.start()

    # Hotkey-Loops und Modell-Laden in Hintergrund-Threads
    hotkey_thread = threading.Thread(target=hotkey_loop, daemon=True)
    hotkey_thread.start()

    # engine_switch_hotkey отключен - используется только стабильный Whisper
    # engine_hotkey_thread = threading.Thread(target=engine_switch_hotkey_loop, daemon=True)
    # engine_hotkey_thread.start()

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
        model_getter=lambda: engine_mgr.get_current_engine() if (engine_mgr and engine_mgr.get_current_engine().is_loaded) else None,
        model_lock=_model_lock,
        live_dictation_event=_live_dictation_active,
        on_notify=_notify_tray
    )
    _file_server.start()

    # Tray-Icon blockiert den Hauptthread (muss so sein)
    try:
        tray_icon.run()
    finally:
        os._exit(0)


if __name__ == "__main__":
    main()
