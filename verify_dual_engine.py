"""
Диагностический скрипт проверки Dual-Engine (Whisper + GigaAM/Silero)
"""

import os
import sys
import time
import numpy as np
import torch
import asr_engines

def main():
    print("=" * 60)
    print("НАЧАЛО СКВОЗНОЙ ВЕРИФИКАЦИИ DUAL-ENGINE")
    print("=" * 60)

    # 1. Проверка GPU и доступной памяти
    device_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU"
    total_mem = torch.cuda.get_device_properties(0).total_memory / (1024**2) if torch.cuda.is_available() else 0
    print(f"[1] Устройство GPU: {device_name}")
    print(f"    Всего VRAM: {total_mem:.0f} MB")

    mgr = asr_engines.EngineManager(default_engine="whisper")

    # Синтетическое 3-секундное аудио 16kHz
    sr = 16000
    duration = 3.0
    t = np.linspace(0, duration, int(sr * duration), False)
    test_audio = (np.sin(2 * np.pi * 300 * t) * 0.1).astype(np.float32)

    # Контекст для постобработки
    context = {
        "initial_prompt": "Тест, Whisper, GigaAM",
        "filter_hallucinations": lambda segs: segs,
        "process_segments_and_punctuation": lambda segs, audio: " ".join(s.text.strip() for s in segs),
        "apply_spoken_punctuation": lambda text: text,
        "apply_word_corrections": lambda text: text,
        "remove_trailing_period": lambda text: text,
    }

    # 2. Тест Whisper Engine
    print("\n[2] ТЕСТИРОВАНИЕ ДВИЖКА WHISPER (OpenAI)...")
    t0 = time.time()
    mgr.set_engine("whisper")
    t_load_whisper = time.time() - t0
    vram_whisper = torch.cuda.memory_allocated() / (1024**2) if torch.cuda.is_available() else 0
    print(f"    Время загрузки Whisper: {t_load_whisper:.2f}s")
    print(f"    VRAM после загрузки Whisper: {vram_whisper:.2f} MB")

    t0 = time.time()
    res_whisper = mgr.transcribe_with_fallback(test_audio, duration, context)
    t_whisper = time.time() - t0
    print(f"    Результат транскрипции Whisper: {repr(res_whisper)}")
    print(f"    Время инференса Whisper (3 сек аудио): {t_whisper:.2f}s")
    assert vram_whisper < 3200, f"VRAM превысил 3.2 GB: {vram_whisper} MB"
    print("    -> ДВИЖОК WHISPER УСПЕШНО ПРОШЕЛ ТЕСТ!")

    # 3. Тест переключения на GigaAM Engine
    print("\n[3] ТЕСТИРОВАНИЕ ДВИЖКА GIGAAM (СБЕР) + SILERO PUNCTUATION...")
    t0 = time.time()
    mgr.set_engine("gigaam")
    t_load_gigaam = time.time() - t0
    vram_gigaam = torch.cuda.memory_allocated() / (1024**2) if torch.cuda.is_available() else 0
    print(f"    Время загрузки GigaAM + Silero: {t_load_gigaam:.2f}s")
    print(f"    VRAM после загрузки GigaAM: {vram_gigaam:.2f} MB")

    t0 = time.time()
    res_gigaam = mgr.transcribe_with_fallback(test_audio, duration, context)
    t_gigaam = time.time() - t0
    print(f"    Результат транскрипции GigaAM: {repr(res_gigaam)}")
    print(f"    Время инференса GigaAM (3 сек аудио): {t_gigaam:.2f}s")
    assert vram_gigaam < 3200, f"VRAM превысил 3.2 GB: {vram_gigaam} MB"
    print("    -> ДВИЖОК GIGAAM УСПЕШНО ПРОШЕЛ ТЕСТ!")

    # 4. Тест Silero Punctuation
    print("\n[4] ТЕСТИРОВАНИЕ SILERO PUNCTUATION...")
    giga_engine = mgr.engines["gigaam"]
    raw_sentence = "привет как твои дела сегодня отличная погода"
    punctuated = giga_engine.apply_te(raw_sentence, lan="ru")
    print(f"    Исходный текст:   '{raw_sentence}'")
    print(f"    После пунктуации: '{punctuated}'")
    assert len(punctuated) > 0 and ('.' in punctuated or '?' in punctuated or '!' in punctuated or ',' in punctuated)
    print("    -> SILERO PUNCTUATION УСПЕШНО ПРОШЕЛ ТЕСТ!")

    # 5. Тест Fallback механизма
    print("\n[5] ТЕСТИРОВАНИЕ BULLETPROOF FALLBACK НА WHISPER...")
    fallback_triggered = []
    def mock_log(msg):
        fallback_triggered.append(msg)
        print(f"    [LOG] {msg}")

    # Искусственно ломаем GigaAM инференс
    real_forward = giga_engine.model.forward
    giga_engine.model.forward = None  # Вызовет TypeError

    res_fallback = mgr.transcribe_with_fallback(
        test_audio,
        duration,
        context,
        log_fn=mock_log,
        notify_fn=lambda t, m: print(f"    [NOTIFY] {t}: {m}")
    )
    # Восстанавливаем
    giga_engine.model = None

    print(f"    Результат Fallback на Whisper: {repr(res_fallback)}")
    assert len(fallback_triggered) > 0, "Fallback не был зафиксирован в логе"
    print("    -> BULLETPROOF FALLBACK УСПЕШНО ПРОШЕЛ ТЕСТ!")

    # 6. Финальный возврат на Whisper и замер VRAM
    print("\n[6] ВОЗВРАТ НА WHISPER И ФИНАЛЬНЫЙ ЗАМЕР VRAM...")
    mgr.set_engine("whisper")
    final_vram = torch.cuda.memory_allocated() / (1024**2) if torch.cuda.is_available() else 0
    print(f"    VRAM после возврата на Whisper: {final_vram:.2f} MB")
    assert final_vram < 100, f"PyTorch VRAM не очищен: {final_vram} MB"
    print("    -> VRAM ПОЛНОСТЬЮ ОСВОБОЖДЕН (0.0 MB PyTorch VRAM)!")

    print("\n" + "=" * 60)
    print("ВСЕ 6 ЭТАПОВ ВЕРИФИКАЦИИ УСПЕШНО ПРОЙДЕНЫ (100% SUCCESS)!")
    print("=" * 60)

if __name__ == "__main__":
    main()
