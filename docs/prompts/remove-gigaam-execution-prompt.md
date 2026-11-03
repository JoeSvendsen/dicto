# Промпт Такта 6B: Ahead-of-Time TDD реализация декоммиссии GigaAM

## Якорь 1: Анализ 5 сценариев инженерного выполнения (5 Adaptations)
1. **Сценарий 1 (Редактирование без тестов):** Сразу переписать файлы `asr_engines.py` и `whisper-dictate.py`, перезапустить и проверить руками. *Минус: нарушение принципов TDD и риск пропустить тонкие ошибки импортов.*
2. **Сценарий 2 (Комплексный рефакторинг с переписыванием тестов post_processor):** Затронуть сразу и `post_processor.py`, и все связанные модули. *Минус: расширение Blast Radius сверх необходимого.*
3. **Сценарий 3 (Изолированный Ahead-of-Time TDD с поэтапным выполнением Фаз 0–5):**
   - Фаза 0: Создание `verify_whisper_engine.py` (тестирование контрактов, CPU/CUDA, `context=None`, отсутствие gigaam).
   - Фаза 1: Хирургическая правка `asr_engines.py` (удаление `GigaAMEngine`, `EngineManager`, CUDA fallback, `context = context or {}`, экспорт `engine = WhisperEngine()`).
   - Фаза 2: Рефакторинг `whisper-dictate.py` (удаление `ctrl+alt+e`, `switch_engine`, очистка трея, правка `save_config()`).
   - Фаза 3: Чистка `whisper-config.json`, `post_processor.py`, `README.md`.
   - Фаза 4: Удаление устаревших файлов `verify_dual_engine.py`, `models/silero_punc.pt`.
   - Фаза 5: Валидация тестом, проверка `py_compile`, `git status --porcelain`.
4. **Сценарий 4 (Автоматический pip uninstall во время работы сервиса):** Попытаться запустить `pip uninstall gigaam` в фоне. *Минус: если файл занят запущенным процессом Windows, возникнет PermissionError. Лучше предоставить команду пользователю или выполнить после остановки старых процессов.*
5. **Сценарий 5 (Канонический TDD-Implementer по плану [Hardened]):** Сценарий 3 с проверкой завершения процессов-зомби перед тестом и локальным атомарным коммитом (строго без `git push`).

---

## Якорь 2: Выбор победителя (Winner Selection)
**Победитель:** **Сценарий 5**.  
**Обоснование:** Обеспечивает абсолютную прозрачность, Ahead-of-Time TDD валидацию, защиту от регрессий и строгое соответствие плану `docs/plans/remove-gigaam-plan.md [Hardened]`.

---

## Якорь 3: Производственный XML-блок реализации
```xml
<task_specification>
  <role>Senior Staff Implementation Engineer (TSP TDD Implementer)</role>
  <context>
    Проект whisper-type. Реализация декоммиссии GigaAM.
    Входные документы:
    - docs/intents/remove-gigaam.intent.md
    - docs/audits/remove-gigaam-audit.md
    - docs/critiques/remove-gigaam-critique.md
    - docs/plans/remove-gigaam-plan.md [Hardened]
  </context>
  <key_tasks>
    1. Реализовать Ahead-of-Time верификатор verify_whisper_engine.py по спецификации Задачи 0.1 (с поддержкой --device cpu --model tiny и тестированием context=None).
    2. Хирургически модифицировать asr_engines.py (Фаза 1):
       - Удалить GigaAMEngine, EngineManager, BaseEngine.
       - Внедрить CUDA-to-CPU fallback в load() (D-02).
       - Внедрить context = context or {} в transcribe() (D-04).
       - Экспортировать синглтон engine = WhisperEngine() и self.name = "whisper" (D-01).
    3. Хирургически модифицировать whisper-dictate.py (Фаза 2):
       - Удалить константы ENGINE_SWITCH_HOTKEY и DEFAULT_ENGINE.
       - Удалить функцию engine_switch_hotkey_loop(), switch_engine() и переменную current_engine (D-03).
       - Очистить контекстное меню трея от пунктов выбора бэкенда и зафиксировать tooltip трея (D-03).
       - Обновить save_config(), исключив ключ "engine" (D-05).
       - Обновить инициализацию: прямой вызов asr_engines.WhisperEngine().
    4. Очистить конфигурацию, словарь и документацию (Фаза 3):
       - whisper-config.json: удалить ключ "engine".
       - post_processor.py: удалить термины GigaAM из PROJECT_TERMS и DEFAULT_SYSTEM_PROMPT.
       - README.md: актуализировать описание и перечень горячих клавиш (D-07).
    5. Удалить устаревшие файлы (Фаза 4):
       - verify_dual_engine.py.
       - models/silero_punc.pt (если присутствует).
    6. Запустить верификацию (Фаза 5):
       - python verify_whisper_engine.py --device cpu --model tiny.
       - python -m py_compile asr_engines.py whisper-dictate.py post_processor.py file_transcriber.py ipc_server.py.
       - Проверить git status --porcelain.
    7. Создать локальный атомарный коммит:
       git commit -m "refactor(asr): decommission gigaam engine and switch to pure whisper pipeline"
       (КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО выполнять git push!).
  </key_tasks>
  <constraints>
    - Сохранять исходное форматирование и отступы вокруг изменяемых блоков.
    - Никаких заглушек или закомментированного мусора.
    - Строго следовать плану docs/plans/remove-gigaam-plan.md [Hardened].
    - Не выполнять git push!
  </constraints>
  <output_format>
    Отчет о выполнении всех задач Фаз 0–5 с логами тестов и хэшем локального коммита.
  </output_format>
</task_specification>
```

---

## Якорь 4: Таблица самооценки качества промпта (Rubric 50/50)

| Критерий | Вес | Оценка | Обоснование |
| :--- | :---: | :---: | :--- |
| **1. Анализ адаптаций и компромиссов (Якорь 1)** | 10 | 10/10 | Сформулированы 5 сценариев с выбором канонического TDD. |
| **2. Обоснование архитектурного выбора (Якорь 2)** | 10 | 10/10 | Победитель гарантирует Ahead-of-Time верификацию и чистоту коммита. |
| **3. Полнота XML-спецификации (Якорь 3)** | 10 | 10/10 | Все шаги Фаз 0–5, дельты D-01..D-07 и запрет git push строго зафиксированы. |
| **4. Защита от контекстного раздувания** | 10 | 10/10 | Четкая адресация файлов без лишнего шума. |
| **5. Соответствие стандарту Two-Stroke Pipeline** | 10 | 10/10 | Запуск на Gemini 3.8 Flash (`Model="flash"`). |
| **ИТОГО** | **50** | **50/50** | **EXCELLENT / READY FOR SUBAGENT DISPATCH** |
