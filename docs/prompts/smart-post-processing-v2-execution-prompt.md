# Промпт Такта 6B: TDD-реализация Smart Post-Processing 2.0 (Ahead-of-Time TDD Implementation)

## Якорь 1: Анализ 5 инженерных подходов к TDD-реализации (5 Adaptations)
1. **Подход 1 (Редактирование кода вслепую без тестов):** Сразу переписать `post_processor.py`, пропустив написание Ahead-of-Time тестов. *Минус: грубейшее нарушение TDD и регламента TSP, высокий риск скрытых синтаксических регрессий в регулярках.*
2. **Подход 2 (Смешанный тест-драйв с моком реального инференса GPU):** Пытаться тестировать всё сразу вместе с весами модели. *Минус: тесты требуют скачанного GGUF файла весом 1.05 ГБ и GPU, что сломает выполнение в CI/тестовом окружении без GPU.*
3. **Подход 3 (Модульный Ahead-of-Time TDD: Сначала изолированные тесты, затем имплементация, затем интеграция):**
   - Фаза 1 (RED): Написание изолированных тестов `TestQuestionRegexGuard` (18 кейсов), тестов `TestModelRegistryAndPreflight` и `TestTier2ContinuousGuard`;
   - Фаза 2 (GREEN): Реализация скомпилированных regex-экранов и pure function `apply_question_guard`, рефакторинг `SmartPostProcessor.process()` с безусловным шлюзом;
   - Фаза 3 (GREEN): Реализация `MODEL_REGISTRY`, `resolve_model_path`, VRAM Pre-Flight Check (< 1400 МБ) в `initialize()`, обогащение `DEFAULT_SYSTEM_PROMPT`;
   - Фаза 4 (VERIFY): Обновление `whisper-config.json`, полный прогон `pytest tests/ -v`, валидация git status.
   *Оценка: эталонный TDD процесс с гарантией отсутствия регрессий.*
4. **Подход 4 (Глобальный рефакторинг класса SmartPostProcessor):** Переписать класс с нуля. *Минус: нарушение принципа Preserve & Isolate, риск поломки существующих механизмов оверлапа, заиканий и VRAM Guard.*
5. **Подход 5 (Минималистичный патч только для regex):** Не трогать загрузку моделей и конфиг, сделать только regex guard. *Минус: половинчатое решение (нарушение Anti-Patch стандарта).*

---

## Якорь 2: Выбор победителя (Winner Selection)
**Победитель:** **Подход 3 (Модульный Ahead-of-Time TDD)**.  
**Обоснование:** Обеспечивает 100% покрытие 18 краевых случаев детекции вопросов, безопасность VRAM, сохранение всех проверенных компонентов `SmartPostProcessor` и кристальную чистоту Quality Gates.

---

## Якорь 3: Производственный XML-блок реализации
```xml
<task_specification>
  <role>Senior Staff Implementation Engineer (TSP TDD Implementer)</role>
  <context>
    Проект whisper-type (локальная диктовка для Windows на GPU RTX 3050 Ti Laptop).
    Усиленный план: docs/plans/smart-post-processing-v2-plan.md [Hardened].
    Файл намерения: docs/intents/smart-post-processing-v2.intent.md.
  </context>
  <key_tasks>
    1. Фаза 1 (RED):
       - В tests/test_smart_post_processor.py добавить тесты TestQuestionRegexGuard с параметризацией 18 кейсов из Edge Cases Matrix плана;
       - Добавить тесты TestModelRegistryAndPreflight (валидация MODEL_REGISTRY, resolve_model_path, pre-flight fallback при VRAM < 1400 МБ, fallback при отсутствии файла);
       - Добавить тесты TestTier2ContinuousGuard (проверка, что apply_question_guard вызывается безусловно во всех точках возврата process()).
       - Запустить pytest для фиксации красной зоны.
    2. Фаза 2 (GREEN - Синтаксический Guard):
       - В post_processor.py реализовать скомпилированные regex-экраны: FP_SUBJECT_REGEX, FP_ELLIPTIC_REGEX, FP_INTRO_REGEX, FP_EXCLAMATION_REGEX, FP_TERMINAL_IMPERATIVE_REGEX, FP_SUBORDINATE_THAT_REGEX;
       - Реализовать вопросительные паттерны: QUESTION_STARTS_REGEX, MODAL_QUESTION_REGEX, POLITE_REQUEST_REGEX (с безопасным [^,.!?;:\n]{1,80}), HYPOTHESIS_QUESTION_REGEX, TAG_QUESTION_REGEX, ALTERNATIVE_TAIL_REGEX;
       - Реализовать pure function apply_question_guard(text: str) -> str;
       - В SmartPostProcessor.process() удалить старую эвристику L428-L438 и сделать вызов apply_question_guard безусловным терминальным шлюзом для ВСЕХ return-выражений (штатный кандидат, сбой оверлапа, раздувание, except Exception).
    3. Фаза 3 (GREEN - Модельный реестр, VRAM Pre-Flight и промпт):
       - В post_processor.py объявить константу MIN_VRAM_PREFLIGHT_MB = 1400.0, словарь MODEL_REGISTRY и функцию resolve_model_path();
       - В методе SmartPostProcessor.initialize() внедрить Pre-Flight проверку get_free_vram_mb() >= 1400.0 перед инициализацией 1.5B (с fallback на 0.5B), динамический n_ctx из реестра, проверку файла и изолированный блок Llama;
       - В DEFAULT_SYSTEM_PROMPT добавить few-shot примеры косвенных вопросов, разделительных вопросов и вежливых просьб;
       - Запустить pytest tests/test_smart_post_processor.py -v (все тесты зеленые).
    4. Фаза 4 (Конфигурация и Quality Gates):
       - Обновить whisper-config.json (секция smart_post_processing: model "qwen2.5-1.5b", model_path, fallback_model_path, n_ctx 2048, n_gpu_layers -1);
       - Запустить полный тестовый набор pytest tests/ -v;
       - Проверить git status --porcelain;
       - Доложить оркестратору с результатами верификации.
  </key_tasks>
  <constraints>
    - Строго следовать плану docs/plans/smart-post-processing-v2-plan.md.
    - Хирургическая точность: сохранять форматирование и комментарии в post_processor.py.
    - Никакого git push! Только локальная верификация.
  </constraints>
  <output_format>
    Отчет о выполнении всех фаз TDD с выводом тестов.
  </output_format>
</task_specification>
```

---

## Якорь 4: Таблица самооценки качества промпта (Rubric 50/50)

| Критерий | Вес | Оценка | Обоснование |
| :--- | :---: | :---: | :--- |
| **1. Анализ инженерных подходов к TDD (Якорь 1)** | 10 | 10/10 | Сформулированы 5 подходов, выбран изолированный Ahead-of-Time TDD. |
| **2. Обоснование выбора (Якорь 2)** | 10 | 10/10 | Выбран подход с максимальной надежностью и изоляцией от весов/GPU. |
| **3. Полнота XML-спецификации (Якорь 3)** | 10 | 10/10 | Пошаговые фазы 1-4, точные имена функций, констант и тестов. |
| **4. Соблюдение регламентов и ограничений** | 10 | 10/10 | Запрет git push, точечная модификация, опора на [Hardened] план. |
| **5. Соответствие регламенту Two-Stroke Pipeline** | 10 | 10/10 | Запуск на Gemini 3.8 Flash (`Model="flash"`), статус TDD реализации. |
| **ИТОГО** | **50** | **50/50** | **EXCELLENT / READY FOR SUBAGENT DISPATCH** |
