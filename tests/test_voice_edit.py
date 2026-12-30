"""Тесты Voice Edit: санитизация, SLM и Win32/Platform координация (S7)."""

from __future__ import annotations

import sys
import unittest
from unittest.mock import patch

from dicto.modes import complete_voice_edit, start_voice_edit
from dicto.platform import PlatformAdapter, SoundCue, get_platform, reset_platform_cache
from dicto.postprocess import (
    TRANSFORMATION_SYSTEM_PROMPT,
    SmartPostProcessor,
    sanitize_transformation_response,
)
from dicto.state import AppState, DictationMode, VoiceEditContext
from tests.fakes import DummyPostProcessorBackend, FakePlatform


class TestVoiceEditSLM(unittest.TestCase):
    def setUp(self):
        self.backend = DummyPostProcessorBackend(
            responses={"сделай вежливее": "Будьте добры, проверьте задачу."}
        )
        self.processor = SmartPostProcessor(backend=self.backend, enabled=True, mode="slm")
        self.processor.initialize()

    def test_prompt_and_sanitizer(self):
        self.assertIn("ТОЛЬКО", TRANSFORMATION_SYSTEM_PROMPT)
        self.assertEqual(sanitize_transformation_response("Вот исправленный вариант: Привет", "привет"), "Привет")
        self.assertEqual(sanitize_transformation_response("```python\nx = 1\n```", "x=1"), "x = 1")
        self.assertEqual(sanitize_transformation_response("```python\nx = 1\n```", "```\nx=1\n```"), "```python\nx = 1\n```")
        self.assertEqual(sanitize_transformation_response("готово", "orig\n"), "готово\n")

    def test_transform_empty_returns_original(self):
        self.assertEqual(self.processor.transform("", "инструкция"), "")
        self.assertEqual(self.processor.transform("текст", ""), "текст")
        self.assertEqual(self.processor.transform("   ", "инструкция"), "   ")


class TestVoiceEditCoordinator(unittest.TestCase):
    def test_modes_and_context(self):
        self.assertEqual(DictationMode.IDLE.value, "idle")
        self.assertEqual(DictationMode.DICTATION.value, "dictation")
        self.assertEqual(DictationMode.VOICE_EDIT.value, "voice_edit")
        ctx = VoiceEditContext(selected_text="text", target_hwnd=12345, original_clipboard="clip")
        self.assertEqual(ctx.target_hwnd, 12345)

    def test_voice_edit_flow_and_clipboard_restore(self):
        backend = DummyPostProcessorBackend(responses={"перепиши": "Новый текст"})
        sp = SmartPostProcessor(backend=backend, enabled=True, mode="slm")
        sp.initialize()
        state = AppState(post_processor=sp)
        plat = FakePlatform()
        plat.clipboard_text = "ORIG"
        plat.selected_text_to_return = "Старый текст"

        self.assertTrue(start_voice_edit(state, plat))
        self.assertEqual(state.current_mode, DictationMode.VOICE_EDIT)
        res = complete_voice_edit("перепиши", state, plat)
        self.assertEqual(res, "Новый текст")
        self.assertIn("ctrl+v", plat.sent_hotkeys)
        self.assertEqual(plat.clipboard_text, "ORIG")
        self.assertEqual(state.current_mode, DictationMode.IDLE)

    @unittest.skipIf(sys.platform != "win32", "Win32 retry test")
    def test_win32_clipboard_copy_retry(self):
        reset_platform_cache()
        plat = get_platform()
        with patch("pyperclip.copy", side_effect=[Exception("Locked"), Exception("Locked"), None]) as m:
            self.assertTrue(plat.clipboard_copy("test", retries=3, initial_delay=0.001))
            self.assertEqual(m.call_count, 3)
        with patch("pyperclip.copy", side_effect=Exception("Perm Error")):
            self.assertFalse(plat.clipboard_copy("test", retries=2, initial_delay=0.001))
