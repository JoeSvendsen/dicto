# Промпт Такта 2B: Разработка черновика Single Living Plan (Voice Edit Mode Ctrl+Alt+F)

## Якорь 1: Анализ 5 вариантов декомпозиции плана реализации (5 Adaptations)

1. **Сценарий 1 (Быстрый монолитный патч `whisper-dictate.py`):**
   Реализовать всю логику (включая формирование промптов для LLM и ручной вызов `post_processor.backend.generate`) прямо внутри `whisper-dictate.py`.
   *Недостатки:* Грубое нарушение разделения ответственности (Separation of Concerns), дублирование логики форматирования чата Qwen, уязвимость к регрессиям при смене бэкенда.
2. **Сценарий 2 (Пайплайн с промежуточным модальным GUI-окном подтверждения):**
   После распознавания команды открывать всплывающее Tkinter-окно с предпросмотром текста и кнопками «Применить / Отмена».
   *Недостатки:* Ломает seamless UX в стиле Aqua Voice (требует лишних движений руками и кликов мыши), замедляет рабочий процесс.
3. **Сценарий 3 (Двухъядерный модульный архитектурный план — Победитель):**
   - **Ядро SLM (`post_processor.py`):**
     - Выделенный специализированный системный промпт `TRANSFORMATION_SYSTEM_PROMPT` с категорическим запретом мета-текста;
     - Метод `SmartPostProcessor.transform(selected_text, instruction, timeout_sec)` с динамическим расчетом токенов `calculate_max_tokens`, санитарной зачисткой префиксов и VRAM Guard;
   - **Ядро координации Windows (`whisper-dictate.py`):**
     - Конечный автомат режимов `DictationMode (IDLE, DICTATION, VOICE_EDIT)`;
     - Функция `capture_selected_text()`: безопасный захват выделения через `Ctrl+C` с таймаутом 120 мс, валидацией пустоты и превентивным сигналом `Low Beep`;
     - Динамическое переключение цветовой палитры оверлея (`RecordingOverlay.set_theme_color("#8b5cf6")`);
     - Атомарная замена текста через буфер и `Ctrl+V` с обязательным восстановлением исходного буфера в блоке `finally`;
     - Логирование в `whisper-history.log` с тегом `[VOICE-EDIT]`;
   - **Ahead-of-Time TDD:** изолированные юнит-тесты метода `transform` и логики буфера.
4. **Сценарий 4 (Реализация через плагин расширения):**
   Вынести Voice Edit в отдельный подключаемый пакет/плагин.
   *Недостатки:* Избыточная абстракция для компактного монорепозитория утилиты Windows.
5. **Сценарий 5 (Использование асинхронного asyncio цикла вместо потоков):**
   Переписать весь `whisper-dictate.py` на `asyncio`.
   *Недостатки:* Несовместимо с блокирующими вызовами Win32 CTranslate2 / llama.cpp / sounddevice / tkinter без сложного рефакторинга всей кодовой базы.

---

## Якорь 2: Выбор победителя (Winner Selection)

**Победитель:** **Сценарий 3**.  
**Обоснование:** Обеспечивает строгую архитектурную чистоту (Zero Quick-Patches), seamless UX в стиле Aqua Voice, 100% локальный инференс без утечек памяти на GPU 4 ГБ и полное соответствие стандарту Single Living Plan.

---

## Якорь 3: Производственный XML-блок черновика плана

```xml
<task_specification>
  <role>Principal Planning Architect (Two-Stroke Pipeline)</role>
  <context>
    Проект whisper-type (локальная диктовка и интеллектуальная обработка речи для Windows на RTX 3050 Ti Laptop GPU 4 ГБ).
    Входные артефакты:
    - docs/intents/voice-edit-hotkey.intent.md
    - docs/audits/voice-edit-audit.md
    Цель: Разработать Single Living Implementation Plan в статусе [Draft / Черновик] и сохранить его в docs/plans/voice-edit-plan.md.
  </context>
  <plan_requirements>
    1. Использовать стандарт Single Living Plan: статус [Draft / Черновик].
    2. Разделы плана:
       - Метаданные и статус;
       - Архитектурная концепция и State Machine;
       - Детальные спецификации изменений:
         * post_processor.py: TRANSFORMATION_SYSTEM_PROMPT, метод transform(), VRAM Guard, динамические токены, санитайзер ответов;
         * whisper-dictate.py: DictationMode, capture_selected_text(), low beep, тема оверлея (#8b5cf6), безопасная вставка и восстановление буфера, hotkey_loop dispatcher;
         * whisper-config.json: секция voice_edit;
       - Ahead-of-Time TDD спецификация (новые тесты в tests/test_smart_post_processor.py или tests/test_voice_edit.py);
       - Anti-Patch Verification Table (5/5 PASS);
       - Матрица рисков (Blast Radius & Mitigation);
       - Пошаговый сценарий верификации и DoD.
    3. Ограничения: Turn Budget 2-3 точечных чтения при необходимости. Запрет на создание дублирующих файлов (plan-v2.md).
  </plan_requirements>
  <output_format>
    Сохранить итоговый план в docs/plans/voice-edit-plan.md.
    Отправить краткое резюме родительскому оркестратору.
  </output_format>
</task_specification>
```

---

## Якорь 4: Самооценка и рубрика качества (Rubric 50/50)

| Критерий | Вес | Описание соответствия |
| :--- | :---: | :--- |
| **Структура Single Living Plan** | 25% | Строго один версионируемый план на диске в статусе `[Draft / Черновик]` |
| **Полнота покрытия спецификации** | 25% | Описаны все фазы от захвата буфера до SLM-трансформации и звукового фидбека |
| **Anti-Patch & Safety** | 25% | Таблица 5/5 PASS, VRAM Guard, таймауты и детерминированное восстановление буфера |
| **TDD & Quality Gates** | 25% | Четко сформулированы тест-кейсы до написания кода |
