"""Тесты паритета Mirror-Flows для режимов dicto.modes (S7)."""

from __future__ import annotations

from dicto.modes import (
    complete_ai_lookup,
    complete_dictation,
    start_ai_lookup,
    start_dictation,
    start_voice_edit,
)
from dicto.platform.base import SoundCue
from dicto.postprocess import SmartPostProcessor
from dicto.state import AppState, DictationMode
from tests.fakes import DummyPostProcessorBackend, FakePlatform


def _make_ready_slm():
    backend = DummyPostProcessorBackend()
    sp = SmartPostProcessor(backend=backend, enabled=True, mode="slm")
    sp.initialize()
    return sp


def test_modes_are_mutually_exclusive():
    state = AppState(post_processor=_make_ready_slm())
    plat = FakePlatform()
    plat.selected_text_to_return = "selected text"

    assert start_dictation(state, plat) is True
    assert state.current_mode == DictationMode.DICTATION
    assert start_voice_edit(state, plat) is False
    assert start_ai_lookup(state, plat) is False
    state.finish_mode(DictationMode.DICTATION)
    assert state.current_mode == DictationMode.IDLE


def test_dictation_uses_platform_clipboard_and_focus_guard():
    state = AppState()
    plat = FakePlatform()
    plat.clipboard_text = "prev_clip"
    plat.foreground_hwnd = 100
    plat.valid_hwnds.add(100)

    assert start_dictation(state, plat) is True
    res = complete_dictation("привет запятая мир точка", state, plat)
    assert res == "Привет, мир"
    assert plat.paste_calls == [100]
    assert "ctrl+v" in plat.sent_hotkeys
    assert plat.clipboard_text == "prev_clip"
    assert state.current_mode == DictationMode.IDLE


def test_ai_lookup_restores_text_and_non_text_clipboard():
    # 1. Текстовый буфер
    state = AppState(post_processor=_make_ready_slm())
    plat = FakePlatform()
    plat.clipboard_text = "ORIGINAL_TEXT"
    plat.selected_text_to_return = "Hello"

    assert start_ai_lookup(state, plat) is True
    _ = complete_ai_lookup("переведи", state, plat)
    assert plat.clipboard_text == "ORIGINAL_TEXT"
    assert state.current_mode == DictationMode.IDLE

    # 2. Не-текстовый буфер (картинка/файл) не затирается
    plat2 = FakePlatform()
    plat2.clipboard_text = None
    plat2.clipboard_is_non_text = True
    plat2.selected_text_to_return = "Some text"
    assert start_ai_lookup(state, plat2) is True
    _ = complete_ai_lookup("объясни", state, plat2)
    assert state.current_mode == DictationMode.IDLE


def test_voice_edit_and_ai_lookup_warn_gracefully_when_slm_disabled():
    sp_rules = SmartPostProcessor(backend=None, enabled=False, mode="rules_only")
    state = AppState(post_processor=sp_rules)
    plat = FakePlatform()
    plat.clipboard_text = "KEEP_ME"
    notes = []

    assert start_voice_edit(state, plat, on_notify=lambda t, m, l: notes.append((t, m, l))) is False
    assert start_ai_lookup(state, plat, on_notify=lambda t, m, l: notes.append((t, m, l))) is False
    assert plat.cues.count(SoundCue.WARNING) == 2
    assert len(notes) == 2
    assert plat.clipboard_text == "KEEP_ME"
    assert state.current_mode == DictationMode.IDLE
