# Промпт Такта 6B: Ahead-of-Time TDD реализация AI Lookup & Floating Popup (Этап 3)

## Якорь 1: Анализ 5 тактик реализации Ahead-of-Time TDD (5 Adaptations)

1. **Тактика А (Сначала код всех модулей, потом тесты):**
   Написать код `floating_card.py`, обновить `post_processor.py` и `whisper-dictate.py`, а тесты написать в конце.
   *Минусы:* Нарушает фундаментальный принцип Ahead-of-Time TDD (Red -> Green -> Refactor), риск пропустить краевые условия дельт D-01..D-07.
2. **Тактика Б (Модификация существующих тест-сьютов вместо выделенного модуля):**
   Дописать тесты в `test_voice_edit.py` или `test_smart_post_processor.py`.
   *Минусы:* Смешивание контекста тестов, раздувание существующих файлов, риск регрессии 62 работающих тестов.
3. **Тактика В (Строгий Ahead-of-Time TDD с выделенным `tests/test_ai_lookup.py` и пофазной верификацией):**
   - **Шаг 1:** Создание полного Ahead-of-Time тест-сьюта `tests/test_ai_lookup.py` с моками Tkinter и SLM, покрывающего все требования дельт D-01..D-07;
   - **Шаг 2:** Реализация `post_processor.py` (Фаза 1: `LOOKUP_SYSTEM_PROMPT`, `sanitize_lookup_response`, `calculate_lookup_max_tokens`, `is_slm_available`, `lookup` под `_infer_lock`) -> верификация Phase 1 тестов;
   - **Шаг 3:** Создание нового модуля `floating_card.py` (Фаза 2: `calculate_card_coordinates`, `FloatingCardWindow`, `session_id`, `is_alive`, `re_anchor`, `dismiss` с восстановлением буфера, `after_cancel` таймеры) -> верификация Phase 2 тестов;
   - **Шаг 4:** Интеграция в `whisper-dictate.py` (Фаза 3: `DictationMode.AI_LOOKUP`, `AILookupContext`, `can_activate_mode`, захват `GetCursorPos` + `rcWork`, хоткей `Ctrl+Alt+T`, лазурный оверлей `#00d2ff`, лог `[AI-LOOKUP]`, Dashboard);
   - **Шаг 5:** Запуск полного тест-сьюта проекта (`pytest tests/`), проверка 100% GREEN статуса;
   - **Шаг 6:** Аудит `git status --porcelain` и локальный атомарный коммит (строго без `git push`).
   *Оценка: Победитель. Максимальная чистота, абсолютная надежность, 100% соблюдение регламента Two-Stroke Pipeline.*
4. **Тактика Г (Игнорирование моков Win32 API и запуск тестов с открытием реальных окон):**
   Писать тесты, поднимающие реальные окна Tkinter на экране.
   *Минусы:* Нестабильность в CI/автоматическом прогоне, мерцание окон, зависимость от фокуса Windows.
5. **Тактика Д (Упрощенная реализация без закрытия дельт D-01..D-07):**
   Реализовать базовую функциональность без обработки отрицательных координат и отката буфера.
   *Минусы:* Категорическое нарушение утвержденного Hardened плана.

---

## Якорь 2: Выбор победителя (Winner Selection)

**Победитель:** **Тактика В**.  
**Обоснование:** Обеспечивает строгое соблюдение Ahead-of-Time TDD, хирургическую точность правок кодовой базы, полное закрытие архитектурных дельт D-01..D-07 и сохранение 100% зеленого статуса всех тестов.

---

## Якорь 3: Производственный XML-блок реализации

```xml
<task_specification>
  <role>Senior Staff Implementation Engineer (Two-Stroke Pipeline)</role>
  <context>
    Проект whisper-type на платформе NVIDIA RTX 3050 Ti Laptop GPU (4 ГБ VRAM).
    Утвержденный план: docs/plans/ai-lookup-floating-popup-plan.md [Hardened].
    Аудит: docs/audits/ai-lookup-audit.md.
    Интент: docs/intents/ai-lookup-floating-popup.intent.md.
  </context>
  <execution_plan>
    1. Шаг 1 (Ahead-of-Time TDD):
       Создать tests/test_ai_lookup.py с модульными тестами для:
       - LOOKUP_SYSTEM_PROMPT, sanitize_lookup_response, calculate_lookup_max_tokens;
       - is_slm_available() и lock acquisition timeout (D-05);
       - calculate_card_coordinates с rcWork, поддержкой отрицательных X/Y и многомониторного clamp (D-02);
       - re_anchor при динамическом росте высоты (D-03);
       - session_id и is_alive() discard guard (D-01);
       - восстановление original_clipboard при dismiss без копирования (D-04);
       - отмена таймеров after_cancel (D-07);
       - шлюз can_activate_mode(AI_LOOKUP) (D-06);
       - парсинг лога [AI-LOOKUP] для Dashboard.
    2. Шаг 2 (Фаза 1 — post_processor.py):
       - Внедрить LOOKUP_SYSTEM_PROMPT, sanitize_lookup_response, calculate_lookup_max_tokens;
       - Добавить метод is_slm_available() -> bool;
       - Добавить метод lookup(selected_text, instruction, default_action, lock_timeout) с защитой _infer_lock и VRAM Guard;
       - Запустить pytest tests/test_ai_lookup.py -k "lookup" -> убедиться в PASS.
    3. Шаг 3 (Фаза 2 — floating_card.py):
       - Создать модуль floating_card.py;
       - Реализовать calculate_card_coordinates с учетом work_area: tuple[int, int, int, int];
       - Реализовать FloatingCardWindow: тёмная тема (#0b0c16, #1f2238, #00d2ff), session_id, is_alive(), show_loading, re_anchor, show_content, show_error, copy_to_clipboard с after_cancel таймером, dismiss с восстановлением original_clipboard;
       - Запустить pytest tests/test_ai_lookup.py -k "card or coordinates or timer" -> убедиться в PASS.
    4. Шаг 4 (Фаза 3 — whisper-dictate.py):
       - Расширить DictationMode.AI_LOOKUP;
       - Объявить AILookupContext;
       - Добавить шлюз can_activate_mode;
       - Реализовать get_cursor_and_work_area (ctypes POINT, MONITORINFO, GetCursorPos, MonitorFromPoint, GetMonitorInfoW);
       - Реализовать handle_ai_lookup_hotkey и воркер активации (лазурный оверлей #00d2ff, звук 700->1050 Гц, запись);
       - В stop_recording_and_transcribe реализовать ветку DictationMode.AI_LOOKUP (мгновенный show_loading, фоновый lookup, асинхронный display_result с проверкой session_id и is_alive);
       - Зарегистрировать хоткей Ctrl+Alt+T;
       - Добавить распознавание [AI-LOOKUP] в get_recent_logs и get_today_stats для Dashboard;
       - Обновить default config секцией ai_lookup.
    5. Шаг 5 (Комплексная верификация):
       - Запустить .\venv\Scripts\python.exe -m pytest tests/
       - Убедиться, что ВСЕ тесты (62 существующих + новые) зеленые (100% PASS).
    6. Шаг 6 (Git Safety & Local Commit):
       - Проверить git status --porcelain;
       - Выполнить git add и локальный git commit -m "feat(ai-lookup): add floating popup for read-only text analysis [Stage 3]";
       - КАТЕГОРИЧЕСКИЙ ЗАПРЕТ: никакого git push!
  </execution_plan>
  <constraints>
    - Python интерпретатор: .\venv\Scripts\python.exe.
    - Хирургическая точность правок без переписывания существующих методов.
    - 0% регрессий в DICTATION и VOICE_EDIT.
    - Строгий запрет на git push.
  </constraints>
  <output_format>
    Отправить подробный отчет о реализации и результатах тестирования оркестратору.
  </output_format>
</task_specification>
```

---

## Якорь 4: Рубрика самооценки 50/50 (Self-Evaluation Rubric)

| Критерий | Вес | Оценка | Обоснование |
|---|---|---|---|
| **Глубина 5 тактик и выбор победителя** | 10 | 10 | Выбран строгий Ahead-of-Time TDD с пофазной верификацией. |
| **Точность XML-спецификации для tdd-implementer** | 10 | 10 | Детально расписаны все 6 шагов от тестов до локального коммита. |
| **Инкорпорация всех дельт D-01..D-07** | 10 | 10 | Все 7 дельт имеют четкие TDD-тесты и пункты реализации. |
| **Использование Gemini 3.8 Flash (`Model="flash"`)** | 10 | 10 | Оптимальная скорость генерации кода и прогона тестов. |
| **Git Safety Gate** | 10 | 10 | Локальный коммит, строгий запрет на git push. |
| **Итоговый балл** | **50** | **50** | **Промпт готов к запуску Такта 6B.** |
