"""Единое потокобезопасное состояние Dicto с жёсткой иерархией локов.

DAG локов:
  - model_lock -> engine_state_lock (разрешено)
  - recording_lock -> engine_state_lock (разрешено)
  - model_lock <-> recording_lock (СТРОГО ЗАПРЕЩЕНО)
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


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
