"""Тесты AI Lookup: SLM-логика, FloatingCardWindow и координация dicto.modes (S7, S8)."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from dicto.modes import complete_ai_lookup, start_ai_lookup
from dicto.platform import Rect
from dicto.postprocess import (
    LOOKUP_SYSTEM_PROMPT,
    SmartPostProcessor,
    calculate_lookup_max_tokens,
    sanitize_lookup_response,
)
from dicto.state import AILookupContext, AppState, DictationMode
from dicto.ui.floating_card import FloatingCardWindow, calculate_card_coordinates
from tests.fakes import DummyPostProcessorBackend, FakePlatform


class TestAILookupSLM(unittest.TestCase):
    def setUp(self):
        self.backend = DummyPostProcessorBackend()
        self.processor = SmartPostProcessor(backend=self.backend, enabled=True, mode="slm")
        self.processor.initialize()

    def test_lookup_system_prompt_rules(self):
        self.assertIn("СТРОГО по существу", LOOKUP_SYSTEM_PROMPT)
        self.assertIn("ИСКЛЮЧИТЕЛЬНО РУССКИЙ", LOOKUP_SYSTEM_PROMPT)
        self.assertIn("ИСКЛЮЧЕНИЕ ДЛЯ АНГЛИЙСКОГО", LOOKUP_SYSTEM_PROMPT)

    def test_sanitize_lookup_response_strips_preambles_quotes_and_cjk(self):
        self.assertEqual(sanitize_lookup_response("Вот перевод: Привет мир"), "Привет мир")
        self.assertEqual(sanitize_lookup_response('«Чистый ответ»'), "Чистый ответ")
        self.assertEqual(sanitize_lookup_response("Текст 中文 без иероглифов"), "Текст без иероглифов")
        self.assertEqual(sanitize_lookup_response(""), "")

    def test_calculate_lookup_max_tokens_bounded(self):
        self.assertGreaterEqual(calculate_lookup_max_tokens("hi", "translate", 1024), 128)
        self.assertLessEqual(calculate_lookup_max_tokens("word " * 1000, "summarize", 1024), 1024)

    def test_lookup_unavailable_when_rules_only(self):
        sp = SmartPostProcessor(backend=None, enabled=False, mode="rules_only")
        self.assertFalse(sp.is_slm_available())
        self.assertIn("недоступен", sp.lookup("some text"))


class TestFloatingCard(unittest.TestCase):
    def test_calculate_card_coordinates_mirrors_and_clamps(self):
        wa = (0, 0, 1920, 1080)
        x, y = calculate_card_coordinates(1880, 1040, 500, 200, wa)
        self.assertLessEqual(x + 500, 1920 - 16)
        self.assertLessEqual(y + 200, 1080 - 16)

        neg_wa = (-1920, 0, 0, 1080)
        nx, ny = calculate_card_coordinates(-50, 50, 500, 200, neg_wa)
        self.assertGreaterEqual(nx, -1920 + 16)
        self.assertLessEqual(nx + 500, -16)

    def test_floating_card_copy_and_dismiss_via_platform(self):
        master = MagicMock()
        plat = FakePlatform()
        card = FloatingCardWindow(master, platform=plat)
        card.current_content = "Готовый ответ"
        card.copy_to_clipboard()
        self.assertEqual(plat.clipboard_text, "Готовый ответ")
        self.assertTrue(card.result_copied)

        ctx = AILookupContext(
            selected_text="sel",
            cursor_x=10,
            cursor_y=10,
            work_area=(0, 0, 1920, 1080),
            session_id=1,
            original_clipboard="OLD",
        )
        card.context = ctx
        card.result_copied = False
        card.dismiss(restore_clipboard=True)
        self.assertEqual(plat.clipboard_text, "OLD")
        self.assertTrue(card.is_destroyed)


class TestAILookupCoordinator(unittest.TestCase):
    def test_dictation_mode_and_context_and_clipboard_restore(self):
        self.assertEqual(DictationMode.AI_LOOKUP.value, "ai_lookup")
        backend = DummyPostProcessorBackend()
        sp = SmartPostProcessor(backend=backend, enabled=True, mode="slm")
        sp.initialize()

        state = AppState(post_processor=sp)
        plat = FakePlatform()
        plat.clipboard_text = "KEEP_ORIG"
        plat.selected_text_to_return = "Error: TypeError"

        self.assertTrue(start_ai_lookup(state, plat))
        self.assertEqual(state.current_mode, DictationMode.AI_LOOKUP)
        res = complete_ai_lookup("объясни", state, plat)
        self.assertTrue(bool(res))
        self.assertEqual(plat.clipboard_text, "KEEP_ORIG")
        self.assertEqual(state.current_mode, DictationMode.IDLE)
