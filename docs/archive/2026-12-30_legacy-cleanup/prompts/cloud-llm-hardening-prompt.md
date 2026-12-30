# Промпт Такта 4B: Архитектурное усиление плана (Такт 4)

## Якорь 1: Анализ 5 вариантов устранения замечаний ревизии D-01..D-07 (5 Adaptations)

1. **Вариант А (Точечные патчи-заплатки в описании):**
   Дописать краткие примечания в конце файла плана без изменения архитектурных схем.
   *Минусы:* Нарушает стандарт Zero Quick-Patches, оставляет противоречия в контрактах и коде плана.
2. **Вариант Б (Создание нового файла плана `plan-v2.md`):**
   Создать копию плана с правками.
   *Минусы:* Грубое нарушение Стандарта 4 Single Living Plan (запрет файлов-клонов).
3. **Вариант В (Комплексная модернизация Single Living Plan in-place):**
   - Прямая модификация файла `docs/plans/cloud-llm-and-model-switcher-plan.md` с повышением статуса до `[Hardened]`;
   - Интеграция Two-Phase Commit и Drain & Atomic Swap в фоновом потоке (D-01, D-02);
   - Расширение контракта `BaseLLMBackend.generate(prompt, system_prompt=None)` со спецификацией под Anthropic, Gemini, OpenAI (D-03);
   - Маршалинг вызовов Tkinter через `root.after(0, ...)` (D-04);
   - Реализация автомата Circuit Breaker (CLOSED/OPEN/HALF_OPEN) с мгновенным fallback (0 мс) (D-05);
   - Глубокая очистка C-указателей `LlamaCppBackend` (close, gc.collect, cuda empty_cache) (D-06);
   - Защита секретов в `.gitignore` и создание `whisper-config.example.json` (D-07);
   - Обновление Anti-Patch Verification Table до статуса 5/5 PASS.
   *Оценка: Победитель. Полное устранение всех дельт, идеальная согласованность.*
4. **Вариант Г (Игнорирование Circuit Breaker для упрощения):**
   Устранить только гонки потоков, оставив линейный таймаут.
   *Минусы:* Продукт будет виснуть на 4.5 секунды на каждое высказывание при потере связи. Недопустимо.
5. **Вариант Д (Перенос всех вызовов в отдельный subprocess):**
   Вынести облачный инференс в изолированный дочерний процесс.
   *Минусы:* Огромный оверхед на IPC, сериализацию и запуск Python-интерпретатора на каждое обращение.

---

## Якорь 2: Выбор победителя (Winner Selection)

**Победитель:** **Вариант В**.  
**Обоснование:** Обеспечивает бескомпромиссную надежность системы, чистоту контрактов, защиту от утечек памяти и зависаний GUI, соблюдение регламента Single Living Plan и стандарта Zero Quick-Patches.

---

## Якорь 3: Производственный XML-блок усиления

```xml
<task_specification>
  <role>Principal Systems Architect (TSP Hardening Architect)</role>
  <context>
    Проект whisper-type.
    Черновик плана: docs/plans/cloud-llm-and-model-switcher-plan.md.
    Отчет критики: docs/critiques/cloud-llm-critique.md (дельты D-01..D-07).
  </context>
  <hardening_mandate>
    Модифицировать in-place docs/plans/cloud-llm-and-model-switcher-plan.md:
    1. Перевести статус из [Draft / Черновик] в [Hardened / Усилен после критики].
    2. Внедрить исправления по всем дельтам:
       - D-01: Неблокирующий асинхронный reconfigure() в фоновом потоке, паттерн Drain & Atomic Swap;
       - D-02: Two-Phase Commit (валидация нового бэкенда ДО выгрузки предыдущего);
       - D-03: Ролевой контракт BaseLLMBackend.generate(prompt: str, system_prompt: Optional[str] = None) и адаптеры под Anthropic/Gemini/OpenAI;
       - D-04: Диспетчеризация Tkinter GUI через root.after(0, ...);
       - D-05: Конечный автомат Circuit Breaker (CLOSED / OPEN / HALF_OPEN) с мгновенным отсечением (0 мс);
       - D-06: Глубокая выгрузка VRAM/C-памяти в LlamaCppBackend.unload();
       - D-07: Защита whisper-config.json в .gitignore и шаблон whisper-config.example.json.
    3. Добавить раздел "Proof of Non-Patching" и обновить Anti-Patch Verification Table до 5/5 PASS.
    4. Синхронизировать чеклист TDD-реализации с новыми механизмами (тесты на Circuit Breaker, Two-Phase Commit, роли промптов).
  </hardening_mandate>
</task_specification>
```

---

## Якорь 4: Рубрика оценки (Rubric 50/50)

- **50% Полнота устранения дельт:** Все дельты D-01..D-07 должны быть закрыты в архитектуре плана без компромиссов.
- **50% Неизменность сущности Living Plan:** Физическое обновление одного и того же файла на диске с валидными ссылками и таблицей 5/5 PASS.
