# Промпт Такта 5A / 6B: Реализация TDD устранения обрезания концовок диктовки и оптимизации задержки (Ahead-of-Time TDD Implementation)

## Якорь 1: Анализ 5 вариантов стратегии реализации (5 Adaptations)
1. **Вариант 1 (Хаотичные правки без тестов):** Сразу исправить файлы `whisper-dictate.py`, `asr_engines.py`, `post_processor.py` и надеяться, что ничего не сломается. *Минус: грубейшее нарушение регламента конвейера, высокий риск регрессий в GUI и ASR.*
2. **Вариант 2 (Тесты постфактум):** Сначала изменить код приложения, потом написать поверхностные тесты. *Минус: не обеспечивает TDD-цикл (Red-Green-Refactor) и скрывает краевые случаи.*
3. **Вариант 3 (Ahead-of-Time TDD с изолированными модульными тестами):**
   - Фаза 1: Написание 4 независимых тестовых файлов (`test_audio_tail_padding.py`, `test_post_processor_latency.py`, `test_recording_concurrency.py`, `test_asr_vad_parameters.py`);
   - Фиксация падающих тестов (Red);
   - Фаза 2: Хирургическое внесение правок в `asr_engines.py`, `post_processor.py`, `whisper-dictate.py`;
   - Достижение 100% Green тестов;
   - Фаза 3: Полный регрессионный прогон `pytest tests/` (все существующие 37 тестов + новые).
4. **Вариант 4 (Интеграционные сквозные тесты с физическим микрофоном):** Попытка автоматизировать запуск реального аудиопотока и Win32 GUI в CI/headless режиме. *Минус: нестабильно в среде виртуализации Windows без активного физического микрофона.*
5. **Вариант 5 (Полный рефакторинг класса диктовки):** Вынесение всей логики записи звука в отдельный класс `AudioCaptureManager`. *Минус: избыточный blast radius для текущего среза, риск сломать глобальное состояние приложения.*

---

## Якорь 2: Обоснование выбора (Winner Selection)
**Победитель:** **Вариант 3 (Ahead-of-Time TDD с изолированными модульными тестами)**.  
*Обоснование:*
- Строго соблюдает контракт Red-Green-Refactor;
- Модульные тесты изолируют математику Fade-Out, формулу расчета токенов SLM, потокобезопасность мьютекса и параметры VAD от физических аудиоустройств (используются моки и синтетические массивы numpy);
- Хирургические правки в точности соответствуют усиленному плану `docs/plans/fix-audio-cutoff-plan.md` и директивам H-01 — H-06;
- Гарантирует обратную совместимость со всеми 37 существующими тестами.

---

## Якорь 3: Структурированная XML-спецификация задачи (Task Specification)

```xml
<task_specification>
  <role>
    Senior Staff Implementation Engineer & TDD Specialist (Two-Stroke Pipeline).
    Model: Gemini 3.8 Flash.
    Цель: Хирургическая реализация устраненных дефектов D-01..D-06 строго по плану fix-audio-cutoff-plan.md.
  </role>

  <context>
    - Рабочая директория: c:\Projects\whisper-type
    - Python окружение: .\venv\Scripts\python.exe
    - План реализации: docs/plans/fix-audio-cutoff-plan.md [Hardened]
    - Документ намерений: docs/intents/fix-audio-cutoff-and-latency.intent.md
  </context>

  <instructions>
    <phase_1_tests>
      1. Создать tests/test_audio_tail_padding.py:
         - test_tail_padding_duration_and_values (250 мс нулей, float32);
         - test_tail_padding_fade_out_continuity (проверка 160 сэмплов линейного спада к 0.0, непрерывность без ступеньки);
         - test_tail_padding_on_empty_and_short_audio (массивы короче 160 сэмплов).
      2. Создать tests/test_post_processor_latency.py:
         - test_dynamic_max_tokens_calculation (min(self.max_tokens, max(64, int(words * 3.5) + 40)));
         - test_finish_reason_length_fallback (возврат raw_text при finish_reason == 'length').
      3. Создать tests/test_recording_concurrency.py:
         - test_reentrancy_stop_recording_lock (проверка однократного выполнения stop_recording_and_transcribe).
      4. Создать tests/test_asr_vad_parameters.py:
         - test_whisper_engine_vad_parameters (speech_pad_ms=400, min_silence_duration_ms=500).
      5. Запустить .\venv\Scripts\python.exe -m pytest tests/test_audio_tail_padding.py tests/test_post_processor_latency.py tests/test_recording_concurrency.py tests/test_asr_vad_parameters.py -v и зафиксировать ожидаемый статус Red.
    </phase_1_tests>

    <phase_2_implementation>
      1. asr_engines.py (L88-92):
         - В vad_parameters добавить speech_pad_ms=400 и min_silence_duration_ms=500.
      2. post_processor.py (L520-560):
         - Внедрить расчет dynamic max_tokens: min(self.max_tokens, max(64, int(word_count * 3.5) + 40));
         - Проверять finish_reason: если 'length' -> логировать warning и возвращать raw_text.
      3. whisper-dictate.py:
         - Объявить глобальные переменные состояния и мьютекс: _recording_lock = threading.Lock(), _is_draining = False, _is_transcribing = False;
         - В audio_callback накапливать сэмплы: if recording or _is_draining: audio_chunks.append(indata.copy());
         - В start_recording добавить graceful fallback с try...except sd.PortAudioError (primary: blocksize=512, latency='low'; fallback: blocksize=1024, latency=None);
         - В stop_recording_and_transcribe устранить sleep(0.12); защитить вызов мьютексом _recording_lock; переключать _is_draining=True на время блокирующего stream.stop();
         - При склейке audio_raw применить 10 мс (160 сэмплов) линейный Fade-Out на хвосте audio_raw перед добавлением 250 мс np.zeros тишины;
         - Удалить блокирующий вызов torch.cuda.empty_cache();
         - Заменить задержку перед вставкой текста на микро-цикл GetForegroundWindow() == target_window (до 40 мс) + 15 мс стабилизации.
    </phase_2_implementation>

    <phase_3_verification>
      1. Запустить .\venv\Scripts\python.exe -m pytest tests/ -v. Все тесты (включая старые 37) должны быть 100% GREEN.
      2. Проверить git status --porcelain на отсутствие неотслеживаемых временных файлов.
      3. Вернуть подробный отчет об успешной реализации оркестратору.
    </phase_3_verification>
  </instructions>

  <constraints>
    - Python команды выполнять строго через .\venv\Scripts\python.exe.
    - Хирургическая точность: сохранять все существующие комментарии, кодировку UTF-8 и форматирование.
    - Никакого git push!
    - Запрещены произвольные time.sleep заплатки.
  </constraints>

  <output_format>
    Доклад об успешном выполнении всех тестов (100% green) и статусе кодовой базы.
  </output_format>
</task_specification>
```

---

## Якорь 4: Таблица самооценки качества промпта (Rubric 50/50)

| Критерий | Вес | Оценка | Обоснование |
| :--- | :---: | :---: | :--- |
| **1. Анализ адаптаций стратегии реализации (Якорь 1)** | 10 | 10/10 | Рассмотрено 5 адаптаций, от хаотичных правок до изолированного Ahead-of-Time TDD. |
| **2. Обоснование инженерного выбора (Якорь 2)** | 10 | 10/10 | Выбран модульный TDD, гарантирующий 100% изоляцию логики от физического звукового железа. |
| **3. Полнота XML-спецификации (Якорь 3)** | 10 | 10/10 | Исчерпывающие инструкции по всем 4 тест-файлам, 3 изменяемым исходникам, точным сигнатурам и venv-командам. |
| **4. Защита от контекстного раздувания** | 10 | 10/10 | Компактные целевые вызовы без лишней траты токенов. |
| **5. Соответствие регламенту Two-Stroke Pipeline** | 10 | 10/10 | Строгое соблюдение Ahead-of-Time TDD, запуск на Gemini 3.8 Flash, без git push. |
| **ИТОГО** | **50** | **50/50** | **EXCELLENT / READY FOR SUBAGENT DISPATCH** |
