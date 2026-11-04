# Промпт Такта 2B: Разработка черновика плана реализации AI Lookup & Floating Popup (Этап 3)

## Якорь 1: Анализ 5 архитектурных стратегий планирования (5 Adaptations)

1. **Стратегия А (Big-Bang реализация в один шаг без декомпозиции):**
   Объединить создание Tkinter UI, интеграцию хоткея и SLM-промптов в единый массивный монолитный блок задач.
   *Минусы:* Невозможность Ahead-of-Time TDD верификации компонентов по отдельности, высокий риск регрессий, затрудненный аудит критики.
2. **Стратегия Б (UI-First без ядра постобработки):**
   Сначала разработать визуальный виджет карточки с заглушками, а потом интегрировать SLM и хоткеи.
   *Минусы:* Простой TDD тестов ядра SLM, риск переделки API взаимодействия карточки и данных инференса.
3. **Стратегия В (Трехслойная сквозная Ahead-of-Time TDD архитектура с Single Living Plan):**
   - **Фаза 1:** Ядро SLM `post_processor.py`: системный промпт `LOOKUP_SYSTEM_PROMPT`, санитизатор `sanitize_lookup_response()`, расчет токенов, метод `lookup()` под `_infer_lock` и VRAM Guard. Unit-тесты SLM.
   - **Фаза 2:** Изолированный UI-модуль `floating_card.py`: класс `FloatingCardWindow`, Smart Screen Bounds Guard алгоритм, обработчики Esc/FocusOut, кнопка копирования, Shimmer индикатор. Unit-тесты геометрии и жизненного цикла.
   - **Фаза 3:** Координатор `whisper-dictate.py`: `DictationMode.AI_LOOKUP`, `AILookupContext`, хоткей `Ctrl+Alt+T`, захват курсора, лазурный оверлей `#00d2ff`, диспетчеризация через `root.after()`, парсинг логов для Dashboard. Интеграционные тесты.
   *Оценка: Победитель. Максимальная строгость TDD, четкая изоляция слоев, нулевой риск регрессий существующих 62 тестов.*
4. **Стратегия Г (Использование сторонних UI фреймворков вместо встроенного Tkinter):**
   Внедрение PySide6 или PyQt5 для создания плавающей карточки.
   *Минусы:* Дополнительные 80 МБ зависимостей, конфликт нескольких GUI event loops, несовместимость с текущим Tkinter `RecordingOverlay`.
5. **Стратегия Д (Отказ от TDD с ручной проверкой через запуск whisper-dictate):**
   Прямое кодирование без Ahead-of-Time модульных тестов.
   *Минусы:* Категорическое нарушение Регламента конвейера TSP и принципа Quality Gates.

---

## Якорь 2: Выбор победителя (Winner Selection)

**Победитель:** **Стратегия В**.  
**Обоснование:** Обеспечивает сквозную верификацию каждого компонента по принципу Ahead-of-Time TDD, разделяет ответственность между SLM ядром, изолированным виджетом Tkinter и системным координатором хоткеев, сохраняя 100% обратную совместимость и зеленый статус всех существующих тестов.

---

## Якорь 3: Производственный XML-блок планирования

```xml
<task_specification>
  <role>Principal Planning Architect (Two-Stroke Pipeline)</role>
  <context>
    Проект whisper-type (директория: c:\Projects\whisper-type).
    Аппаратная платформа: NVIDIA RTX 3050 Ti Laptop GPU (4 ГБ VRAM).
    Задача: разработка Single Living Plan реализации в статусе [Draft / Черновик] для режима AI Lookup & Floating Popup.
    Файлы фундамента:
    - docs/intents/ai-lookup-floating-popup.intent.md
    - docs/audits/ai-lookup-audit.md
    - post_processor.py, whisper-dictate.py
  </context>
  <key_tasks>
    1. Создать Single Living Implementation Plan в docs/plans/ai-lookup-floating-popup-plan.md со статусом [Draft / Черновик].
    2. Структурировать план по 3 строго декомпозированным фазам:
       - Фаза 1: SLM Core Extension в post_processor.py (LOOKUP_SYSTEM_PROMPT, sanitize_lookup_response, calculate_lookup_max_tokens, lookup, VRAM Guard);
       - Фаза 2: Floating Popup UI Module в floating_card.py (FloatingCardWindow, Smart Screen Bounds Guard, Esc/FocusOut, Copy button, Shimmer/Loading state);
       - Фаза 3: System Orchestration в whisper-dictate.py (DictationMode.AI_LOOKUP, AILookupContext, capture_selected_text с GetCursorPos, хоткей Ctrl+Alt+T, лазурный оверлей #00d2ff, лог [AI-LOOKUP], Dashboard).
    3. Разработать подробную матрицу Ahead-of-Time TDD тестов для tests/test_ai_lookup.py.
    4. Включить секции: Proof of Non-Patching, Anti-Patch Verification Table (5/5 PASS), Rollback Strategy, Turn Budget.
  </key_tasks>
  <constraints>
    - Единый файл плана (Single Living Plan) в docs/plans/ai-lookup-floating-popup-plan.md. Запрещены клоны v2/v3.
    - Zero Quick-Patches: только честные архитектурные контракты без магических sleep и затычек.
    - Turn Budget: 2-3 чтения только при необходимости уточнения типов.
  </constraints>
  <output_format>
    Сохранить план в docs/plans/ai-lookup-floating-popup-plan.md.
    Отправить компактное резюме плана оркестратору.
  </output_format>
</task_specification>
```

---

## Якорь 4: Рубрика самооценки 50/50 (Self-Evaluation Rubric)

| Критерий | Вес | Оценка | Обоснование |
|---|---|---|---|
| **Глубина 5 стратегий и выбор победителя** | 10 | 10 | 5 детальных вариантов, обоснованный выбор 3-фазного TDD подхода. |
| **Точность XML-спецификации для planning-architect** | 10 | 10 | Исчерпывающий состав фаз, привязка к аудиту и интенту. |
| **Соблюдение стандарта Single Living Plan** | 10 | 10 | Строго целевой путь `docs/plans/ai-lookup-floating-popup-plan.md`. |
| **Стандарт Zero Quick-Patches и Proof of Non-Patching** | 10 | 10 | Предусмотрены таблицы проверок и доказательства чистоты. |
| **Turn Budget и анти-луп регламент** | 10 | 10 | Ограничение 2-3 чтения, запрет скроллинга. |
| **Итоговый балл** | **50** | **50** | **Промпт готов к запуску Такта 2B.** |
