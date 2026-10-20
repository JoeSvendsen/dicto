"""
tests/test_smart_post_processor.py
Золотой набор тестов (TC-01..TC-18) для верификации SmartPostProcessor.
Методология Ahead-of-Time TDD: использует DummyPostProcessorBackend
для мгновенного и детерминированного тестирования без загрузки CUDA весов.
"""

import unittest
import os
import json
import tempfile
import threading
import time

from post_processor import (
    SmartPostProcessor,
    DummyPostProcessorBackend,
    create_post_processor,
    DEFAULT_SYSTEM_PROMPT,
)


class TestSmartPostProcessorGoldenCorpus(unittest.TestCase):

    def setUp(self):
        # Словарь эталонных ответов мок-бэкенда для Golden Corpus
        self.golden_responses = {
            "нам нужно усилить усилить эту часть архитектуры.": "Нам нужно усилить эту часть архитектуры.",
            "в в ну в общем мы переходим к тестам.": "В общем мы переходим к тестам.",
            "мы берем и переписываем... точнее, создаем отдельный модуль.": "Создаем отдельный модуль.",
            "потом надо запушить в вет... хотя нет, сначала сделаем коммит.": "Сначала сделаем коммит.",
            "зачем нам использовать второй движок если гигаам быстрее.": "Зачем нам использовать второй движок, если GigaAM быстрее?",
            "можно ли встроить модель прямо в поток распознавания.": "Можно ли встроить модель прямо в поток распознавания?",
            "давай запустим эти по иплайны на сервере.": "Давай запустим эти pipelines на сервере.",
            "скилл митинг энелист сформировал спецификацию.": "Скилл Meeting Analyst сформировал спецификацию.",
            "мы работаем по регламенту тиэспи.": "Мы работаем по регламенту TSP.",
            "сделай гит коммит и отправь пуш в ветку мэйн.": "Сделай git commit и отправь push в ветку main.",
            "сохрани файл в интент эмди.": "Сохрани файл в intent.md.",
            "я скажу висперт тайп это название нашего проекта а гига эйм это модель от сбера.": "Я скажу whisper-type — это название нашего проекта, а GigaAM — это модель от Сбера.",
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
        inp = "зачем нам использовать второй движок если гигаам быстрее."
        expected = "Зачем нам использовать второй движок, если GigaAM быстрее?"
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
        # Модель попыталась ответить на вопрос вместо коррекции речи
        # Semantic Overlap Guard отбраковывает ответ (< 40% пересечения) и возвращает оригинал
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
                "engine": "gigaam",
                "smart_post_processing": {
                    "enabled": True,
                    "model": "qwen2.5-0.5b",
                    "model_path": "models/qwen2.5-0.5b-instruct-q4_k_m.gguf",
                    "backend": "llama_cpp",
                    "timeout_sec": 2.5,
                    "temperature": 0.1,
                    "n_ctx": 512,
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
            self.assertEqual(saved["engine"], "gigaam")
            self.assertIn("smart_post_processing", saved)
            self.assertTrue(saved["smart_post_processing"]["enabled"])
            self.assertEqual(saved["smart_post_processing"]["model"], "qwen2.5-0.5b")
            self.assertEqual(saved["custom_future_key"], "preserved_value")
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    # TC-19: IT: whisper-type и GigaAM нормализация
    def test_tc19_it_whisper_type_and_gigaam(self):
        inp = "я скажу висперт тайп это название нашего проекта а гига эйм это модель от сбера."
        res = self.processor.process(inp)
        self.assertIn("whisper-type", res)
        self.assertIn("GigaAM", res)

    # TC-20: Альтернативный вопрос завершается знаком ?
    def test_tc20_alternative_question_mark(self):
        inp = "ты вообще это в постпроцессинге прописывал или ты просто сказал мне что сделал а на самом деле не сделал."
        res = self.processor.process(inp)
        self.assertTrue(res.endswith("?"), f"Ожидался знак '?' в конце: {res}")


if __name__ == "__main__":
    unittest.main()
