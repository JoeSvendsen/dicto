"""
tests/test_ai_lookup.py
Ahead-of-Time TDD тест-сьют для AI Lookup & Floating Popup (Ctrl+Alt+T).
Проверяет требования дельт D-01..D-07:
- TestAILookupSLM: LOOKUP_SYSTEM_PROMPT, санитизация преамбул/кавычек, динамический расчет токенов,
  is_slm_available, защита _infer_lock с таймаутом (D-05), VRAM Guard;
- TestFloatingCardGeometry: calculate_card_coordinates с учетом rcWork, отрицательных координат (D-02);
- TestFloatingCardWindowLifecycle: session_id и is_alive discard guard (D-01), динамический re_anchor (D-03),
  восстановление original_clipboard при dismiss (D-04), отмена таймеров after_cancel (D-07);
- TestAILookupCoordinator: DictationMode.AI_LOOKUP, AILookupContext, can_activate_mode шлюз (D-06),
  парсинг логов [AI-LOOKUP] для Dashboard.
"""

import unittest
from unittest.mock import patch, MagicMock
import importlib
import time
import re

from post_processor import (
    SmartPostProcessor,
    DummyPostProcessorBackend,
    LOOKUP_SYSTEM_PROMPT,
    sanitize_lookup_response,
    calculate_lookup_max_tokens,
)
from floating_card import calculate_card_coordinates, FloatingCardWindow

# Динамический импорт whisper-dictate (модуль с дефисом в имени)
whisper_dictate = importlib.import_module("whisper-dictate")
DictationMode = getattr(whisper_dictate, "DictationMode", None)
AILookupContext = getattr(whisper_dictate, "AILookupContext", None)
can_activate_mode = getattr(whisper_dictate, "can_activate_mode", None)
get_cursor_and_work_area = getattr(whisper_dictate, "get_cursor_and_work_area", None)
get_recent_logs = getattr(whisper_dictate, "get_recent_logs", None)
get_today_stats = getattr(whisper_dictate, "get_today_stats", None)


class TestAILookupSLM(unittest.TestCase):
    """Тестирование ядра SLM для режима AI Lookup (Фаза 1)."""

    def setUp(self):
        self.backend = DummyPostProcessorBackend()
        self.processor = SmartPostProcessor(
            backend=self.backend,
            enabled=True,
            config={
                "ai_lookup": {
                    "max_tokens": 1024,
                    "default_action": "Переведи на русский язык",
                },
                "max_selected_chars": 3000,
            }
        )
        self.processor.initialize()

    def test_lookup_system_prompt_rules(self):
        """Проверка строгих правил краткости и языкового якоря в LOOKUP_SYSTEM_PROMPT."""
        prompt = LOOKUP_SYSTEM_PROMPT
        self.assertIn("СТРОГО по существу", prompt)
        self.assertIn("ИСКЛЮЧИТЕЛЬНО РУССКИЙ", prompt)
        self.assertIn("Remote Agents", prompt)
        self.assertIn("ханьцзы", prompt)
        self.assertIn("Вот ваш перевод", prompt)

    def test_sanitize_lookup_response_filters_cjk_glyphs(self):
        """Фильтрация китайских иероглифов из ответа SLM (Zero CJK Guard)."""
        raw = "Различия между Remote Agents: в本地机器 без необходимости."
        res = sanitize_lookup_response(raw)
        self.assertNotIn("本地机器", res)
        self.assertEqual(res, "Различия между Remote Agents: в без необходимости.")

    def test_sanitize_lookup_response_removes_prefixes(self):
        """Срезание паразитных преамбул ('Вот перевод:', 'Конечно, перевожу:')."""
        self.assertEqual(sanitize_lookup_response("Вот перевод: Привет мир"), "Привет мир")
        self.assertEqual(sanitize_lookup_response("Вот ваш перевод: Тестовая строка"), "Тестовая строка")
        self.assertEqual(sanitize_lookup_response("Конечно! Перевод: Готово"), "Готово")
        self.assertEqual(sanitize_lookup_response("Here is the translation: Hello"), "Hello")
        self.assertEqual(sanitize_lookup_response("Ответ: Это ошибка синтаксиса."), "Это ошибка синтаксиса.")

    def test_sanitize_lookup_response_removes_outer_quotes(self):
        """Удаление внешних обрамляющих кавычек."""
        self.assertEqual(sanitize_lookup_response('"Чистый текст"'), "Чистый текст")
        self.assertEqual(sanitize_lookup_response('«Русские кавычки»'), "Русские кавычки")

    def test_calculate_lookup_max_tokens_bounds(self):
        """Динамический расчет токенов ограничен base_max_tokens и имеет нижнюю планку 128."""
        short_sel = "hello world"
        inst = "translate"
        tokens_short = calculate_lookup_max_tokens(short_sel, inst, base_max_tokens=1024)
        self.assertGreaterEqual(tokens_short, 128)
        self.assertLessEqual(tokens_short, 1024)

        huge_sel = "word " * 2000
        tokens_huge = calculate_lookup_max_tokens(huge_sel, inst, base_max_tokens=1024)
        self.assertEqual(tokens_huge, 1024)

    def test_is_slm_available_guard(self):
        """D-05: pre-flight проверка доступности SLM."""
        self.assertTrue(self.processor.is_slm_available())
        self.processor.enabled = False
        self.assertFalse(self.processor.is_slm_available())
        self.processor.enabled = True
        self.processor.backend._loaded = False
        self.assertFalse(self.processor.is_slm_available())

    def test_lookup_empty_selected_text(self):
        """При пустом тексте возвращается информативное сообщение без инференса."""
        res = self.processor.lookup("", "переведи")
        self.assertEqual(res, "Текст не выделен.")

    def test_lookup_slm_unavailable_message(self):
        """D-05: Информативное сообщение при отключенной или ненагруженной модели."""
        self.processor.enabled = False
        res = self.processor.lookup("sample text", "объясни")
        self.assertIn("недоступен", res)

    def test_lookup_lock_timeout_fallback(self):
        """D-05: Возврат сообщения об ошибке при таймауте удержания _infer_lock."""
        acquired = self.processor._infer_lock.acquire(blocking=False)
        self.assertTrue(acquired)
        try:
            res = self.processor.lookup("sample text", "переведи", lock_timeout=0.05)
            self.assertIn("модель занята", res)
        finally:
            self.processor._infer_lock.release()

    def test_lookup_default_action_fallback(self):
        """EC-02: Подстановка default_action при пустой устной инструкции."""
        with patch.object(self.backend, "generate", return_value="Переведенный текст") as mock_gen:
            res = self.processor.lookup("Hello world", instruction="", default_action="Переведи на русский язык")
            self.assertEqual(res, "Переведенный текст")
            prompt_used = mock_gen.call_args[1].get("prompt", "")
            self.assertIn("Переведи на русский язык", prompt_used)

    def test_lookup_vram_guard_truncation(self):
        """EC-01 / VRAM Guard: безопасное усечение текста свыше max_selected_chars."""
        huge_text = "x" * 5000
        with patch.object(self.backend, "generate", return_value="Краткий ответ") as mock_gen:
            self.processor.lookup(huge_text, "переведи")
            prompt_used = mock_gen.call_args[1].get("prompt", "")
            self.assertNotIn("x" * 3001, prompt_used)


class TestFloatingCardGeometry(unittest.TestCase):
    """Тестирование математики позиционирования карточки (D-02, Фаза 2)."""

    def test_calculate_card_coordinates_normal(self):
        """Нормальное размещение: справа снизу от курсора с отступом 16px."""
        work_area = (0, 0, 1920, 1080)
        x, y = calculate_card_coordinates(cursor_x=500, cursor_y=400, card_w=460, card_h=200, work_area=work_area, margin=16)
        self.assertEqual(x, 516)
        self.assertEqual(y, 416)

    def test_calculate_card_coordinates_right_boundary(self):
        """Зеркалирование влево при вылете за правый край рабочей области (D-02)."""
        work_area = (0, 0, 1920, 1080)
        x, y = calculate_card_coordinates(cursor_x=1800, cursor_y=400, card_w=460, card_h=200, work_area=work_area, margin=16)
        self.assertEqual(x, 1324)
        self.assertEqual(y, 416)

    def test_calculate_card_coordinates_bottom_boundary(self):
        """Зеркалирование вверх при вылете за нижний край рабочей области (D-02)."""
        work_area = (0, 0, 1920, 1080)
        x, y = calculate_card_coordinates(cursor_x=500, cursor_y=1000, card_w=460, card_h=200, work_area=work_area, margin=16)
        self.assertEqual(x, 516)
        self.assertEqual(y, 784)

    def test_calculate_card_coordinates_negative_coords(self):
        """Вторичный монитор с отрицательными координатами X/Y (D-02)."""
        work_area = (-1920, 0, 0, 1080)
        x, y = calculate_card_coordinates(cursor_x=-1000, cursor_y=300, card_w=460, card_h=200, work_area=work_area, margin=16)
        self.assertEqual(x, -984)
        self.assertEqual(y, 316)

        x_edge, _ = calculate_card_coordinates(cursor_x=-100, cursor_y=300, card_w=460, card_h=200, work_area=work_area, margin=16)
        self.assertLessEqual(x_edge + 460, 0 - 16)
        self.assertGreaterEqual(x_edge, -1920 + 16)


class TestFloatingCardWindowLifecycle(unittest.TestCase):
    """Тестирование жизненного цикла виджета, таймеров и возврата буфера (D-01, D-03, D-04, D-07)."""

    def setUp(self):
        self.mock_master = MagicMock()
        self.config = {
            "card_width": 460,
            "loader_height": 96,
            "card_max_height": 420,
            "auto_dismiss_sec": 45,
        }
        self.card = FloatingCardWindow(self.mock_master, self.config)

    def test_is_alive_states(self):
        """D-01: is_alive() возвращает True только если окно существует и не помечено уничтоженным."""
        self.assertFalse(self.card.is_alive())
        mock_win = MagicMock()
        mock_win.winfo_exists.return_value = True
        self.card.window = mock_win
        self.assertTrue(self.card.is_alive())
        self.card.is_destroyed = True
        self.assertFalse(self.card.is_alive())

    def test_session_id_discard_guard(self):
        """D-01: Discard Guard отбрасывает колбэк при несовпадении session_id."""
        self.card.current_session_id = 42
        mock_win = MagicMock()
        mock_win.winfo_exists.return_value = True
        self.card.window = mock_win

        self.card.show_content(session_id=41, badge_text="[LOOKUP]", content="Устаревший ответ")
        self.assertNotEqual(self.card.current_content, "Устаревший ответ")

    def test_re_anchor_adjusts_geometry(self):
        """D-03: re_anchor пересчитывает координаты при переходе от лоадера (96px) к контенту (380px)."""
        mock_win = MagicMock()
        mock_win.winfo_exists.return_value = True
        self.card.window = mock_win
        self.card.cursor_pos = (500, 950)
        self.card.work_area = (0, 0, 1920, 1080)

        self.card.re_anchor(460, 380)
        mock_win.geometry.assert_called_with("460x380+516+554")

    def test_copy_to_clipboard_sets_flag_and_timer(self):
        """D-04, D-07: Копирование устанавливает result_copied=True и регистрирует after_cancel таймер."""
        self.card.current_content = "Текст для копирования"
        self.mock_master.after.return_value = "timer_copy_123"

        with patch("pyperclip.copy") as mock_copy:
            self.card.copy_to_clipboard()
            mock_copy.assert_called_with("Текст для копирования")
            self.assertTrue(self.card.result_copied)
            self.assertEqual(self.card._copy_timer_id, "timer_copy_123")
            self.mock_master.after.assert_called()

    def test_timer_cancellation_on_dismiss(self):
        """D-07: При dismiss() отменяются активные таймеры after_cancel."""
        self.card._copy_timer_id = "timer_copy_123"
        self.card._dismiss_timer_id = "timer_dismiss_456"
        mock_win = MagicMock()
        mock_win.winfo_exists.return_value = True
        self.card.window = mock_win

        self.card.dismiss(restore_clipboard=False)
        self.mock_master.after_cancel.assert_any_call("timer_copy_123")
        self.mock_master.after_cancel.assert_any_call("timer_dismiss_456")
        self.assertIsNone(self.card._copy_timer_id)
        self.assertIsNone(self.card._dismiss_timer_id)
        self.assertTrue(self.card.is_destroyed)

    def test_clipboard_restoration_on_dismiss_without_copy(self):
        """D-04: При закрытии карточки без копирования исходный буфер пользователя восстанавливается."""
        mock_context = MagicMock()
        mock_context.result_copied = False
        mock_context.original_clipboard = "Исходный текст пользователя"
        mock_context.is_non_text_clipboard = False
        self.card.context = mock_context
        self.card.result_copied = False

        with patch("pyperclip.copy") as mock_copy:
            self.card.dismiss(restore_clipboard=True)
            mock_copy.assert_called_with("Исходный текст пользователя")

    def test_clipboard_not_restored_if_copied(self):
        """D-04: Если пользователь нажал 'Копировать', исходный буфер НЕ восстанавливается поверх."""
        mock_context = MagicMock()
        mock_context.original_clipboard = "Исходный текст"
        mock_context.is_non_text_clipboard = False
        self.card.context = mock_context
        self.card.result_copied = True

        with patch("pyperclip.copy") as mock_copy:
            self.card.dismiss(restore_clipboard=True)
            mock_copy.assert_not_called()

    def test_drag_and_drop_repositions_window(self):
        """Drag & Drop: _on_drag_start вычисляет смещение, _on_drag_motion обновляет geometry."""
        mock_win = MagicMock()
        mock_win.winfo_exists.return_value = True
        mock_win.winfo_x.return_value = 100
        mock_win.winfo_y.return_value = 200
        self.card.window = mock_win

        start_event = MagicMock(x_root=150, y_root=260)
        self.card._on_drag_start(start_event)
        self.assertEqual(self.card._drag_offset_x, 50)
        self.assertEqual(self.card._drag_offset_y, 60)

        move_event = MagicMock(x_root=300, y_root=400)
        self.card._on_drag_motion(move_event)
        mock_win.geometry.assert_called_with("+250+340")


class TestAILookupCoordinator(unittest.TestCase):
    """Тестирование системной координации в whisper-dictate.py (D-02, D-06, Dashboard)."""

    def test_dictation_mode_has_ai_lookup(self):
        """D-06: Enum DictationMode содержит значение AI_LOOKUP."""
        self.assertIsNotNone(DictationMode)
        self.assertTrue(hasattr(DictationMode, "AI_LOOKUP"))
        self.assertEqual(DictationMode.AI_LOOKUP.value, "ai_lookup")

    def test_ai_lookup_context_dataclass(self):
        """Проверка полей AILookupContext."""
        self.assertIsNotNone(AILookupContext)
        ctx = AILookupContext(
            session_id=1,
            selected_text="тест",
            target_hwnd=123,
            cursor_x=100,
            cursor_y=200,
            work_area=(0, 0, 1920, 1080),
            created_at=time.time(),
            original_clipboard="исходный",
            is_non_text_clipboard=False
        )
        self.assertEqual(ctx.session_id, 1)
        self.assertEqual(ctx.work_area, (0, 0, 1920, 1080))
        self.assertFalse(ctx.result_copied)
        self.assertEqual(ctx.mode, DictationMode.AI_LOOKUP)

    def test_can_activate_mode_gate(self):
        """D-06: can_activate_mode разрешает запуск только в состоянии IDLE."""
        self.assertIsNotNone(can_activate_mode)
        with patch.object(whisper_dictate, "_current_mode", DictationMode.IDLE), \
             patch.object(whisper_dictate, "recording", False), \
             patch.object(whisper_dictate, "_is_draining", False), \
             patch.object(whisper_dictate, "_is_transcribing", False):
            self.assertTrue(can_activate_mode(DictationMode.AI_LOOKUP))

        with patch.object(whisper_dictate, "recording", True):
            self.assertFalse(can_activate_mode(DictationMode.AI_LOOKUP))

        with patch.object(whisper_dictate, "_current_mode", DictationMode.VOICE_EDIT):
            self.assertFalse(can_activate_mode(DictationMode.AI_LOOKUP))

    def test_get_cursor_and_work_area(self):
        """D-02: get_cursor_and_work_area возвращает координаты курсора и границы rcWork."""
        self.assertIsNotNone(get_cursor_and_work_area)
        cursor_pos, work_area = get_cursor_and_work_area()
        self.assertEqual(len(cursor_pos), 2)
        self.assertEqual(len(work_area), 4)
        self.assertLess(work_area[0], work_area[2])
        self.assertLess(work_area[1], work_area[3])

    def test_recent_logs_parses_ai_lookup(self):
        """Парсинг строк логов [AI-LOOKUP] в get_recent_logs для Dashboard."""
        self.assertIsNotNone(get_recent_logs)
        sample_log = "[2026-11-04 22:00:00] [AI-LOOKUP] 'error text' + 'объясни' -> 'Это ошибка типа'\n"
        with patch("os.path.exists", return_value=True), \
             patch("builtins.open", unittest.mock.mock_open(read_data=sample_log)):
            entries = get_recent_logs(max_entries=10)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["type"], "lookup")
            self.assertEqual(entries[0]["prompt"], "error text")
            self.assertEqual(entries[0]["text"], "Это ошибка типа")

    def test_today_stats_includes_ai_lookup(self):
        """Интеграция операций [AI-LOOKUP] в статистику дня get_today_stats."""
        self.assertIsNotNone(get_today_stats)
        today_str = time.strftime("%Y-%m-%d")
        sample_logs = (
            f"[{today_str} 10:00:00] (5.0s) Привет мир\n"
            f"[{today_str} 10:05:00] [VOICE-EDIT] 'исх' + 'инстр' -> 'нов'\n"
            f"[{today_str} 10:10:00] [AI-LOOKUP] 'текст' + 'переведи' -> 'результат'\n"
        )
        with patch("os.path.exists", return_value=True), \
             patch("builtins.open", unittest.mock.mock_open(read_data=sample_logs)):
            dict_count, edit_count, total_seconds = get_today_stats()
            self.assertEqual(dict_count, 1)
            self.assertEqual(edit_count, 2)
            self.assertGreater(total_seconds, 70.0)


if __name__ == "__main__":
    unittest.main()
