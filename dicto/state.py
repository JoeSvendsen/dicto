"""Единое потокобезопасное состояние Dicto с жёсткой иерархией локов.

DAG локов:
  - model_lock -> engine_state_lock (разрешено)
  - recording_lock -> engine_state_lock (разрешено)
  - model_lock <-> recording_lock (СТРОГО ЗАПРЕЩЕНО)
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

CONTEXT_MEMORY_TTL_SEC = 90.0
CONTEXT_MEMORY_MAX_PHRASES = 2
CONTEXT_PHRASE_MAX_CHARS = 240


class DictationMode(str, Enum):
    IDLE = "idle"
    DICTATION = "dictation"
    VOICE_EDIT = "voice_edit"
    AI_LOOKUP = "ai_lookup"


@dataclass
class VoiceEditContext:
    selected_text: str
    target_hwnd: int
    original_clipboard: Optional[str] = None
    original_is_non_text: bool = False


@dataclass
class AILookupContext:
    selected_text: str
    cursor_x: int
    cursor_y: int
    work_area: tuple[int, int, int, int]
    session_id: int
    original_clipboard: Optional[str] = None
    original_is_non_text: bool = False


@dataclass
class AppState:
    """Единый контейнер изменяемого состояния приложения и всех локов."""

    model_lock: threading.Lock = field(default_factory=threading.Lock)
    recording_lock: threading.Lock = field(default_factory=threading.Lock)
    engine_state_lock: threading.Lock = field(default_factory=threading.Lock)
    engine_state_cond: threading.Condition = field(init=False)

    live_dictation_event: threading.Event = field(default_factory=threading.Event)
    shutdown_event: threading.Event = field(default_factory=threading.Event)

    # Защищено recording_lock
    recording: bool = False
    is_draining: bool = False
    is_transcribing: bool = False
    current_mode: DictationMode = DictationMode.IDLE
    active_voice_edit_context: Optional[VoiceEditContext] = None
    active_ai_lookup_context: Optional[AILookupContext] = None
    ai_lookup_session_counter: int = 0
    target_window: int = 0
    last_context_hwnd: int = 0
    last_context_title: str = ""
    last_context_phrases: list[tuple[float, str]] = field(default_factory=list)

    # Защищено engine_state_lock
    is_switching_engine: bool = False
    active_file_jobs: int = 0
    configured_engine_name: str = "tinyasr"
    active_engine_name: Optional[str] = None
    engine_error_message: str = ""

    # Защищено model_lock
    model: Any = None
    post_processor: Any = None

    def __post_init__(self) -> None:
        self.engine_state_cond = threading.Condition(self.engine_state_lock)

    def try_begin_mode(self, target_mode: DictationMode) -> bool:
        """Атомарно переводит приложение из IDLE в target_mode под recording_lock."""
        if target_mode == DictationMode.IDLE:
            return False
        with self.recording_lock:
            if self.recording or self.is_draining or self.is_transcribing:
                return False
            if self.current_mode != DictationMode.IDLE:
                return False
            self.current_mode = target_mode
            self.live_dictation_event.set()
            return True

    def finish_mode(self, expected_mode: Optional[DictationMode] = None) -> None:
        """Гарантированно возвращает приложение в IDLE и сбрасывает контекст."""
        with self.recording_lock:
            if expected_mode is not None and self.current_mode != expected_mode:
                return
            self.recording = False
            self.is_draining = False
            self.is_transcribing = False
            self.current_mode = DictationMode.IDLE
            self.active_voice_edit_context = None
            self.active_ai_lookup_context = None
            self.live_dictation_event.clear()

    def next_lookup_session_id(self) -> int:
        with self.recording_lock:
            self.ai_lookup_session_counter += 1
            return self.ai_lookup_session_counter

    def get_recent_context(
        self,
        hwnd: int,
        window_title: str = "",
        *,
        now: Optional[float] = None,
        ttl_sec: float = CONTEXT_MEMORY_TTL_SEC,
    ) -> list[str]:
        """Возвращает 1-2 свежие фразы ТОЛЬКО для того же окна и заголовка; иначе очищает контекст."""
        ts = time.monotonic() if now is None else float(now)
        norm_title = (window_title or "").strip()
        with self.recording_lock:
            window_changed = (
                hwnd <= 0
                or hwnd != self.last_context_hwnd
                or (bool(norm_title) and bool(self.last_context_title) and norm_title != self.last_context_title)
            )
            if window_changed:
                self.last_context_phrases.clear()
                self.last_context_hwnd = hwnd if hwnd > 0 else 0
                self.last_context_title = norm_title
                return []
            fresh = [(t, p) for t, p in self.last_context_phrases if (ts - t) <= ttl_sec]
            self.last_context_phrases = fresh[-CONTEXT_MEMORY_MAX_PHRASES:]
            return [p for _, p in self.last_context_phrases]

    def record_context_phrase(
        self,
        hwnd: int,
        window_title: str,
        phrase: str,
        *,
        now: Optional[float] = None,
    ) -> None:
        """Сохраняет фразу в кратковременную память активного окна."""
        clean = " ".join((phrase or "").split()).strip()
        if not clean or hwnd <= 0:
            return
        ts = time.monotonic() if now is None else float(now)
        norm_title = (window_title or "").strip()
        snippet = clean[:CONTEXT_PHRASE_MAX_CHARS]
        with self.recording_lock:
            if hwnd != self.last_context_hwnd or (
                bool(norm_title) and bool(self.last_context_title) and norm_title != self.last_context_title
            ):
                self.last_context_phrases.clear()
            self.last_context_hwnd = hwnd
            self.last_context_title = norm_title
            self.last_context_phrases.append((ts, snippet))
            self.last_context_phrases = self.last_context_phrases[-CONTEXT_MEMORY_MAX_PHRASES:]
