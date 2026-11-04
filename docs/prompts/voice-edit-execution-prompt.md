# Промпт Такта 6B: Ahead-of-Time TDD реализация голосового редактирования текста (Voice Edit Mode)

## Якорь 1: Анализ 5 вариантов стратегии реализации TDD (5 Adaptations)

1. **Вариант 1 (Сначала код, потом тесты):**
   Написать изменения в `post_processor.py` и `whisper-dictate.py`, а затем дописать тесты.
   *Минус:* Нарушает регламент Ahead-of-Time TDD. Риск пропустить регрессии в существующих 44 тестах.
2. **Вариант 2 (Тестирование только моками без интеграции Win32):**
   Написать юнит-тесты только для строковых функций санитизации, игнорируя буфер обмена и фокус.
   *Минус:* Оставляет дельты D-01 (Focus Guard) и D-02 (Clipboard Race) непроверенными.
3. **Вариант 3 (Ahead-of-Time TDD с изолированным красным тест-сьютом — Победитель):**
   - **Фаза 1 (Красная):** Создать `tests/test_voice_edit.py` с полным покрытием:
     * `TestVoiceEditSLM`: санитизация Markdown-блоков (`sanitize_transformation_response`), синхронизация концевых `\n`, расчет токенов `calculate_transform_max_tokens`, усечение до 3500 символов, поведение при занятом `_infer_lock`, откат при исключении;
     * `TestVoiceEditCoordinator`: валидация Enum `DictationMode`, хелперы `safe_clipboard_copy/paste` с моком retry-сбоев, Focus Guard с моком `GetForegroundWindow` / `AttachThreadInput` (проверка отмены `Ctrl+V` при смене фокуса), сохранение нетекстового буфера;
   - Запуск `python -m pytest tests/test_voice_edit.py` $\rightarrow$ подтверждение Red Phase;
   - **Фаза 2 (Зеленая):**
     * Модификация `post_processor.py` (`TRANSFORMATION_SYSTEM_PROMPT`, `sanitize_transformation_response`, `calculate_transform_max_tokens`, `transform`);
     * Обновление `whisper-config.json` (секция `voice_edit`);
     * Модификация `whisper-dictate.py` (`DictationMode`, `VoiceEditContext`, `safe_clipboard_*`, `capture_selected_text`, `paste_transformed_text`, `RecordingOverlay.set_theme_color`, неблокирующий диспетчер хоткеев в воркере);
   - Запуск тестов $\rightarrow$ 100% Green Phase;
   - **Фаза 3 (Регрессия):** Запуск полного сьюта `python -m pytest -q` $\rightarrow$ все тесты зеленые (44 существующих + новые).
4. **Вариант 4 (Слияние логики voice-edit в существующий тест smart_post_processor):**
   Добавить 500 строк в уже существующий `tests/test_smart_post_processor.py`.
   *Минус:* Загрязняет существующий модуль тестов, нарушает принцип модульности.
5. **Вариант 5 (Реализация без модификации whisper-config.json):**
   Зашить все параметры в тело python-файлов.
   *Минус:* Прямое нарушение Anti-Patch стандарта (Magic Numbers).

---

## Якорь 2: Выбор победителя (Winner Selection)

**Победитель:** **Вариант 3**.  
**Обоснование:** Обеспечивает строжайшую TDD-дисциплину, надежную верификацию Focus Guard и Clipboard Guard без физического перемещения окон во время тестов (через моки Win32 API), и гарантирует нулевую регрессию для базового режима диктовки.

---

## Якорь 3: Производственный XML-блок реализации

```xml
<task_specification>
  <role>Senior Staff Implementation Engineer (Ahead-of-Time TDD)</role>
  <model_tier>Gemini 3.8 Flash</model_tier>
  <context>
    Проект whisper-type (локальная диктовка и редактирование речи для Windows на RTX 3050 Ti Laptop GPU 4 ГБ).
    Входные документы:
    - docs/intents/voice-edit-hotkey.intent.md
    - docs/audits/voice-edit-audit.md
    - docs/plans/voice-edit-plan.md (статус [Hardened])
    - docs/critiques/voice-edit-critique.md
  </context>
  <execution_steps>
    1. Красная фаза TDD:
       - Создать tests/test_voice_edit.py с тест-кейсами для TestVoiceEditSLM и TestVoiceEditCoordinator;
       - Запустить `python -m pytest tests/test_voice_edit.py` и зафиксировать Red Phase.
    2. Зеленая фаза — Core SLM:
       - В post_processor.py добавить TRANSFORMATION_SYSTEM_PROMPT, sanitize_transformation_response, calculate_transform_max_tokens, SmartPostProcessor.transform();
       - Перепроверить тесты SLM.
    3. Зеленая фаза — Config:
       - В whisper-config.json добавить секцию voice_edit с полным набором параметров по плану.
    4. Зеленая фаза — Win32 & Coordinator:
       - В whisper-dictate.py добавить DictationMode, VoiceEditContext, safe_clipboard_copy, safe_clipboard_paste, is_text_in_clipboard, capture_selected_text, paste_transformed_text, RecordingOverlay.set_theme_color, неблокирующий хоткей-воркер;
       - Проверить тесты координатора.
    5. Комплексная верификация:
       - Запустить полный набор `python -m pytest -q` (все существующие 44 теста + новые тесты должны быть 100% GREEN);
       - Проверить git status --porcelain на отсутствие мусора;
       - Сформировать отчет реализации.
  </execution_steps>
  <constraints>
    - Сохранять существующее форматирование и комментарии в post_processor.py и whisper-dictate.py.
    - Никакого git push! Разрешен только локальный коммит.
  </constraints>
</task_specification>
```

---

## Якорь 4: Самооценка и рубрика качества (Rubric 50/50)

| Критерий | Вес | Описание соответствия |
| :--- | :---: | :--- |
| **Strict Ahead-of-Time TDD** | 25% | Сначала физический файл тестов и Red Phase, затем реализация и Green Phase |
| **Устранение дельт D-01..D-06** | 25% | Код строго соответствует усиленному плану в `docs/plans/voice-edit-plan.md` |
| **Zero Quick-Patches (5/5 PASS)** | 25% | Параметризованные константы, никаких `except: pass`, неблокирующий хук |
| **100% Green Suite** | 25% | Все существующие тесты (44 шт.) плюс новый сьют проходят на 100% |
