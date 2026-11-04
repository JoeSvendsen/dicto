"""
tests/test_voice_edit.py
Ahead-of-Time TDD тест-сьют для Voice Edit Mode (Ctrl+Alt+F).
Проверяет требования дельт D-01..D-06:
- TestVoiceEditSLM: санитизация, Markdown-блоки, синхронизация \\n, лимиты токенов, замки инференса;
- TestVoiceEditCoordinator: Enum DictationMode, безопасный буфер, Focus Guard, защита от инъекций.
"""

import unittest
from unittest.mock import patch, MagicMock
import importlib
import time

from post_processor import (
    SmartPostProcessor,
    DummyPostProcessorBackend,
    TRANSFORMATION_SYSTEM_PROMPT,
    sanitize_transformation_response,
)

# Безопасный импорт whisper-dictate (модуль с дефисом в имени)
whisper_dictate = importlib.import_module("whisper-dictate")
DictationMode = getattr(whisper_dictate, "DictationMode", None)
VoiceEditContext = getattr(whisper_dictate, "VoiceEditContext", None)
safe_clipboard_copy = getattr(whisper_dictate, "safe_clipboard_copy", None)
safe_clipboard_paste = getattr(whisper_dictate, "safe_clipboard_paste", None)
is_text_in_clipboard = getattr(whisper_dictate, "is_text_in_clipboard", None)
capture_selected_text = getattr(whisper_dictate, "capture_selected_text", None)
paste_transformed_text = getattr(whisper_dictate, "paste_transformed_text", None)


class TestVoiceEditSLM(unittest.TestCase):
    """Тестирование ядра SLM-трансформации и санитизации в post_processor.py."""

    def setUp(self):
        self.backend = DummyPostProcessorBackend()
        self.processor = SmartPostProcessor(
            backend=self.backend,
            enabled=True,
            config={
                "voice_edit": {
                    "max_tokens": 1200,
                    "max_selected_chars": 3500,
                }
            }
        )
        self.processor.initialize()

    def test_transformation_system_prompt_rules(self):
        """Проверка строгих правил в TRANSFORMATION_SYSTEM_PROMPT."""
        prompt = TRANSFORMATION_SYSTEM_PROMPT
        self.assertIn("ТОЛЬКО итоговый трансформированный текст", prompt)
        self.assertIn("КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО добавлять мета-фразы", prompt)
        self.assertIn("Не оборачивай результат в тройные кавычки", prompt)

    def test_sanitize_removes_paired_markdown_fences(self):
        """Срезание внешних тройных кавычек ```lang ... ``` если в оригинале их не было."""
        original = "def add(a, b):\n    return a + b"
        response = "```python\ndef add(a: int, b: int) -> int:\n    return a + b\n```"
        sanitized = sanitize_transformation_response(response, original)
        self.assertFalse(sanitized.startswith("```"))
        self.assertFalse(sanitized.endswith("```"))
        self.assertIn("def add(a: int, b: int) -> int:", sanitized)

    def test_sanitize_preserves_original_fences(self):
        """Сохранение кавычек ``` если исходный текст содержал Markdown-блок."""
        original = "```python\ndef foo(): pass\n```"
        response = "```python\ndef foo() -> None: pass\n```"
        sanitized = sanitize_transformation_response(response, original)
        self.assertTrue(sanitized.startswith("```python"))
        self.assertTrue(sanitized.endswith("```"))

    def test_sanitize_newline_synchronization(self):
        """Синхронизация завершающих переводов строк."""
        # 1. Оригинал БЕЗ переноса строки -> результат БЕЗ переноса
        orig_inline = "hello world"
        resp_inline = "hello universe\n"
        self.assertEqual(sanitize_transformation_response(resp_inline, orig_inline), "hello universe")

        # 2. Оригинал С переносом строки -> результат С переносом
        orig_multiline = "line1\nline2\n"
        resp_multiline = "line1\nline2 modified"
        self.assertTrue(sanitize_transformation_response(resp_multiline, orig_multiline).endswith("\n"))

    def test_sanitize_removes_conversational_prefixes(self):
        """Удаление паразитных разговорных преамбул чат-бота."""
        original = "some text"
        self.assertEqual(sanitize_transformation_response("Вот исправленный вариант: some clean text", original), "some clean text")
        self.assertEqual(sanitize_transformation_response("Конечно! Результат: new text", original), "new text")
        self.assertEqual(sanitize_transformation_response("Here is the result: new text", original), "new text")

    def test_calculate_transform_max_tokens_uses_voice_edit_limit(self):
        """Расчет токенов использует voice_edit_max_tokens (1200), а не 256."""
        sel_text = "слово " * 100  # 100 слов
        inst = "сделай это более официально"  # 4 слова
        max_tokens = self.processor.calculate_transform_max_tokens(sel_text, inst)
        # 100 * 1.5 + 4 * 2.0 + 128 = 150 + 8 + 128 = 286
        self.assertEqual(max_tokens, 286)
        self.assertLessEqual(max_tokens, self.processor.voice_edit_max_tokens)

    def test_transform_truncates_at_3500_chars(self):
        """Защита от VRAM OOM: усечение текста свыше 3500 символов."""
        long_text = "a" * 5000
        inst = "переведи"
        with patch.object(self.backend, "generate", return_value="ok") as mock_gen:
            self.processor.transform(long_text, inst)
            prompt_arg = mock_gen.call_args[1].get("prompt", "") if "prompt" in mock_gen.call_args[1] else (mock_gen.call_args[0][0] if mock_gen.call_args[0] else "")
            self.assertIn("a" * 3500, prompt_arg)
            self.assertNotIn("a" * 3501, prompt_arg)

    def test_transform_infer_lock_busy_fallback(self):
        """Мгновенный откат к исходному тексту, если замок инференса занят."""
        original = "original text"
        # Захватываем замок другим потоком
        acquired = self.processor._infer_lock.acquire(blocking=False)
        self.assertTrue(acquired)
        try:
            res = self.processor.transform(original, "измени стиль")
            self.assertEqual(res, original)
        finally:
            self.processor._infer_lock.release()

    def test_transform_backend_exception_fallback(self):
        """Откат к исходному тексту при исключении генератора."""
        original = "original text"
        with patch.object(self.backend, "generate", side_effect=RuntimeError("CUDA OOM")):
            res = self.processor.transform(original, "измени стиль")
            self.assertEqual(res, original)

    def test_transform_empty_or_whitespace_input(self):
        """Возврат оригинала без инференса при пустом выделении или инструкции."""
        self.assertEqual(self.processor.transform("", "инструкция"), "")
        self.assertEqual(self.processor.transform("текст", ""), "текст")
        self.assertEqual(self.processor.transform("   ", "инструкция"), "   ")


class TestVoiceEditCoordinator(unittest.TestCase):
    """Тестирование Win32 Guards, безопасного буфера и координации в whisper-dictate.py."""

    def test_dictation_mode_enum_values(self):
        """Валидация значений перечисления DictationMode."""
        self.assertIsNotNone(DictationMode, "DictationMode должен быть экспортирован из whisper-dictate.py")
        self.assertEqual(DictationMode.IDLE.value, "idle")
        self.assertEqual(DictationMode.DICTATION.value, "dictation")
        self.assertEqual(DictationMode.VOICE_EDIT.value, "voice_edit")

    def test_voice_edit_context_dataclass(self):
        """Проверка структуры и полей VoiceEditContext."""
        self.assertIsNotNone(VoiceEditContext)
        ctx = VoiceEditContext(
            selected_text="text",
            target_hwnd=12345,
            original_clipboard="clip",
            is_non_text_clipboard=False,
            created_at=time.time(),
            mode=DictationMode.VOICE_EDIT
        )
        self.assertEqual(ctx.selected_text, "text")
        self.assertEqual(ctx.target_hwnd, 12345)
        self.assertEqual(ctx.mode, DictationMode.VOICE_EDIT)

    def test_safe_clipboard_copy_retry_success(self):
        """Успешный retry safe_clipboard_copy при временной блокировке."""
        self.assertIsNotNone(safe_clipboard_copy)
        with patch("pyperclip.copy", side_effect=[Exception("Locked"), Exception("Locked"), None]) as mock_copy:
            res = safe_clipboard_copy("test", retries=3, initial_delay=0.001)
            self.assertTrue(res)
            self.assertEqual(mock_copy.call_count, 3)

    def test_safe_clipboard_copy_all_fail(self):
        """safe_clipboard_copy возвращает False при исчерпании retry."""
        self.assertIsNotNone(safe_clipboard_copy)
        with patch("pyperclip.copy", side_effect=Exception("Perm Error")):
            res = safe_clipboard_copy("test", retries=2, initial_delay=0.001)
            self.assertFalse(res)

    def test_safe_clipboard_paste_retry_success(self):
        """Успешный retry safe_clipboard_paste."""
        self.assertIsNotNone(safe_clipboard_paste)
        with patch("pyperclip.paste", side_effect=[Exception("Locked"), "pasted_text"]):
            res = safe_clipboard_paste(retries=2, initial_delay=0.001)
            self.assertEqual(res, "pasted_text")

    def test_focus_guard_inhibits_ctrl_v_on_lost_window(self):
        """Focus Guard: отмена Ctrl+V и звуковой сигнал 250 Гц при смене окна."""
        self.assertIsNotNone(paste_transformed_text)
        with patch.object(whisper_dictate, "win32gui") as mock_win32gui, \
             patch("keyboard.send") as mock_send, \
             patch("winsound.Beep") as mock_beep, \
             patch.object(whisper_dictate, "safe_clipboard_copy"):
            mock_win32gui.IsWindow.return_value = True
            mock_win32gui.IsIconic.return_value = False
            # Целевое окно 100, но активное окно сменилось на 200 и не может быть возвращено
            mock_win32gui.GetForegroundWindow.return_value = 200

            ctx = VoiceEditContext(
                selected_text="text",
                target_hwnd=100,
                original_clipboard="old",
                is_non_text_clipboard=False,
                created_at=time.time()
            )
            config = {
                "voice_edit": {
                    "clipboard_restore_delay_ms": 10,
                    "error_beep_frequency_hz": 250,
                    "error_beep_duration_ms": 50,
                }
            }
            res = paste_transformed_text(ctx, "transformed text", config)
            self.assertFalse(res)
            mock_send.assert_not_called()  # Ctrl+V категорически не отправляется
            mock_beep.assert_called_with(250, 50)

    def test_focus_guard_success_when_hwnd_matches(self):
        """Успешная вставка Ctrl+V при подтвержденном совпадении HWND."""
        self.assertIsNotNone(paste_transformed_text)
        with patch.object(whisper_dictate, "win32gui") as mock_win32gui, \
             patch("keyboard.send") as mock_send, \
             patch.object(whisper_dictate, "safe_clipboard_copy") as mock_copy:
            mock_win32gui.IsWindow.return_value = True
            mock_win32gui.IsIconic.return_value = False
            mock_win32gui.GetForegroundWindow.return_value = 100

            ctx = VoiceEditContext(
                selected_text="text",
                target_hwnd=100,
                original_clipboard="old_clip",
                is_non_text_clipboard=False,
                created_at=time.time()
            )
            config = {"voice_edit": {"clipboard_restore_delay_ms": 5}}
            res = paste_transformed_text(ctx, "new text", config)
            self.assertTrue(res)
            mock_send.assert_called_with("ctrl+v")
            # Проверка восстановления старого буфера в блоке finally
            mock_copy.assert_any_call("old_clip")

    def test_non_text_clipboard_preservation(self):
        """Если в буфере был нетекстовый объект (скриншот), старый буфер не затирается строкой."""
        self.assertIsNotNone(paste_transformed_text)
        ctx = VoiceEditContext(
            selected_text="text",
            target_hwnd=100,
            original_clipboard=None,
            is_non_text_clipboard=True,
            created_at=time.time()
        )
        config = {"voice_edit": {"clipboard_restore_delay_ms": 5}}
        with patch.object(whisper_dictate, "win32gui") as mock_gui, \
             patch("keyboard.send"), \
             patch.object(whisper_dictate, "safe_clipboard_copy") as mock_copy:
            mock_gui.IsWindow.return_value = True
            mock_gui.IsIconic.return_value = False
            mock_gui.GetForegroundWindow.return_value = 100

            paste_transformed_text(ctx, "new text", config)
            # В finally НЕ должен вызываться copy(None) или copy("")
            calls = [c[0][0] for c in mock_copy.call_args_list]
            self.assertNotIn(None, calls)
            self.assertEqual(calls, ["new text"])


if __name__ == "__main__":
    unittest.main()
