"""Режим всплывающего AI-анализа выделенного текста (AI Lookup) с восстановлением буфера."""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional

from dicto.modes.common import begin_mode_or_warn, is_slm_ready, notify_slm_unavailable
from dicto.platform import ClipboardSnapshot, PlatformAdapter, SoundCue
from dicto.state import AILookupContext, AppState, DictationMode

logger = logging.getLogger("dicto.modes.ai_lookup")


def start_ai_lookup(
    state: AppState,
    platform: PlatformAdapter,
    config: Optional[dict[str, Any]] = None,
    on_notify: Optional[Callable[[str, str, str], None]] = None,
) -> bool:
    """Атомарный вход в AI_LOOKUP: проверяет SLM, снимает снимок буфера и захватывает выделение."""
    if not begin_mode_or_warn(state, DictationMode.AI_LOOKUP, platform):
        return False

    if not is_slm_ready(state):
        notify_slm_unavailable(platform, on_notify, "AI Анализ")
        state.finish_mode(DictationMode.AI_LOOKUP)
        return False

    snapshot = platform.snapshot_clipboard()
    selected = platform.capture_selected_text(timeout_sec=0.35, poll_interval_sec=0.02)
    if not selected or not selected.strip():
        platform.restore_clipboard(snapshot)
        platform.play_cue(SoundCue.WARNING)
        state.finish_mode(DictationMode.AI_LOOKUP)
        return False

    cursor = platform.get_cursor_context()
    wa = cursor.work_area
    ai_cfg = (config or {}).get("post_processor", {}).get("ai_lookup", {})
    max_chars = int(
        (config or {}).get("post_processor", {}).get("voice_edit", {}).get("max_selected_chars", 3500)
    )
    session_id = state.next_lookup_session_id()
    ctx = AILookupContext(
        selected_text=selected[:max_chars],
        cursor_x=cursor.x,
        cursor_y=cursor.y,
        work_area=(wa.left, wa.top, wa.right, wa.bottom),
        session_id=session_id,
        original_clipboard=snapshot.text,
        original_is_non_text=snapshot.is_non_text,
    )
    with state.recording_lock:
        state.active_ai_lookup_context = ctx
        state.recording = True
    platform.play_cue(SoundCue.AI_LOOKUP_START)
    return True


def complete_ai_lookup(
    instruction: str,
    state: AppState,
    platform: PlatformAdapter,
    default_action: str = "Переведи на русский язык",
    on_history: Optional[Callable[[str, float, str], None]] = None,
    duration: float = 0.0,
) -> Optional[str]:
    """Выполняет lookup и гарантированно восстанавливает исходный буфер обмена."""
    with state.recording_lock:
        ctx = state.active_ai_lookup_context
    if ctx is None:
        state.finish_mode(DictationMode.AI_LOOKUP)
        return None

    snapshot = ClipboardSnapshot(text=ctx.original_clipboard, is_non_text=ctx.original_is_non_text)
    try:
        if not is_slm_ready(state):
            return None
        result = state.post_processor.lookup(
            selected_text=ctx.selected_text,
            instruction=instruction or "",
            default_action=default_action,
        )
        if on_history is not None:
            on_history(f"{instruction or default_action} -> {result}", duration, "AI_LOOKUP")
        return result
    finally:
        # Гарантированное восстановление буфера обмена (фикс асимметрии Mirror-Flows)
        platform.restore_clipboard(snapshot)
        state.finish_mode(DictationMode.AI_LOOKUP)
