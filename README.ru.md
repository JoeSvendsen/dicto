# Dicto

Локальный голосовой помощник для **Windows 10/11** и **macOS (Beta)**: диктовка, голосовое редактирование, всплывающий AI-анализ и расшифровка медиафайлов. Работает **и на обычных ноутбуках без видеокарты (CPU), и на ПК с NVIDIA GPU (CUDA)**.

**[English version (README.md)](README.md)**

## Режимы работы (демо)

### 1. Диктовка (`Ctrl+Alt+D`)
Нажмите `Ctrl+Alt+D`, продиктуйте текст, нажмите снова — аккуратный текст вставится в активное окно (работает локально на CPU через TinyASR, видеокарта не нужна).

![Демо диктовки Dicto](assets/demo-dictation.gif)

### 2. Голосовое редактирование (`Ctrl+Alt+F`)
Выделите текст в любом редакторе или приложении, нажмите `Ctrl+Alt+F` и попросите исправить текст или задать нужный стиль (переписать вежливее, сократить, отрефакторить) через локальную Qwen 2.5.

![Демо голосового редактирования Dicto](assets/demo-voice-edit.gif)

### 3. AI-анализ (`Ctrl+Alt+T`)
Выделите любой текст в любом интерфейсе или приложении, нажмите `Ctrl+Alt+T` и попросите объяснить или перевести его — ответ появится во всплывающей карточке, а исходный буфер обмена сохранится.

![Демо AI-анализа Dicto](assets/demo-ai-lookup.gif)

### 4. Оптическая панель Liquid Glass (`EN / RU / ES`)
Клик по иконке в трее открывает плавающую панель с настоящим оптическим преломлением стекла по краям, статистикой за день, кликабельной историей, живым пополнением личного словаря (без перезапуска), переключением моделей и мгновенной сменой языка интерфейса `EN / RU / ES`.

![Панель управления Dicto Liquid Glass](assets/dashboard-preview.png)

## Возможности

- **Диктовка (`Ctrl+Alt+D`):** Надиктуйте текст — он появится в активном окне с безопасным сохранением буфера обмена и проверкой фокуса окна.
- **Голосовое редактирование (`Ctrl+Alt+F`):** Выделите любой текст и продиктуйте инструкцию («перепиши вежливее», «исправь ошибки», «сократи») через локальную языковую модель Qwen 2.5 или любую облачную/API-модель.
- **AI-анализ (`Ctrl+Alt+T`):** Выделите фрагмент и спросите/переведите/объясните — ответ появится во всплывающей карточке, а исходный буфер обмена гарантированно восстановится.
- **Облачные и любые кастомные ИИ-модели по API:** Подключайте любую облачную или локальную серверную LLM для постобработки, голосового редактирования и AI-анализа — встроенные пресеты для **DeepSeek, GLM (Zhipu AI), Qwen (DashScope), Kimi (Moonshot), MiniMax, OpenRouter, Groq, OpenAI, Google Gemini, Anthropic Claude, xAI Grok**, а также **Custom (OpenAI-compatible)** для Ollama, LM Studio, vLLM и любых других сервисов. Работает даже на профиле **Lite** без видеокарты и без скачивания локальных весов LLM.
- **Расшифровка аудио и видеофайлов:** Правый клик в Проводнике Windows или `python whisper-transcribe.py <файл>` — потоковая запись `.txt` и `.md` с таймкодами (через локальный IPC при работающем Dicto или автономно).
- **Два понятных движка распознавания (ASR):**
  - **TinyASR (по умолчанию):** сверхлёгкий движок для CPU (~41 МБ вместе с Silero VAD, `ru/en/uk`). Мгновенный старт без видеокарты.
  - **Whisper (`large-v3-turbo`):** старшая точная мультиязычная модель (CUDA `int8_float16` или CPU `int8`). Облегчённые модели `small` и `base` намеренно удалены — на CPU их превосходит TinyASR.
- **Оптический Liquid Glass Dashboard и языки `EN / RU / ES`:** Панель над треем с размытием и преломлением фона по краям, автозакрытием по клику вне окна, историей, статистикой и мгновенным переключением языка интерфейса.
- **Личный словарь на лету и умный контекст окна:** Пополнение терминов прямо из панели (мгновенно работает и в Qwen 2.5, и в Whisper без перезапуска) + память 1–2 последних фраз со строгим сбросом при смене окна, вкладки или паузе > 90 сек.
- **Тактильные звуки Velvet Tap и автонормализация речи:** Мягкие звуковые сигналы без системного писка (с пробуждением Bluetooth-наушников) и автоматическое усиление тихого микрофона без усиления шума.
- **Изолированный платформенный слой:** все обращения к ОС сосредоточены в `dicto/platform/` (сейчас реализована Windows, архитектура готова к добавлению macOS и Linux).

## Профили работы

| Профиль | Оборудование | Движки ASR | Постобработка | Зависимости |
| :--- | :--- | :--- | :--- | :--- |
| **Lite** | Любой ПК / ноутбук без GPU | TinyASR (CPU) | Быстрые правила (`rules_only`) | Базовые (включая PyAV, **без PyTorch / CUDA**) |
| **Full (CPU)** | ПК без GPU с Whisper/SLM | TinyASR + Whisper `large-v3-turbo` (CPU `int8`) | Qwen 2.5 (`n_gpu_layers=0`) | Базовые + `[whisper,slm]` (**без CUDA**) |
| **Full (GPU)** | NVIDIA CUDA GPU | TinyASR + Whisper `large-v3-turbo` (`int8_float16`) | Qwen 2.5 (`n_gpu_layers=-1`) | Базовые + `[whisper,slm,cuda]` |

## Быстрый старт (Windows 10/11)

1. Скачайте репозиторий (нужен **Python 3.10+**):
   ```powershell
   git clone https://github.com/JoeSvendsen/dicto.git
   cd dicto
   ```
2. Запустите единый установщик:
   ```powershell
   install.bat
   ```
   Установщик сам проверит наличие NVIDIA GPU через `nvidia-smi` и выберет **Lite** или **Full**. Полезные флаги:
   - `install.bat --profile lite`
   - `install.bat --profile full` (на CPU-only пакеты CUDA не ставятся)
   - `install.bat --profile full --cuda` (принудительно поставить CUDA)
   - `install.bat --autostart --context-menu` (включить автозапуск и пункт меню Проводника)
   - `install.bat --verify` (запустить самопроверку `python -m dicto --check`)
3. Запустите Dicto:
   ```powershell
   start_dicto.bat
   ```
   Либо из терминала: `.\venv\Scripts\python.exe -m dicto` (диагностика: `.\venv\Scripts\python.exe -m dicto --check`).

Для старых ярлыков сохранены тонкие обёртки запуска `whisper-dictate.py` и `whisper-transcribe.py`.

## Быстрый старт (macOS — Beta)

1. Установите Python 3.10+ с поддержкой Tk (например, `brew install python@3.12 python-tk@3.12`) и скачайте репозиторий:
   ```bash
   git clone https://github.com/JoeSvendsen/dicto.git
   cd dicto
   chmod +x install.sh start_dicto.sh
   ```
2. Запустите единый установщик (сам скачает готовую `libtinyasr.dylib` под Apple Silicon или Intel из [релиза v2.0.0](https://github.com/JoeSvendsen/dicto/releases/tag/v2.0.0) с проверкой SHA-256 — **устанавливать Rust не нужно**):
   ```bash
   ./install.sh
   ```
3. Выдайте разрешения macOS в **Системные настройки → Конфиденциальность и безопасность**:
   - **Микрофон** (для диктовки)
   - **Универсальный доступ (Accessibility)** (для глобальных хоткеев и вставки `Cmd+V`)
   - **Запись экрана** (опционально, для оптического фона Liquid Glass)
4. Запустите Dicto:
   ```bash
   ./start_dicto.sh
   ```

## Облачные и кастомные ИИ-модели (API)

Для умной постобработки, **голосового редактирования (`Ctrl+Alt+F`)** и **AI-анализа (`Ctrl+Alt+T`)** можно в любой момент переключаться между режимами: только правила (`rules_only`), локальная офлайн-модель Qwen 2.5 (`slm`) или **любая облачная / OpenAI-совместимая модель по API (`cloud`)** — видеокарта при этом не требуется.

### Как открыть окно настройки ИИ и API
- **Из панели управления (Dashboard):** кликните прямо по фиолетовой кнопке текущей ИИ-модели (справа от кнопки движка `TinyASR / Whisper`, например `● Qwen 2.5-1.5B`).
- **Из системного трея:** правый клик по иконке Dicto → **«Модель ИИ»** → **«Настроить облачные ИИ…»**.

![Настройка моделей ИИ и облачных API в Dicto](assets/llm-settings-preview.png)

### Как подключить любого провайдера или свою модель
1. Выберите режим **«Облачная модель (API)»**.
2. Выберите готового провайдера (**DeepSeek, GLM, Qwen, Kimi, MiniMax, OpenRouter, Groq, OpenAI, Google Gemini, Anthropic Claude, xAI Grok**) или **Custom (OpenAI-compatible)** (для Ollama, LM Studio, vLLM или любого совместимого прокси).
3. Выберите модель из списка или впишите **любое произвольное имя модели**, укажите **Адрес сервиса (Base URL)** и **API-ключ** (для `Custom` ключ необязателен).
4. Нажмите **«Проверить подключение»**, затем **«Сохранить и включить»**. Настроенные провайдеры появятся в быстром переключателе в меню трея.

> API-ключи хранятся только локально в `config.json` (файл находится в `.gitignore` и не попадает в Git).

## Горячие клавиши

| Комбинация | Действие |
| :--- | :--- |
| `Ctrl+Alt+D` | Старт / стоп диктовки |
| `Ctrl+Alt+F` | Голосовое редактирование выделенного текста (нужна локальная SLM или облачная API-модель) |
| `Ctrl+Alt+T` | Всплывающий AI-анализ выделенного текста (нужна локальная SLM или облачная API-модель) |

Клик по значку в системном трее открывает панель управления и меню: переключение **TinyASR** / **Whisper (`large-v3-turbo`)**, **Спокойный режим (Calm Mode)**, журнал, перезапуск и аккуратный выход.

## Настройки (`config.json`)

При первом запуске `config.json` создаётся из шаблона `config.example.json` (файл находится в `.gitignore` и не попадает в Git). Если рядом есть старый `whisper-config.json`, настройки автоматически подхватываются и переносятся без удаления прежнего файла.

Основные параметры:
- `engine`: `"tinyasr"` (по умолчанию) или `"whisper"`
- `whisper.model`: `"large-v3-turbo"` (старые значения `"small"` / `"base"` вызывают предупреждение и заменяются на `"large-v3-turbo"`)
- `whisper.device` / `whisper.compute_type`: `"auto"` (автовыбор CUDA или CPU `int8`)
- `whisper.language`: `"ru"` (можно указать `"en"`, `"de"` и др.)
- `text_rules.spoken_punctuation`: словарь голосовых знаков препинания (ошибочные regex логируются и пропускаются)
- `text_rules.word_corrections` / `text_rules.project_terms`: ваши личные термины и замены (в шаблоне оставлены пустыми)
- `text_rules.hallucination_phrases`: список отсеиваемых фантомных фраз
- `post_processor.mode`: `"rules_only"` (Lite), `"slm"` (локальная Qwen 2.5) или `"cloud"` (облачная / кастомная API-модель)
- `post_processor.cloud`: активный `provider`, таймауты и настройки `api_key`, `model`, `base_url` по каждому провайдеру (удобно редактируются через окно настроек)
- `post_processor.n_threads`: `null` (авто: половина потоков процессора, без потолка 4)
- `post_processor.system_prompt`: свой промпт (пустая строка включает нейтральный встроенный)

Папку хранения настроек и логов можно переопределить через `--data-dir <путь>` или переменную окружения `DICTO_DATA_DIR`.

## Библиотека TinyASR (`tinyasr.dll`) и релизы

Библиотека собирается из [dkaraush/tinyasr](https://github.com/dkaraush/tinyasr) (Rust `c-api`). Готовая сборка `tinyasr.dll` для Windows x64 (из [релиза v2.0.0](https://github.com/JoeSvendsen/dicto/releases/tag/v2.0.0) с обязательной проверкой SHA-256) и веса (`en-ru-uk.tzf`, `silero_vad.onnx`) скачиваются автоматически при запуске `install.bat` — **устанавливать Rust и MSVC не нужно**.

Дополнительные варианты:
1. Положить собственную x64-сборку `tinyasr.dll` в `models/tinyasr/tinyasr.dll`, **или**
2. Передать свой проверенный адрес и контрольную сумму:
   ```powershell
   python setup_dicto.py --tinyasr-url <URL> --tinyasr-sha256 <SHA256>
   ```
   Загрузка без проверки SHA-256 запрещена, если не указан флаг `--allow-unverified-dll`.
3. Или собрать локально (если установлены Rust + MSVC + Git):
   ```powershell
   python setup_dicto.py --build-tinyasr
   ```

## Архитектура

```text
dicto/
├── app.py, constants.py, config.py, state.py, hardware.py, logging_setup.py
├── audio/        # запись (fade-out/padding, RMS), декодирование PyAV
├── asr/          # TinyAsrEngine, WhisperEngine (только large-v3-turbo), EngineManager
├── postprocess/  # UTF-8 правила, нейтральные промпты, LlamaCppBackend, облачные API, SmartPostProcessor
├── modes/        # Dictation, Voice Edit, AI Lookup (единый state-gate и буфер)
├── transcribe/   # потоковая расшифровка .txt/.md, IPC-сервер, CLI
├── ui/           # трей, оверлей, FloatingCardWindow, DashboardWindow, LLMSettingsDialog
└── platform/     # PlatformAdapter ABC, Win32Platform, контекстное меню Проводника
```

Запуск автотестов:
```powershell
.\venv\Scripts\python.exe -m pytest -q
```

## Устранение неполадок

- **Не найдена `tinyasr.dll`:** см. раздел выше; установщик очищает незавершённые `.part`-файлы и выводит точную инструкцию.
- **Voice Edit / AI Lookup сообщают, что ИИ отключён:** откройте **«Настройка моделей ИИ и облачных API»** (клик по кнопке ИИ-модели в Dashboard или трей → **«Модель ИИ» → «Настроить облачные ИИ…»**) и выберите локальную SLM или облачную модель по API (либо укажите `post_processor.mode: "slm"` / `"cloud"` в `config.json`).
- **Нет видеокарты / ошибки CUDA:** Dicto автоматически переходит на CPU (`int8` для Whisper, `n_gpu_layers=0` для Qwen 2.5). Проверить можно командой `python -m dicto --check`.

## Лицензия и благодарности

Лицензия MIT — см. [LICENSE](LICENSE). Проект вырос из `whisper-type` авторства **Daniel Gächter** (оригинальный копирайт MIT сохранён).

Используются [TinyASR](https://github.com/dkaraush/tinyasr), [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [Silero VAD](https://github.com/snakers4/silero-vad) и [Qwen 2.5](https://huggingface.co/Qwen) через `llama-cpp-python`.
