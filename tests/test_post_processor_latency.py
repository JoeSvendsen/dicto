"""
tests/test_post_processor_latency.py
TDD верификация оптимизации задержки SmartPostProcessor:
- Динамический расчет max_tokens: min(self.max_tokens, max(64, int(words * 3.5) + 40))
- Валидация finish_reason == 'length' с безопасным fallback на raw_text (H-03)
"""

import unittest
from dicto.postprocess import SmartPostProcessor
from tests.fakes import DummyPostProcessorBackend


class TestPostProcessorLatency(unittest.TestCase):

    def setUp(self):
        self.backend = DummyPostProcessorBackend()
        self.processor = SmartPostProcessor(backend=self.backend, enabled=True, max_tokens=2048)
        self.processor.initialize()

    def test_dynamic_max_tokens_calculation(self):
        """
        Проверяет математику dynamic max_tokens:
        min(self.max_tokens, max(64, int(word_count * 3.5) + 40))
        """
        # 1. Метод calculate_max_tokens на граничных значениях
        # 2 слова: 2 * 3.5 = 7; 7 + 40 = 47 -> max(64, 47) = 64
        self.assertEqual(self.processor.calculate_max_tokens(2), 64)

        # 10 слов: 10 * 3.5 = 35; 35 + 40 = 75 -> max(64, 75) = 75
        self.assertEqual(self.processor.calculate_max_tokens(10), 75)

        # 20 слов: 20 * 3.5 = 70; 70 + 40 = 110 -> 110
        self.assertEqual(self.processor.calculate_max_tokens(20), 110)

        # 100 слов: 100 * 3.5 = 350; 350 + 40 = 390 -> 390
        self.assertEqual(self.processor.calculate_max_tokens(100), 390)

        # Сверхдлинный текст: 1000 слов -> 3540 токенов -> ограничение self.max_tokens (2048)
        self.assertEqual(self.processor.calculate_max_tokens(1000), 2048)

        # 2. Интеграционная проверка: передача dynamic max_tokens в бэкенд при process()
        phrase = "раз два три четыре пять шесть семь восемь девять десять"  # 10 слов
        self.backend.responses[phrase] = "Раз два три четыре пять шесть семь восемь девять десять."
        _ = self.processor.process(phrase)

        # Бэкенд должен получить max_tokens = 75
        self.assertEqual(self.backend.last_max_tokens, 75)

    def test_finish_reason_length_fallback(self):
        """
        Проверяет, что при finish_reason == 'length' (усечение вывода моделью)
        постпроцессор отбрасывает обрезанный результат и возвращает оригинальный raw_text (H-03).
        """
        raw_text = "мы обсуждали архитектурное решение для снижения сетевых задержек в распределенном кластере"
        truncated_response = "Мы обсуждали архитектурное решение для снижения сетевых"

        # Настраиваем бэкенд на возврат обрезанного ответа и finish_reason = 'length'
        self.backend.responses[raw_text] = truncated_response
        self.backend.last_finish_reason = "length"

        result = self.processor.process(raw_text)

        # При finish_reason == 'length' результат должен быть исходным raw_text,
        # а не обрезанным кандидатом
        self.assertIn("распределенном кластере", result)
        self.assertEqual(result, raw_text)


if __name__ == "__main__":
    unittest.main()
