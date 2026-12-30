"""Режим голосового редактирования выделенного текста (Voice Edit)."""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional

from dicto.modes.common import (
    begin_mode_or_warn,
    is_slm_ready,
    notify_slm_unavailable,
    paste_text_with_snapshot,
    resolve_restore_delay_sec,
)
from dicto.platform import ClipboardSnapshot, PlatformAdapter, SoundCue
from dicto.state import AppState, DictationMode, VoiceEditContext

logger = logging.getLogger("dicto.modes.voice_edit")


def start_voice_edit(
    state: AppState,
    platform: PlatformAdapter,
    config: Optional[dict[str, Any]] = None,
    on_notify: Optional[Callable[[str, str, str], None]] = None,
) -> bool:
    """Атомарный вход в VOICE_EDIT с проверкой enabled && is_ready и снимком буфера."""
    if not begin_mode_or_warn(state, DictationMode.VOICE_EDIT, platform):
        return False

    if not is_slm_ready(state):
        notify_slm_unavailable(platform, on_notify, "Голосовое редактирование")
        state.finish_mode(DictationMode.VOICE_EDIT)
        return False

    snapshot = platform.snapshot_clipboard()
    target_hwnd = platform.get_foreground_window()
    ve_cfg = (config or {}).get("post_processor", {}).get("voice_edit", {})
    timeout_sec = float(ve_cfg.get("capture_timeout_ms", 350)) / 1000.0
    poll_sec = float(ve_cfg.get("capture_poll_interval_ms", 20)) / 1000.0
    max_chars = int(ve_cfg.get("max_selected_chars", 3500))

    selected = platform.capture_selected_text(timeout_sec=timeout_sec, poll_interval_sec=poll_sec)
    if not selected or not selected.strip():
        platform.restore_clipboard(snapshot)
        platform.play_cue(SoundCue.WARNING)
        state.finish_mode(DictationMode.VOICE_EDIT)
        return False

    ctx = VoiceEditContext(
        selected_text=selected[:max_chars],
        target_hwnd=target_hwnd,
        original_clipboard=snapshot.text,
        original_is_non_text=snapshot.is_non_text,
    )
    with state.recording_lock:
        state.active_voice_edit_context = ctx
        state.target_window = target_hwnd
        state.recording = True
    platform.play_cue(SoundCue.VOICE_EDIT_START)
    return True


def complete_voice_edit(
    instruction: str,
    state: AppState,
    platform: PlatformAdapter,
    on_history: Optional[Callable[[str, float, str], None]] = None,
    duration: float = 0.0,
    config: Optional[dict[str, Any]] = None,
) -> Optional[str]:
    """Применяет инструкцию к выделенному тексту и возвращает исходный буфер при отмене/сбое."""
    with state.recording_lock:
        ctx = state.active_voice_edit_context
    if ctx is None:
        state.finish_mode(DictationMode.VOICE_EDIT)
        return None

    snapshot = ClipboardSnapshot(text=ctx.original_clipboard, is_non_text=ctx.original_is_non_text)
    try:
        if not instruction or not instruction.strip() or not is_slm_ready(state):
            platform.restore_clipboard(snapshot)
            return None
        transformed = state.post_processor.transform(ctx.selected_text, instruction)
        if not transformed:
            platform.restore_clipboard(snapshot)
            return None
        paste_text_with_snapshot(
            transformed,
            target_hwnd=ctx.target_hwnd,
            platform=platform,
            snapshot=snapshot,
            restore_delay_sec=resolve_restore_delay_sec(config),
        )
        if on_history is not None:
            on_history(f"{instruction} -> {transformed}", duration, "VOICE_EDIT")
        return transformed
    finally:
        state.finish_mode(DictationMode.VOICE_EDIT)
