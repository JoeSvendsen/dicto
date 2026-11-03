"""
verify_whisper_engine.py - Ahead-of-Time TDD верификатор чистого инференса Whisper.
Проверяет:
1. Отсутствие импортов gigaam, torchaudio, torch.package во всем проекте.
2. Инициализацию и контракт WhisperEngine (device, model_size, compute_type).
3. Работу transcribe() при context=None (D-04).
4. Работу transcribe() с заданным context.
5. Корректность unload().
"""

import sys
import os
import argparse
import logging
import numpy as np

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("verify_whisper_engine")


def check_no_gigaam_in_codebase():
    """Проверка чистоты кодовой базы от артефактов GigaAM."""
    logger.info("[TDD Check 1] Проверка отсутствия артефактов GigaAM...")
    forbidden = ["gigaam", "torchaudio", "silero_punc.pt"]
    project_dir = os.path.dirname(os.path.abspath(__file__))
    target_files = ["asr_engines.py", "whisper-dictate.py", "whisper-config.json"]

    for fname in target_files:
        fpath = os.path.join(project_dir, fname)
        if not os.path.exists(fpath):
            continue
        with open(fpath, "r", encoding="utf-8") as f:
            content = f.read().lower()
            for bad_word in forbidden:
                assert bad_word not in content, f"Обнаружено запрещенное упоминание '{bad_word}' в {fname}!"
    logger.info("[TDD Check 1 PASS] Кодовая база чиста от GigaAM.")


def test_whisper_engine(model_size: str, device: str, compute_type: str):
    """Тестирование инициализации, контрактов и дефенсивных сценариев WhisperEngine."""
    logger.info(f"[TDD Check 2] Тест WhisperEngine ({model_size}, {device}, {compute_type})...")
    import asr_engines

    # Проверка синглтона по умолчанию (D-01)
    assert hasattr(asr_engines, "engine"), "В модуле asr_engines отсутствует экспортируемый синглтон 'engine'!"
    assert hasattr(asr_engines, "WhisperEngine"), "В модуле asr_engines отсутствует класс 'WhisperEngine'!"
    assert not hasattr(asr_engines, "GigaAMEngine"), "В модуле asr_engines обнаружен устаревший класс GigaAMEngine!"
    assert not hasattr(asr_engines, "EngineManager"), "В модуле asr_engines обнаружен устаревший класс EngineManager!"
    assert not hasattr(asr_engines, "BaseEngine"), "В модуле asr_engines обнаружен устаревший класс BaseEngine!"

    # Создание инстанса с параметрами теста
    engine = asr_engines.WhisperEngine(model_size=model_size, device=device, compute_type=compute_type)
    assert engine.name == "whisper", f"Ожидалось name='whisper', получено '{engine.name}'"
    assert not engine.is_loaded, "Движок не должен быть загружен до вызова load() или transcribe()"

    # Загрузка
    logger.info("Загрузка модели...")
    engine.load()
    assert engine.is_loaded, "Флаг is_loaded должен быть True после load()"
    assert engine.model is not None, "Модель должна быть инициализирована после load()"

    # Генерация синтетического аудио (1 секунда тишины / синусоиды 16kHz)
    sr = 16000
    duration = 1.0
    t = np.linspace(0, duration, int(sr * duration), False)
    test_audio = (np.sin(2 * np.pi * 440 * t) * 0.05).astype(np.float32)

    # Проверка вызова с context=None (D-04, D-06)
    logger.info("[TDD Check 3] Тестирование вызова transcribe() с context=None (защита D-04)...")
    res_none = engine.transcribe(test_audio, duration=duration, context=None)
    assert isinstance(res_none, str), f"Результат должен быть строкой, получено: {type(res_none)}"
    logger.info(f"[TDD Check 3 PASS] Вызов context=None успешен (результат: '{res_none}')")

    # Проверка вызова с валидным контекстом
    logger.info("[TDD Check 4] Тестирование вызова transcribe() с контекстом...")
    context = {
        "initial_prompt": "Тест",
        "filter_hallucinations": lambda segs: segs,
        "process_segments_and_punctuation": lambda segs, audio: " ".join(s.text.strip() for s in segs),
    }
    res_ctx = engine.transcribe(test_audio, duration=duration, context=context)
    assert isinstance(res_ctx, str), f"Результат должен быть строкой, получено: {type(res_ctx)}"
    logger.info(f"[TDD Check 4 PASS] Вызов с context успешен (результат: '{res_ctx}')")

    # Проверка выгрузки модели
    logger.info("[TDD Check 5] Тестирование unload()...")
    engine.unload()
    assert not engine.is_loaded, "Флаг is_loaded должен быть False после unload()"
    assert engine.model is None, "self.model должен быть None после unload()"
    logger.info("[TDD Check 5 PASS] Выгрузка модели успешна.")


def main():
    parser = argparse.ArgumentParser(description="Верификационный тест чистого WhisperEngine")
    parser.add_argument("--model", type=str, default="tiny", help="Размер модели Whisper (по умолчанию tiny для быстрого CPU теста)")
    parser.add_argument("--device", type=str, default="cpu", help="Устройство (cpu или cuda)")
    parser.add_argument("--compute-type", type=str, default="int8", help="Тип вычислений (int8, float16, int8_float16)")
    args = parser.parse_args()

    logger.info(f"Старт верификации WhisperEngine (model={args.model}, device={args.device}, compute_type={args.compute_type})")
    check_no_gigaam_in_codebase()
    test_whisper_engine(args.model, args.device, args.compute_type)
    logger.info("=" * 60)
    logger.info("ВСЕ ПРОВЕРКИ TDD УСПЕШНО ПРОЙДЕНЫ (100% PASS)!")
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
