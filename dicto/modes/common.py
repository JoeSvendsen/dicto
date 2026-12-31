"""Общая координация режимов Dicto (атомарный state-gate, clipboard, focus)."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Optional

from dicto.platform import ClipboardSnapshot, PlatformAdapter, SoundCue
from dicto.postprocess.rules import (
    apply_rules_pipeline,
    apply_spoken_punctuation,
    apply_word_corrections,
    capitalize_sentences,
    remove_trailing_period,
)
from dicto.state import AppState, DictationMode

logger = logging.getLogger("dicto.modes")

DEFAULT_CLIPBOARD_RESTORE_DELAY_SEC = 0.25
CLIPBOARD_COPY_SETTLE_SEC = 0.02


def resolve_restore_delay_sec(config: Optional[dict[str, Any]] = None) -> float:
    """Читает задержку восстановления буфера обмена из конфига (мс -> сек)."""
    ve_cfg = (config or {}).get("post_processor", {}).get("voice_edit", {})
    if isinstance(ve_cfg, dict) and "clipboard_restore_delay_ms" in ve_cfg:
        try:
            ms = float(ve_cfg["clipboard_restore_delay_ms"])
            return max(0.0, ms / 1000.0)
        except (TypeError, ValueError):
            pass
    return DEFAULT_CLIPBOARD_RESTORE_DELAY_SEC


def is_slm_ready(state: AppState) -> bool:
    """Единая проверка готовности SLM для Voice Edit и AI Lookup."""
    pp = state.post_processor
    if pp is None:
        return False
    if hasattr(pp, "is_slm_available"):
        return bool(pp.is_slm_available())
    return bool(getattr(pp, "enabled", False) and getattr(pp, "is_ready", False))


def notify_slm_unavailable(
    platform: PlatformAdapter,
    on_notify: Optional[Callable[[str, str, str], None]],
    mode_label: str,
) -> None:
    """Вежливо предупреждает пользователя, что режим требует включённой SLM."""
    platform.play_cue(SoundCue.WARNING)
    msg = f"Режим «{mode_label}» недоступен: языковая модель отключена (режим rules_only)."
    logger.info(msg)
    if on_notify is not None:
        try:
            on_notify("Dicto", msg, "warning")
        except Exception:
            pass


def process_dictation_text(
    raw_text: str,
    state: AppState,
    config: Optional[dict[str, Any]] = None,
    recent_context: Optional[list[str]] = None,
) -> str:
    """Прогоняет распознанный текст через SLM (если готова) или правила (Lite/fallback)."""
    if not raw_text:
        return ""
    cfg = config or {}
    text_rules = cfg.get("text_rules", {}) if isinstance(cfg.get("text_rules"), dict) else {}
    audio_cfg = cfg.get("audio", {}) if isinstance(cfg.get("audio"), dict) else {}
    short_max = int(audio_cfg.get("short_text_max_words", 3))

    pp = state.post_processor
    if pp is not None and getattr(pp, "enabled", False) and getattr(pp, "is_ready", False):
        pre_text = apply_spoken_punctuation(raw_text, text_rules.get("spoken_punctuation"))
        pre_text = apply_word_corrections(pre_text, text_rules.get("word_corrections"))
        try:
            processed = pp.process(pre_text, recent_context=recent_context)
        except TypeError:
            processed = pp.process(pre_text)
        processed = capitalize_sentences(processed)
        if short_max > 0:
            processed = remove_trailing_period(processed, max_words=short_max)
        if processed != raw_text:
            logger.info("[POST-PROC] %r -> %r", raw_text[:160], processed[:160])
        return processed
    return apply_rules_pipeline(raw_text, text_rules_config=text_rules, short_text_max_words=short_max)


def paste_text_with_snapshot(
    text: str,
    target_hwnd: int,
    platform: PlatformAdapter,
    snapshot: Optional[ClipboardSnapshot] = None,
    restore_delay_sec: float = DEFAULT_CLIPBOARD_RESTORE_DELAY_SEC,
) -> bool:
    """Вставляет текст через безопасный снимок/восстановление буфера и Focus Guard."""
    if not text:
        return False
    saved = snapshot if snapshot is not None else platform.snapshot_clipboard()
    if not platform.clipboard_copy(text):
        logger.warning("Не удалось скопировать результат в буфер обмена.")
        platform.play_cue(SoundCue.ERROR)
        return False
    if restore_delay_sec > 0:
        time.sleep(CLIPBOARD_COPY_SETTLE_SEC)
    ok = platform.paste_into_window(hwnd=target_hwnd if target_hwnd > 0 else None)
    if not ok:
        platform.play_cue(SoundCue.WARNING)
        # Оставляем результат в буфере, чтобы пользователь мог вставить вручную
        return False
    # Ждём, пока целевое приложение асинхронно считает вставляемый текст из буфера
    if restore_delay_sec > 0:
        time.sleep(restore_delay_sec)
    # Восстанавливаем исходный буфер только если он был текстовым (без затирания не-текстового)
    if not saved.is_non_text and saved.text is not None:
        platform.restore_clipboard(saved)
    return True


def begin_mode_or_warn(
    state: AppState,
    target: DictationMode,
    platform: PlatformAdapter,
) -> bool:
    """Атомарный вход в режим с учётом переключения ASR-движка."""
    with state.engine_state_cond:
        if state.is_switching_engine:
            platform.play_cue(SoundCue.WARNING)
            return False
    return state.try_begin_mode(target)
