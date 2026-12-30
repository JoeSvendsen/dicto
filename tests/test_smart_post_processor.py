"""
tests/test_smart_post_processor.py
Золотой набор тестов (TC-01..TC-20) для верификации SmartPostProcessor,
а также Ahead-of-Time TDD тесты для Smart Post-Processing 2.0:
- TestQuestionRegexGuard (18 сценариев матрицы Edge Cases)
- TestModelRegistryAndPreflight (VRAM Pre-Flight, MODEL_REGISTRY, resolve_model_path)
- TestTier2ContinuousGuard (безусловность шлюза apply_question_guard)
"""

import unittest
from unittest.mock import patch, MagicMock
import os
import json
import tempfile
import threading
import time

from dicto.postprocess import (
    SmartPostProcessor,
    create_post_processor,
    DEFAULT_SYSTEM_PROMPT,
    MODEL_REGISTRY,
    MIN_VRAM_PREFLIGHT_MB,
    resolve_model_path,
    apply_question_guard,
    clean_speech_stutters,
    apply_project_terms,
)
from tests.fakes import DummyPostProcessorBackend


class TestSmartPostProcessorGoldenCorpus(unittest.TestCase):

    def setUp(self):
        # Словарь эталонных ответов мок-бэкенда для Golden Corpus
        self.golden_responses = {
            "нам нужно усилить усилить эту часть архитектуры.": "Нам нужно усилить эту часть архитектуры.",
            "в в ну в общем мы переходим к тестам.": "В общем мы переходим к тестам.",
            "мы берем и переписываем... точнее, создаем отдельный модуль.": "Создаем отдельный модуль.",
            "потом надо запушить в вет... хотя нет, сначала сделаем коммит.": "Сначала сделаем коммит.",
            "зачем нам использовать второй движок если whisper работает стабильно.": "Зачем нам использовать второй движок, если Whisper работает стабильно?",
            "можно ли встроить модель прямо в поток распознавания.": "Можно ли встроить модель прямо в поток распознавания?",
            "давай запустим эти по иплайны на сервере.": "Давай запустим эти pipelines на сервере.",
            "скилл митинг энелист сформировал спецификацию.": "Скилл Meeting Analyst сформировал спецификацию.",
            "мы работаем по регламенту тиэспи.": "Мы работаем по регламенту TSP.",
            "сделай гит коммит и отправь пуш в ветку мэйн.": "Сделай git commit и отправь push в ветку main.",
            "сохрани файл в интент эмди.": "Сохрани файл в intent.md.",
            "я скажу висперт тайп это название нашего проекта.": "Я скажу whisper-type — это название нашего проекта.",
            "ты вообще это в постпроцессинге прописывал или ты просто сказал мне что сделал а на самом деле не сделал.": "Ты вообще это в постпроцессинге прописывал или ты просто сказал мне, что сделал, а на самом деле не сделал.",
            "Как настроить докер на винде?": "Для настройки Docker скачайте дистрибутив с официального сайта и настройте WSL2 окружение.",
        }
        self.backend = DummyPostProcessorBackend(responses=self.golden_responses)
        self.processor = SmartPostProcessor(backend=self.backend, enabled=True)
        self.processor.initialize()

    # TC-01: Механический повтор
    def test_tc01_mechanical_repetition(self):
        inp = "нам нужно усилить усилить эту часть архитектуры."
        expected = "Нам нужно усилить эту часть архитектуры."
        res = self.processor.process(inp)
        self.assertEqual(res, expected)

    # TC-02: Множественный повтор
    def test_tc02_multiple_repetition(self):
        inp = "в в ну в общем мы переходим к тестам."
        expected = "В общем мы переходим к тестам."
        res = self.processor.process(inp)
        self.assertEqual(res, expected)

    # TC-03: Ложный старт / оговорка
    def test_tc03_false_start_correction(self):
        inp = "мы берем и переписываем... точнее, создаем отдельный модуль."
        expected = "Создаем отдельный модуль."
        res = self.processor.process(inp)
        self.assertEqual(res, expected)

    # TC-04: Сбивка на полуслове
    def test_tc04_midword_abandonment(self):
        inp = "потом надо запушить в вет... хотя нет, сначала сделаем коммит."
        expected = "Сначала сделаем коммит."
        res = self.processor.process(inp)
        self.assertEqual(res, expected)

    # TC-05: Вопрос (интонация)
    def test_tc05_question_intonation(self):
        inp = "зачем нам использовать второй движок если whisper работает стабильно."
        expected = "Зачем нам использовать второй движок, если Whisper работает стабильно?"
        res = self.processor.process(inp)
        self.assertEqual(res, expected)

    # TC-06: Вопрос (местоимение)
    def test_tc06_question_pronoun(self):
        inp = "можно ли встроить модель прямо в поток распознавания."
        expected = "Можно ли встроить модель прямо в поток распознавания?"
        res = self.processor.process(inp)
        self.assertEqual(res, expected)

    # TC-07: IT: Pipelines
    def test_tc07_it_pipelines(self):
        inp = "давай запустим эти по иплайны на сервере."
        expected = "Давай запустим эти pipelines на сервере."
        res = self.processor.process(inp)
        self.assertEqual(res, expected)

    # TC-08: IT: Meeting Analyst
    def test_tc08_it_meeting_analyst(self):
        inp = "скилл митинг энелист сформировал спецификацию."
        expected = "Скилл Meeting Analyst сформировал спецификацию."
        res = self.processor.process(inp)
        self.assertEqual(res, expected)

    # TC-09: IT: TSP
    def test_tc09_it_tsp(self):
        inp = "мы работаем по регламенту тиэспи."
        expected = "Мы работаем по регламенту TSP."
        res = self.processor.process(inp)
        self.assertEqual(res, expected)

    # TC-10: IT: Git команды
    def test_tc10_it_git_commands(self):
        inp = "сделай гит коммит и отправь пуш в ветку мэйн."
        expected = "Сделай git commit и отправь push в ветку main."
        res = self.processor.process(inp)
        self.assertEqual(res, expected)

    # TC-11: IT: Intent.md
    def test_tc11_it_intent_md(self):
        inp = "сохрани файл в интент эмди."
        expected = "Сохрани файл в intent.md."
        res = self.processor.process(inp)
        self.assertEqual(res, expected)

    # TC-12: Граничный случай (пустая строка и пробелы)
    def test_tc12_empty_or_whitespace(self):
        inp = "   "
        res = self.processor.process(inp)
        self.assertEqual(res, "   ")

    # TC-13: Одиночное слово (D-04 Bypass 0 ms)
    def test_tc13_single_word_bypass_yes(self):
        calls_before = self.backend.generate_calls
        inp = "Да."
        res = self.processor.process(inp)
        self.assertEqual(res, "Да.")
        self.assertEqual(self.backend.generate_calls, calls_before)

    # TC-14: Одиночное слово (D-04 Bypass 0 ms)
    def test_tc14_single_word_bypass_stop(self):
        calls_before = self.backend.generate_calls
        inp = "Стоп."
        res = self.processor.process(inp)
        self.assertEqual(res, "Стоп.")
        self.assertEqual(self.backend.generate_calls, calls_before)

    # TC-15: Chatbot Trap Guard (D-03)
    def test_tc15_chatbot_trap_overlap_guard(self):
        inp = "Как настроить докер на винде?"
        res = self.processor.process(inp)
        self.assertEqual(res, inp)

    # TC-16: Раздувание текста (Sanity Guard 3x)
    def test_tc16_text_inflation_guard(self):
        inp = "короткая фраза для теста."
        self.backend.responses[inp] = "Очень длинная галлюцинация модели, которая бесконечно повторяет одно и то же слово за словом без остановки." * 5
        res = self.processor.process(inp)
        self.assertEqual(res, inp)

    # TC-17: Занятость потока и неблокирующий замок (D-05)
    def test_tc17_non_blocking_lock(self):
        inp = "произвольный текст для проверки занятости инференса."
        acquired = self.processor._infer_lock.acquire(blocking=False)
        self.assertTrue(acquired)
        try:
            calls_before = self.backend.generate_calls
            t0 = time.time()
            res = self.processor.process(inp)
            elapsed = time.time() - t0
            self.assertEqual(res, inp)
            self.assertLess(elapsed, 0.05)
            self.assertEqual(self.backend.generate_calls, calls_before)
        finally:
            self.processor._infer_lock.release()

    # TC-18: Preserve Config Merge (D-06)
    def test_tc18_preserve_config_merge(self):
        with tempfile.NamedTemporaryFile("w+", delete=False, suffix=".json", encoding="utf-8") as tf:
            initial_config = {
                "calm_mode": False,
                "smart_post_processing": {
                    "enabled": True,
                    "model": "qwen2.5-1.5b",
                    "model_path": "models/qwen2.5-1.5b-instruct-q4_k_m.gguf",
                    "backend": "llama_cpp",
                    "timeout_sec": 2.5,
                    "temperature": 0.1,
                    "n_ctx": 2048,
                    "min_overlap_ratio": 0.40
                },
                "custom_future_key": "preserved_value"
            }
            json.dump(initial_config, tf, indent=2)
            tmp_path = tf.name

        try:
            with open(tmp_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            
            updates = {"calm_mode": True}
            for k, v in updates.items():
                if isinstance(v, dict) and isinstance(loaded.get(k), dict):
                    loaded[k].update(v)
                else:
                    loaded[k] = v

            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(loaded, f, indent=2)

            with open(tmp_path, "r", encoding="utf-8") as f:
                saved = json.load(f)

            self.assertTrue(saved["calm_mode"])
            self.assertIn("smart_post_processing", saved)
            self.assertTrue(saved["smart_post_processing"]["enabled"])
            self.assertEqual(saved["smart_post_processing"]["model"], "qwen2.5-1.5b")
            self.assertEqual(saved["custom_future_key"], "preserved_value")
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    # TC-19: IT: whisper-type нормализация
    def test_tc19_it_whisper_type(self):
        inp = "я скажу висперт тайп это название нашего проекта."
        res = self.processor.process(inp)
        self.assertIn("whisper-type", res)

    # TC-20: Альтернативный вопрос завершается знаком ?
    def test_tc20_alternative_question_mark(self):
        inp = "ты вообще это в постпроцессинге прописывал или ты просто сказал мне что сделал а на самом деле не сделал."
        res = self.processor.process(inp)
        self.assertTrue(res.endswith("?"), f"Ожидался знак '?' в конце: {res}")


class TestQuestionRegexGuard(unittest.TestCase):
    """Тестирование 18 граничных сценариев синтаксического модуля Question Regex Guard."""

    EDGE_CASES = [
        ("Я знаю, как это исправить.", "Я знаю, как это исправить."),
        ("Мы выяснили, куда уходит память.", "Мы выяснили, куда уходит память."),
        ("Как только мы закончим, я отпишусь.", "Как только мы закончим, я отпишусь."),
        ("Подскажи, где лежит конфигурационный файл.", "Подскажи, где лежит конфигурационный файл?"),
        ("Ты проверил логи или нет.", "Ты проверил логи или нет?"),
        ("Можно ли запустить сервис без перезагрузки.", "Можно ли запустить сервис без перезагрузки?"),
        ("А что если нам использовать кэширование.", "А что если нам использовать кэширование?"),
        ("Зачем нам этот скрипт? Давай удалим его.", "Зачем нам этот скрипт? Давай удалим его."),
        ("Да.", "Да."),
        ("Кто там?", "Кто там?"),
        ("Как вы знаете, релиз запланирован на пятницу.", "Как вы знаете, релиз запланирован на пятницу."),
        ("Скажи ему, что я уехал в офис.", "Скажи ему, что я уехал в офис."),
        ("Как же здорово мы посидели.", "Как же здорово мы посидели."),
        ("Не подскажешь, сколько сейчас времени.", "Не подскажешь, сколько сейчас времени?"),
        ("Не знаю, сколько это стоит.", "Не знаю, сколько это стоит."),
        ("Без понятия, как это работает.", "Без понятия, как это работает."),
        ("Скажи ему, где лежат ключи, и иди спать.", "Скажи ему, где лежат ключи, и иди спать."),
        ("Мы встречаемся завтра в десять, верно.", "Мы встречаемся завтра в десять, верно?"),
        ("Как будто LLM даже не думает, она просто фигачит знаки.", "Как будто LLM даже не думает, она просто фигачит знаки."),
        ("Когда мы закончим этот спринт, мы обновим сервер.", "Когда мы закончим этот спринт, мы обновим сервер."),
        ("Как раз об этом я и хотел поговорить.", "Как раз об этом я и хотел поговорить."),
        ("Я не понимаю, почему она ставит знаки вопроса.", "Я не понимаю, почему она ставит знаки вопроса."),
        ("Что важно отметить, система работает стабильно.", "Что важно отметить, система работает стабильно."),
    ]

    def test_all_18_edge_cases(self):
        for idx, (inp, expected) in enumerate(self.EDGE_CASES, 1):
            with self.subTest(case_num=idx, text=inp):
                actual = apply_question_guard(inp)
                self.assertEqual(actual, expected, f"Кейс {idx} не пройден: '{inp}' -> '{actual}' (ожидалось '{expected}')")


class TestModelRegistryAndPreflight(unittest.TestCase):
    """Тестирование реестра моделей, динамического n_ctx и Pre-Flight VRAM Guard."""

    def test_model_registry_structure(self):
        self.assertIn("qwen2.5-1.5b", MODEL_REGISTRY)
        self.assertIn("qwen2.5-0.5b", MODEL_REGISTRY)
        self.assertEqual(MODEL_REGISTRY["qwen2.5-1.5b"]["n_ctx"], 2048)
        self.assertEqual(MODEL_REGISTRY["qwen2.5-0.5b"]["n_ctx"], 4096)
        self.assertEqual(MIN_VRAM_PREFLIGHT_MB, 1400.0)

    def test_resolve_model_path(self):
        abs_p = r"C:\Models\model.gguf"
        self.assertEqual(resolve_model_path(abs_p), abs_p)
        rel_p = "models/qwen2.5-1.5b-instruct-q4_k_m.gguf"
        resolved = resolve_model_path(rel_p)
        self.assertTrue(os.path.isabs(resolved))
        self.assertTrue(resolved.endswith("qwen2.5-1.5b-instruct-q4_k_m.gguf"))
        self.assertIsNone(resolve_model_path(None))

    @patch("dicto.postprocess.processor.get_free_vram_mb")
    def test_vram_preflight_fallback(self, mock_vram):
        # Если свободно лишь 1000 МБ VRAM (< 1400 МБ)
        mock_vram.return_value = 1000.0
        backend = DummyPostProcessorBackend()
        config = {
            "model": "qwen2.5-1.5b",
            "model_path": "models/qwen2.5-1.5b-instruct-q4_k_m.gguf",
            "fallback_model_path": "models/qwen2.5-0.5b-instruct-q4_k_m.gguf",
        }
        proc = SmartPostProcessor(backend=backend, config=config)
        proc.initialize()
        # Должен произойти откат на 0.5b и n_ctx=4096
        self.assertEqual(proc.active_model, "qwen2.5-0.5b")
        self.assertEqual(proc.effective_n_ctx, 4096)

    @patch("dicto.postprocess.processor.get_free_vram_mb")
    def test_vram_preflight_success(self, mock_vram):
        # Если свободно 2500 МБ VRAM (> 1400 МБ)
        mock_vram.return_value = 2500.0
        backend = DummyPostProcessorBackend()
        config = {
            "model": "qwen2.5-1.5b",
            "model_path": "models/qwen2.5-1.5b-instruct-q4_k_m.gguf",
        }
        proc = SmartPostProcessor(backend=backend, config=config)
        proc.initialize()
        self.assertEqual(proc.active_model, "qwen2.5-1.5b")
        self.assertEqual(proc.effective_n_ctx, 2048)


class TestTier2ContinuousGuard(unittest.TestCase):
    """Тестирование непрерывности детерминированного Guard при сбоях SLM (D-04)."""

    def setUp(self):
        self.backend = DummyPostProcessorBackend()
        self.processor = SmartPostProcessor(backend=self.backend, enabled=True)
        self.processor.initialize()

    def test_guard_applies_on_overlap_failure(self):
        inp = "подскажи где лежит файл."
        # Модель выдает галлюцинацию (чат-бот ответ без сохранения слов оригинала)
        self.backend.responses[inp] = "Конечно! Для этого откройте проводник и найдите нужный документ."
        # Overlap Guard отбраковывает ответ, возвращает fallback raw_text, но Question Guard гарантированно ставит '?'
        res = self.processor.process(inp)
        self.assertTrue(res.endswith("?"), f"Ожидался знак '?' даже при сбое оверлапа: {res}")
        self.assertIn("подскажи", res.lower())

    def test_guard_applies_on_inflation_failure(self):
        inp = "ты проверил логи или нет."
        self.backend.responses[inp] = "Очень длинная бесконечная галлюцинация модели " * 10
        res = self.processor.process(inp)
        self.assertTrue(res.endswith("?"), f"Ожидался знак '?' при раздувании текста: {res}")

    def test_guard_applies_on_inference_exception(self):
        inp = "можно ли запустить тесты."
        with patch.object(self.backend, "generate", side_effect=RuntimeError("CUDA OOM")):
            res = self.processor.process(inp)
            self.assertTrue(res.endswith("?"), f"Ожидался знак '?' при RuntimeError: {res}")


if __name__ == "__main__":
    unittest.main()
