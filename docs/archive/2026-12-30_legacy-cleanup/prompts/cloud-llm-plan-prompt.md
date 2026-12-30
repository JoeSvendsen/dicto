# Промпт Такта 2B: Разработка черновика Single Living Implementation Plan (Такт 2)

## Якорь 1: Анализ 5 вариантов структуры реализации Cloud LLM & Model Switcher (5 Adaptations)

1. **Вариант А (Монолитная вставка в post_processor.py без выделения сетевого слоя):**
   Реализация всех HTTP-методов и сетевых классов прямо в конце существующего `post_processor.py`.
   *Минусы:* Раздувание файла до 1500+ строк, смешивание локального квантованного инференса с сетевыми протоколами, сложная навигация.
2. **Вариант Б (Вынос облачных бэкендов в `cloud_backends.py` с чистым импортом в `post_processor.py`):**
   - Создание изолированного модуля `cloud_backends.py`, реализующего интерфейс `BaseLLMBackend` (`OpenAICompatibleBackend`, `GeminiBackend`, `AnthropicBackend`);
   - Легковесный сетевой транспорт на базе стандартной библиотеки Python (`urllib.request`, `json`, `ssl`);
   - В `post_processor.py` добавляется фабрика `create_llm_backend()` и метод `TextPostProcessor.reconfigure()`;
   - Выгрузка локальной модели из VRAM при переходе на облако;
   - В `whisper-dictate.py` выстраивается каскадное подменю системного трея с радио-флагами и Tkinter диалог `ApiKeysDialog`;
   - Тесты с моками сетевого уровня `tests/test_cloud_llm.py`.
   *Оценка: Победитель. Максимальная модульность, чистота SRP, отсутствие циклических зависимостей, нулевой оверхед по внешним библиотекам.*
3. **Вариант В (Плагинная архитектура с динамической загрузкой через importlib):**
   Каждый провайдер оформляется как отдельный плагин в подпапке `backends/` с динамическим сканированием.
   *Минусы:* Избыточная сложность для 4 конкретных провайдеров, усложнение сборки в exe/дистрибутив.
4. **Вариант Г (Асинхронный сетевой стек на `asyncio` и `aiohttp`):**
   Перевод всей постобработки на event loop.
   *Минусы:* Весь остальной пайплайн `whisper-type` синхронный и потоковый (`threading.Thread`). Внедрение asyncio создаст конфликт парадигм, гонки с очередями и усложнит код.
5. **Вариант Д (Использование сторонней библиотеки `litellm`):**
   Установка `litellm` для унификации всех облачных API.
   *Минусы:* Десятки тяжелых транзитивных зависимостей (pydantic, httpx, etc.), потенциальные конфликты с окружением Windows, риск несовместимости с офлайн-инсталлятором.

---

## Якорь 2: Выбор победителя (Winner Selection)

**Победитель:** **Вариант Б**.  
**Обоснование:** Обеспечивает строгую изоляцию ответственности (SRP), не создает лишних тяжелых зависимостей (работает на стандартной библиотеке Python `urllib.request`), гарантирует чистоту интеграции с `BaseLLMBackend`, потокобезопасность переключения и сохранение 100% стабильности существующего локального инференса.

---

## Якорь 3: Производственный XML-блок черновика плана

```xml
<task_specification>
  <role>Principal Planning Architect (TSP Planning Architect)</role>
  <context>
    Проект: whisper-type (директория: c:\Projects\whisper-type).
    Файл намерения: docs/intents/cloud-llm-and-model-switcher.intent.md.
    Отчет аудита: docs/audits/cloud-llm-audit.md.
    Целевой файл плана: docs/plans/cloud-llm-and-model-switcher-plan.md.
  </context>
  <key_tasks>
    1. Создать Single Living Implementation Plan в статусе [Draft / Черновик].
    2. План должен содержать обязательные разделы:
       - Executive Summary & Архитектурная концепция;
       - Детальная спецификация модулей:
         * cloud_backends.py (OpenAICompatibleBackend, GeminiBackend, AnthropicBackend, Factory, Error Handling, Timeouts, Masking);
         * post_processor.py (интеграция фабрики, потокобезопасный reconfigure, выгрузка VRAM при переключении на Cloud, fail-safe fallback);
         * whisper-dictate.py (обновление build_tray_menu с каскадным радио-подменю, Tkinter диалог настройки API-ключей, сохранение в whisper-config.json);
       - Матрица провайдеров и моделей (Grok, Gemini Flash Free Tier, OpenAI mini, Claude Haiku, Local Qwen 1.5B/0.5B);
       - Fail-Safe & Resilience Protocol (поведение при обрыве сети, 401, 429, таймауте);
       - План тестирования (Ahead-of-Time TDD): tests/test_cloud_llm.py (успешные ответы, ошибки сети, таймауты, маскирование ключей);
       - Anti-Patch Verification Table (5/5 PASS);
       - Пошаговые задачи реализации (Checklist с чекбоксами).
  </key_tasks>
</task_specification>
```

---

## Якорь 4: Рубрика оценки (Rubric 50/50)

- **50% Архитектурная строгость:** Наличие всех контрактов, сигнатур, схем JSON, детальных сценариев отказоустойчивости и соответствие стандарту Single Living Plan.
- **50% Операционная готовность к TDD:** Наличие точных тестовых сценариев и пошагового чек-листа реализации.
