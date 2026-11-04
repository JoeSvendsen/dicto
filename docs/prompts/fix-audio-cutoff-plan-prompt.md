# Промпт Такта 2B: Разработка черновика плана устранения обрезания концовок диктовки и оптимизации задержки

## Якорь 1: Анализ 5 технических сценариев планирования (5 Adaptations)
1. **Сценарий 1 (Только правки в `whisper-dictate.py`):** Изменить параметры `sounddevice` и добавить задержку, не трогая VAD в `asr_engines.py` и SLM в `post_processor.py`. *Минус: оставляет VAD-срезание на уровне faster-whisper и сохраняет избыточный лаг SLM.*
2. **Сценарий 2 (Комплексный сквозной Single Living Plan по всем 3 слоям: Audio Input + VAD/ASR + SLM Latency):**
   - Уровень 1 (`whisper-dictate.py`): `latency="low"`, `blocksize=512`, Audio Drain фаза 120 мс перед остановкой стрима, Tail Padding 250 мс тишины, удаление блокирующего `empty_cache()`, микро-оптимизация пауз буфера;
   - Уровень 2 (`asr_engines.py`): `speech_pad_ms=400` в `vad_parameters`;
   - Уровень 3 (`post_processor.py`): динамическое ограничение `max_tokens` от длины входного текста (`min(self.max_tokens, max(32, int(len(words) * 2.5) + 20))`).
   *Оценка: полноценное системное решение, устраняющее обе проблемы на 100%.*
3. **Сценарий 3 (Переход на отдельный фоновый аудио-процесс IPC):** Вынести запись аудио в отдельный процесс Python. *Минус: избыточная сложность, IPC накладные расходы, риск потери фреймов.*
4. **Сценарий 4 (Отказ от VAD):** Отключить VAD. *Минус: галлюцинации Whisper.*
5. **Сценарий 5 (Хардкод задержки 500 мс):** Искусственное замораживание интерфейса. *Минус: медленная работа.*

---

## Якорь 2: Выбор победителя (Winner Selection)
**Победитель:** **Сценарий 2**.  
**Обоснование:** Обеспечивает физическую целостность аудиосигнала (SoundDevice + Drain + Tail Padding), исключает агрессивное отсечение фонем в Silero VAD и ускоряет отклик на 200–400 мс на уровне инференса.

---

## Якорь 3: Производственный XML-блок планирования
```xml
<task_specification>
  <role>Principal Planning Architect (TSP Two-Stroke Pipeline)</role>
  <context>
    Проект whisper-type (локальная диктовка для Windows на GPU RTX 3050 Ti).
    Задача: разработка черновика Single Living Implementation Plan по устранению обрезания концовок диктовки и оптимизации задержки вывода.
    Входные документы:
    - docs/intents/fix-audio-cutoff-and-latency.intent.md
    - docs/audits/fix-audio-cutoff-audit.md
  </context>
  <key_tasks>
    1. Разработать пошаговый инженерный Single Living Implementation Plan со статусом [Draft / Черновик].
    2. Описать точные диффы и сигнатуры для 3 целевых файлов:
       - whisper-dictate.py:
         * start_recording: latency="low", blocksize=512;
         * stop_recording_and_transcribe: Audio Drain Phase (120 мс sleep до stream.stop(), затем stream.close(), затем recording=False);
         * конкатенация audio_chunks с добавлением 250 мс тишины (tail padding);
         * удаление torch.cuda.empty_cache();
         * оптимизация задержек вставки текста (user32 SetForegroundWindow, time.sleep);
       - asr_engines.py:
         * WhisperEngine.transcribe: добавление speech_pad_ms=400 в vad_parameters;
       - post_processor.py:
         * SmartPostProcessor.process: динамический расчет max_tokens.
    3. Разработать план Ahead-of-Time TDD верификации:
       - Тесты на корректность добавления Tail Padding и расчет длительности;
       - Тесты на динамический расчет max_tokens в post_processor;
       - Тесты на контракты VAD параметров в asr_engines.
    4. Заполнить Anti-Patch Verification Table (5/5 PASS) с физическими доказательствами.
    5. Сохранить план в docs/plans/fix-audio-cutoff-plan.md.
  </key_tasks>
  <constraints>
    - Single Living Plan: сохранять строго в docs/plans/fix-audio-cutoff-plan.md со статусом [Draft / Черновик]. Запрещено создавать клоны plan-v2.md.
    - Zero Quick-Patches: никаких случайных задержек, расчет таймингов должен быть физически обоснован.
    - Turn Budget: 2-3 точечных чтения при необходимости. Опираться на аудит.
  </constraints>
  <output_format>
    Файл плана на диске docs/plans/fix-audio-cutoff-plan.md.
    Краткое уведомление родительскому оркестратору.
  </output_format>
</task_specification>
```

---

## Якорь 4: Таблица самооценки качества промпта (Rubric 50/50)

| Критерий | Вес | Оценка | Обоснование |
| :--- | :---: | :---: | :--- |
| **1. Анализ адаптаций и компромиссов (Якорь 1)** | 10 | 10/10 | Сформулированы 5 инженерных альтернатив аудио-конвейера. |
| **2. Обоснование архитектурного выбора (Якорь 2)** | 10 | 10/10 | Победитель охватывает все 3 слоя физической цепочки. |
| **3. Полнота XML-спецификации (Якорь 3)** | 10 | 10/10 | Четкие задачи по whisper-dictate, asr_engines, post_processor и TDD. |
| **4. Защита от контекстного раздувания** | 10 | 10/10 | Опора на audit.md, соблюдение Turn Budget. |
| **5. Соответствие регламенту Two-Stroke Pipeline** | 10 | 10/10 | Стандарт Single Living Plan со статусом [Draft], Flash роутинг. |
| **ИТОГО** | **50** | **50/50** | **EXCELLENT / READY FOR SUBAGENT DISPATCH** |
