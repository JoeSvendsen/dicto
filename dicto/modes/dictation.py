"""Режим обычной диктовки (единый hardened pipeline поверх PlatformAdapter)."""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional

from dicto.modes.common import (
    begin_mode_or_warn,
    paste_text_with_snapshot,
    process_dictation_text,
    resolve_restore_delay_sec,
)
from dicto.platform import PlatformAdapter, SoundCue
from dicto.state import AppState, DictationMode

logger = logging.getLogger("dicto.modes.dictation")


def start_dictation(state: AppState, platform: PlatformAdapter) -> bool:
    """Захватывает режим DICTATION и запоминает целевое окно."""
    if not begin_mode_or_warn(state, DictationMode.DICTATION, platform):
        return False
    hwnd = platform.get_foreground_window()
    with state.recording_lock:
        state.target_window = hwnd
        state.recording = True
    platform.play_cue(SoundCue.RECORD_START)
    return True


def complete_dictation(
    raw_text: str,
    state: AppState,
    platform: PlatformAdapter,
    config: Optional[dict[str, Any]] = None,
    on_history: Optional[Callable[[str, float, str], None]] = None,
    duration: float = 0.0,
) -> Optional[str]:
    """Постобработка и вставка надиктованного текста с гарантированным возвратом в IDLE."""
    try:
        if not raw_text or not raw_text.strip():
            return None
        with state.recording_lock:
            target_hwnd = state.target_window
        window_title = platform.get_window_title(target_hwnd) if hasattr(platform, "get_window_title") else ""
        recent_context = state.get_recent_context(target_hwnd, window_title)
        final_text = process_dictation_text(raw_text, state, config=config, recent_context=recent_context)
        paste_text_with_snapshot(
            final_text,
            target_hwnd=target_hwnd,
            platform=platform,
            restore_delay_sec=resolve_restore_delay_sec(config),
        )
        state.record_context_phrase(target_hwnd, window_title, final_text)
        if on_history is not None:
            on_history(final_text, duration, "DICTATION")
        return final_text
    finally:
        state.finish_mode(DictationMode.DICTATION)
