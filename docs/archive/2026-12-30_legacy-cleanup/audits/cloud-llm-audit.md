# Отчет архитектурно-криминалистического аудита (Forensic Codebase Audit)
**Тема:** Интеграция Cloud LLM API (Grok, Gemini, OpenAI, Claude) и интерактивное переключение моделей в whisper-type  
**Статус:** Выполнен в рамках регламента Two-Stroke Pipeline (Такт 1B)  
**Turn Budget:** 5/5 целевых чтений, 0 последовательных скроллов.

---

## 1. Executive Summary & Problem Formulation

В текущей кодовой базе `whisper-type` модуль пост-обработки текста жестко завязан на локальный GGUF-инференс через библиотеку `llama-cpp-python` (`LlamaCppBackend`).  
**Ключевые проблемы и ограничения:**
1. **Монополия локального инференса:** Потребление VRAM/RAM (от 400 МБ для 0.5B до 1.5 ГБ для 1.5B), повышенная нагрузка на CPU/GPU на слабых ПК и ноутбуках.
2. **Неиспользуемая абстракция `BaseLLMBackend`:** В post_processor.py уже заложен правильный абстрактный интерфейс (`load`, `generate`, `unload`, `is_loaded`), однако существует лишь одна реализация (`LlamaCppBackend`).
3. **Статичность системного трея:** В whisper-dictate.py переключение моделей в системном трее (`pystray`) заблокировано или не выведено в интерактивное радио-подменю с актуальным статусом выбранной модели.
4. **Конфигурация:** В whisper-dictate.py конфигурация по умолчанию жестко фиксирует `"backend": "llama_cpp"` и `"model": "qwen2.5-0.5b"`. Отсутствуют поля для хранения API-ключей и параметров облачных провайдеров.

**Выбранная стратегия (Сценарий В):**
Создание легковесных адаптеров облачных моделей (`OpenAICompatibleBackend`, `GeminiBackend`, `AnthropicBackend`) на базе стандартных библиотек Python (`urllib.request`, `json`, `ssl`) без раздувания внешних зависимостей (без тяжелых SDK `openai`, `google-genai`, `anthropic`). Поддержка горячего потокобезопасного переключения моделей через трей и Tkinter-диалог настройки API-ключей.

---

## 2. Ground-Truth Source Code Mapping

### A. Подсистема LLM в post_processor.py
* **L25-37:** Реестр локальных моделей `MODEL_REGISTRY` (`qwen2.5-1.5b`, `qwen2.5-0.5b`) с параметрами `repo_id`, `filename`, `n_ctx`, `vram_mb`.
* **L40-47:** Функция `resolve_model_path(path)` — разрешение абсолютного пути к весам модели.
* **L50-60:** Функция `get_free_vram_mb()` — замер физической памяти через `torch.cuda.mem_get_info()`.
* **L62-108:** Детерминированные функции нормализации: `apply_project_terms(text)` и `clean_speech_stutters(text)`.
* **L142-220:** Детерминированный синтаксический `apply_question_guard(text)` с экранированием False Positives (FP Shield).
* **L350-411:** Базовый системный промпт пост-обработки с правилами восстановления пунктуации и IT-терминов.
* **L414-438:** Абстрактный базовый класс `BaseLLMBackend`:
  * `load(model_path: Optional[str] = None, n_ctx: int = 4096, n_gpu_layers: int = -1) -> bool`
  * `generate(prompt: str, max_tokens: int = 2048, temperature: float = 0.1) -> str`
  * `unload() -> None`
  * `@property is_loaded -> bool`
* **L439-580:** Класс `LlamaCppBackend(BaseLLMBackend)` — управление контекстом `llama_cpp.Llama`, потокобезопасным `_lock`, `_gpu_layers_guard` и автоскачиванием из HuggingFace Hub.
* **L650-692:** `TextPostProcessor.load_backend()` — логика инициализации, VRAM Guard fallback с 1.5B на 0.5B, прогрев `warmup()` и установка `self._ready_event.set()`.
* **L713-729:** Метод `_calculate_overlap()` — семантическая валидация пересечения токенов (защита от галлюцинаций).

### B. Конфигурация и GUI в whisper-dictate.py
* **L790-850:** `CONFIG_PATH` и функция `load_config() -> dict`:
  * Структура секции `smart_post_processing`:
    ```json
    {
      "enabled": true,
      "model": "qwen2.5-0.5b",
      "model_path": "models/qwen2.5-0.5b-instruct-q4_k_m.gguf",
      "backend": "llama_cpp",
      "timeout_sec": 2.5,
      "temperature": 0.1,
      "n_ctx": 1024,
      "min_overlap_ratio": 0.40
    }
    ```
* **whisper-dictate.py:** Меню системного трея `pystray.Menu`:
  * Поддерживает структуру `pystray.MenuItem(text, action, checked=is_checked_fn, radio=True)`.
  * Требуется метод `icon.update_menu()` при динамическом изменении активной модели.

---

## 3. Data Models & Relationship Schema

### Архитектура бэкендов на базе `BaseLLMBackend`:
```
                  ┌──────────────────────┐
                  │    BaseLLMBackend    │
                  └──────────┬───────────┘
                             │
     ┌───────────────────────┼─────────────────────────┐
     │                       │                         │
┌────┴────────────┐  ┌───────┴───────────────┐  ┌──────┴───────────────┐
│ LlamaCppBackend │  │ OpenAICompatible      │  │    GeminiBackend      │
│ (Локальный GGUF)│  │ Backend (Grok/OpenAI/ │  │  (Google Gemini API) │
└─────────────────┘  │ DeepSeek/OpenRouter)  │  └──────────────────────┘
                     └───────────────────────┘
                                 │
                     ┌───────────┴───────────┐
                     │   AnthropicBackend    │
                     │  (Claude Messages API)│
                     └───────────────────────┘
```

---

## 4. Service Layer & Task Orchestration

### Фабрика и переключение моделей (`reconfigure`):
* В `post_processor.py` добавляется фабрика:
  ```python
  def create_llm_backend(model_key: str, config: dict) -> BaseLLMBackend: ...
  ```
* Потокобезопасный метод `reconfigure(model_key: str, new_config: dict)` в `TextPostProcessor`:
  1. Блокирует `self._lock`.
  2. Если предыдущий бэкенд был `LlamaCppBackend`, вызывает `self.backend.unload()` для высвобождения 0.5–1.5 ГБ VRAM/RAM.
  3. Инициализирует новый бэкенд (для облачных — мгновенно без загрузки весов, для локальных — проверка наличия файла/докачка).
  4. Обновляет `self.active_model` и `self._ready_event.set()`.
  5. Записывает изменения в `whisper-config.json` через `save_config`.

### Безопасное чтение API-ключей:
* Приоритет источника:
  1. Переменная окружения (`GROK_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`).
  2. Локальный конфиг `whisper-config.json` (секция `api_keys`).
  3. Если ключ не найден — вежливый лог и fallback на локальный Qwen / детерминированный фильтр без краша.

---

## 5. Blast Radius & Blast Shield

* **Отказоустойчивость диктовки (Blast Shield):** Облачные запросы имеют жесткий таймаут (4.5 секунды). При `socket.timeout`, отсутствии интернета, 429 Too Many Requests или 401 Unauthorized система НЕ ломает процесс диктовки, а мгновенно откатывается к цепочке детерминированных фильтров (`clean_speech_stutters` + `apply_project_terms` + `apply_question_guard`). Текст пользователя гарантированно сохраняется.
* **Voice Edit (`ctrl+alt+f`) и AI Lookup (`ctrl+alt+t`):** Эти фичи используют `transform()` и `lookup()` из `TextPostProcessor`. При переключении на Cloud LLM они автоматически получают мощный прирост скорости и качества инструкций без правок их кода.
* **Управление памятью:** При выборе Cloud LLM локальная модель выгружается из памяти, освобождая ресурсы для слабых ноутбуков.

---

## 6. Anti-Patch Verification Table (5/5 PASS)

| Критерий | Статус | Доказательство отсутствия заплат |
| :--- | :---: | :--- |
| **1. No Magic Numbers** | **PASS** | Таймауты (`cloud_timeout_sec`), URL эндпоинтов, max_tokens вынесены в конфиг и реестр моделей. |
| **2. No Race Hacks** | **PASS** | Переключение бэкенда синхронизировано через `threading.Lock` и `_ready_event`. |
| **3. No Symptom Muffling** | **PASS** | Сетевые ошибки типизируются и логируются с кодами HTTP; откат на детерминированный фильтр сохраняет текст. |
| **4. No Separation Breach** | **PASS** | Сетевой транспорт изолирован в `BaseLLMBackend`; UI трея и диалог Tkinter не знают о протоколе HTTP. |
| **5. No Partial Fixes** | **PASS** | Решение охватывает обычную диктовку, Voice Edit, AI Lookup, подменю трея и диалог ввода ключей. |
