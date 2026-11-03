# Промпт Такта 2B: Разработка черновика плана реализации Smart Post-Processing 2.0

## Якорь 1: Анализ 5 технических сценариев планирования Smart Post-Processing 2.0 (5 Adaptations)
1. **Сценарий 1 (In-Place монолитная модификация):** Добавить логику Question Guard и выбор моделей прямо внутрь существующих функций `SmartPostProcessor.process()` и `initialize()` без декомпозиции. *Минус: рост цикломатической сложности, затрудненное тестирование regex guard в изоляции от весов LLM.*
2. **Сценарий 2 (Выделенный модуль `question_guard.py`):** Вынести всю логику детекции вопросов в отдельный модуль `question_guard.py`, импортируемый в `post_processor.py`. *Оценка: отличная изоляция, 100% покрытие чистыми быстрыми тестами без необходимости инициализации модели LLM.*
3. **Сценарий 3 (Чистые статические функции внутри `post_processor.py`):** Реализовать `apply_question_guard(text: str) -> str` и сопутствующие regex-компиляторы как чистые функции на уровне модуля `post_processor.py`, сохранив единую точку входа для диктовки. *Оценка: высокая лаконичность, отсутствие лишних файлов, простое тестирование через прямое импортирование из `post_processor`.*
4. **Сценарий 4 (Асинхронный пайплайн постпроцессинга):** Перевести весь `post_processor.py` на `asyncio`. *Минус: `llama-cpp-python` синхронный C-бинд, `whisper-dictate.py` работает на синхронных тредах Windows (`threading.Thread`), асинхронность создаст риски race conditions и рассинхронизацию потоков ввода.*
5. **Сценарий 5 (Гибридная чистая модульность):** Сценарий 3 (чистая функция `apply_question_guard` + словарь `MODEL_REGISTRY` + Few-Shot промпт) в сочетании с безопасной загрузкой весов (Graceful Fallback с 1.5B на 0.5B при отсутствии файла), обновлением `whisper-config.json` и Ahead-of-Time TDD тестами. *Оценка: наилучший баланс надежности, читаемости, тестируемости и Zero-Debt.*

---

## Якорь 2: Выбор победителя (Winner Selection)
**Победитель:** **Сценарий 5**.  
**Обоснование:** Обеспечивает строгую изоляцию бизнес-логики анализа вопросов от весов модели, легкую тестируемость через unit-тесты без GPU, автоматическую защиту по VRAM (лимит 4 ГБ) и бесшовный fallback при отсутствии файла весов 1.5B.

---

## Якорь 3: Производственный XML-блок планирования
```xml
<task_specification>
  <role>Principal Planning Architect (TSP Two-Stroke Pipeline)</role>
  <context>
    Проект whisper-type (локальная диктовка для Windows на GPU RTX 3050 Ti).
    Задача: разработка черновика плана реализации Smart Post-Processing 2.0 (Qwen 1.5B + Two-Tier Question Detection).
    Входные документы:
    - docs/intents/smart-post-processing-v2.intent.md
    - docs/audits/smart-post-processing-v2-audit.md
  </context>
  <key_tasks>
    1. Разработать пошаговый инженерный Single Living Implementation Plan со статусом [Draft / Черновик].
    2. Зафиксировать точный перечень модифицируемых файлов:
       - post_processor.py (MODEL_REGISTRY, apply_question_guard, DEFAULT_SYSTEM_PROMPT, initialize fallback, process integration);
       - whisper-config.json (model: qwen2.5-1.5b, model_path, n_ctx: 2048, n_gpu_layers: -1);
       - tests/test_smart_post_processor.py (Ahead-of-Time TDD suite для question guard, ложных срабатываний и конфигурации).
    3. Описать хирургические изменения каждого компонента:
       - Спецификация regex паттернов (прямые вопросы, модальные связки, вежливые просьбы, альтернативные хвосты);
       - Защитный барьер от ложных срабатываний (False Positives Shield для утверждений «Я знаю, как...»);
       - Спецификация расширенного системного промпта с few-shot примерами косвенных вопросов;
       - Алгоритм Graceful Fallback при отсутствии файла 1.5B модели.
    4. Разработать план Ahead-of-Time TDD верификации:
       - Изолированные тесты apply_question_guard (без llama_cpp);
       - Интеграционные тесты с моком llama_cpp;
       - Проверка устойчивости к OOM и лимитов VRAM (4096 МБ).
    5. Заполнить Anti-Patch Verification Table (5/5 PASS) с физическими подтверждениями.
    6. Сохранить план в docs/plans/smart-post-processing-v2-plan.md.
  </key_tasks>
  <constraints>
    - Единый Living Plan (Single Living Plan): сохранять строго в docs/plans/smart-post-processing-v2-plan.md со статусом [Draft / Черновик].
    - Zero Quick-Patches: никаких магических чисел, временных задержек и захардкоженных списков из 5 строк.
    - Turn Budget: опираться на факты из audit.md, не более 2-3 точечных чтений при необходимости.
  </constraints>
  <output_format>
    Файл плана на диске: docs/plans/smart-post-processing-v2-plan.md.
    После сохранения отправить краткое резюме родительскому оркестратору.
  </output_format>
</task_specification>
```

---

## Якорь 4: Таблица самооценки качества промпта (Rubric 50/50)

| Критерий | Вес | Оценка | Обоснование |
| :--- | :---: | :---: | :--- |
| **1. Анализ адаптаций и компромиссов (Якорь 1)** | 10 | 10/10 | Сформулированы 5 конкретных сценариев декомпозиции и интеграции. |
| **2. Обоснование архитектурного выбора (Якорь 2)** | 10 | 10/10 | Победитель гарантирует модульность, тестопригодность и аппаратную защиту. |
| **3. Полнота XML-спецификации (Якорь 3)** | 10 | 10/10 | Зафиксированы все ключевые задачи, файлы, regex-логика, TDD и VRAM-контроль. |
| **4. Защита от контекстного раздувания и лимиты** | 10 | 10/10 | Опора на audit.md, соблюдение Turn Budget. |
| **5. Соответствие регламенту Two-Stroke Pipeline** | 10 | 10/10 | Единый файл плана (Single Living Plan) со статусом [Draft], Flash-маршрутизация. |
| **ИТОГО** | **50** | **50/50** | **EXCELLENT / READY FOR SUBAGENT DISPATCH** |
