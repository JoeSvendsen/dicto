# Single Living Implementation Plan: Рефакторинг и подготовка Dicto к открытой публикации

**Статус:** `[Hardened]`
**Дата:** `2026-12-30`
**Phase Slug:** `dicto-refactor-open-source`
**Целевой файл:** [dicto-opensource-refactoring-plan.md](file:///c:/Projects/whisper-type/docs/plans/dicto-opensource-refactoring-plan.md)
**Исходный замысел:** [dicto-opensource-refactoring.intent.md](file:///c:/Projects/whisper-type/docs/intents/dicto-opensource-refactoring.intent.md)
**Базовая линия тестов:** `.\venv\Scripts\python.exe -m pytest -q` → **127 passed, 23 subtests passed** (17 тестовых файлов)
**Рабочее пространство:** `c:\Projects\whisper-type`

---

## 0. Человеческое резюме для Gate 1 (СТРОГО без кода, имён файлов и англоязычного техжаргона)

### Что изменится для пользователя
- **Требование 1 (Полная перестройка и порядок):** Внутренняя логика программы разделится на независимые части (настройки, звук, распознавание речи, обработка текста, рабочие режимы, расшифровка файлов, окна), исчезнут дубли, починится искажённая кодировка русских голосовых команд и фраз-помех, выровняется поведение всех четырёх режимов и появится аккуратное закрытие с освобождением памяти — без потери текущих возможностей.
- **Требование 2 (Единый слой работы с системой):** Все обращения к текущей настольной системе (горячие клавиши, буфер обмена, звуковые сигналы, защита от повторного запуска, автозапуск, меню правой кнопки мыши, оформление и фокус окон) соберутся в одном изолированном месте.
- **Требование 3 (Работа с видеокартой и без неё):** Программа сама определит наличие подходящей видеокарты и без ошибок запустится как с видеокартой, так и только на процессоре; без видеокарты лишние пакеты для ускорения графики и тяжёлая языковая модель не понадобятся.
- **Требование 4 (Удаление лишних моделей):** Из выбора при установке и в настройках полностью исчезнут лишние облегчённые варианты старшей модели; останутся только лёгкий быстрый движок для процессора и старшая модель для компьютеров с видеокартой или дополнительных языков.
- **Требование 5 (Установка и инструкция для публикации):** Появятся единый сценарий установки и запуска (с автоподбором облегчённого или полного режима), чистый шаблон настроек без личных словарей и понятные инструкции на английском и русском языках.

### Что я додумал и какие ограничения добавил от себя (Вариант Б)
1. **Личные словари и сохранение прежнего запуска расшифровки:** Личные термины, замены слов, голосовые знаки препинания, помехи и инструкция постобработки выносятся из программы во внешний шаблон с нейтральными правилами по умолчанию; прежняя точка запуска расшифровки файлов сохраняется как тонкая обёртка для старых ярлыков — *можешь убрать или изменить*.
2. **Источник системной библиотеки лёгкого движка для открытого релиза:** Сейчас предлагаю ручную выкладку готовой сборки в раздел выпусков проекта с обязательной проверкой подлинности; скачивать по стороннему адресу без проверки подлинности разрешится только по явному подтверждению пользователя, а при недоступности файла установщик удалит неполные загрузки, покажет инструкцию и завершится с ошибкой (вместо этого можно настроить автоматическую сборку в хранилище проекта или оставить только ручной файл и сборку на месте) — *можешь изменить*.
3. **Поведение облегчённого режима без языковой модели:** Обычная диктовка продолжает чистить текст мгновенными встроенными правилами, а голосовое редактирование и всплывающий анализ вежливо предупреждают, что языковая модель отключена, и возвращаются в ожидание с сохранённым буфером обмена — *можешь убрать или изменить*.
4. **Старые настройки со снятой моделью и язык по умолчанию:** Если в ранее созданных настройках осталась удалённая модель, программа запишет предупреждение и переключится на старшую модель вместо остановки с ошибкой; язык распознавания старшей модели по умолчанию останется русским — *можешь изменить, например сделать жёсткую ошибку при старом значении*.
5. **Ожидание при закрытии программы:** При выходе фоновым задачам даётся до пяти секунд на аккуратное завершение, после чего выгружаются модели и освобождается память — *можешь изменить срок*.
6. **Смена внутренней метки защиты от повторного запуска:** Устаревшее немецкое название метки заменяется на нейтральное — из-за этого старая и новая версии не обнаружат друг друга при одновременном запуске (при этом внутреннее имя старой записи в меню проводника сохраняется, чтобы не плодить лишние пункты) — *можешь оставить старую метку или попросить переименовать запись в меню с очисткой прежней*.
7. **Установщик, настройки и запуск в один клик:** Рядом с установщиком добавится ярлык запуска в один клик; на компьютерах без видеокарты пакеты ускорения графики ставиться не будут; автозапуск и пункт в меню правой кнопки мыши включаются только по явному согласию пользователя; существующие настройки не перезаписываются, а старый файл настроек аккуратно читается и переносится — *можешь убрать или изменить*.

### Что сознательно НЕ делаем
- Не пишем готовые реализации под другие операционные системы (только общий интерфейс и текущая настольная система).
- Не подключаем облачные языковые модели (заметки по ним сохраняются на отдельный следующий этап).
- Не отправляем изменения во внешнее хранилище и не создаём публичную страницу проекта.
- Не переименовываем текущую папку проекта.
- Не вводим скрытых ограничений на длину текста, историю или число потоков обработки сверх настраиваемых параметров.

---

## 1. Трассировка требований `REQ-1..REQ-5` и границы

| REQ | Тип | Срезы | Mirror-Flows / параллельные ветки | Бизнес-проверка / тест |
|---|---|---|---|---|
| **REQ-1** | Изменение | S1, S3–S8 | 4 режима (`DICTATION`, `VOICE_EDIT`, `AI_LOOKUP`, `file_transcriber`) + 2 UI-точки (`tray`, `dashboard`/`floating_card`) + чистый shutdown | Все 4 режима работают после переноса в `dicto/`; UTF-8 пунктуация/галлюцинации/капитализация починены; гонка двух режимов не ломает состояние; выход вызывает `unload()` и `ipc.stop()` без `os._exit(0)`; `pytest` зелёный на **каждом** срезе S1..S10 |
| **REQ-2** | Новое | S2, S4, S6–S8 | `dicto/app.py`, `dicto/ui/floating_card.py`, `dicto/transcribe/cli.py`, `dicto/platform/win32_context_menu.py`, `dicto/asr/tinyasr.py` | Все 7 групп системных вызовов + `is_instance_running`, `show_alert`, `paste_into_window`, `capture_selected_text` покрыты `tests/test_platform_win32.py` и `tests/test_registry.py`; AST-тест `tests/test_platform_boundary.py` фиксирует 0 запрещённых импортов вне `dicto/platform/win32*.py` |
| **REQ-3** | Изменение | S1, S3–S5, S7, S9 | `Lite` (CPU-only, TinyASR + правила) и `Full` (CPU `[whisper,slm]` или GPU `[whisper,slm,cuda]`) | Без GPU/`torch`/CUDA приложение стартует без ошибок, `WhisperEngine(device="auto")` выбирает `("cpu", "int8")`, `SmartPostProcessor` передаёт `n_gpu_layers=0` (без бага `float("inf")`), `av` в базовых зависимостях, откат `1.5b → 0.5b` качает `0.5b` без `local_dir_use_symlinks`, отсутствие `faster-whisper` даёт warning и fallback `whisper → tinyasr` |
| **REQ-4** | Удаление | S1, S3, S4, S8, S9 | `config.json`, `WhisperEngine`, трей, дашборд, CLI установщика, `README*.md` | `small`/`base` отсутствуют во всех списках выбора; `WhisperEngine("small"|"base")` бросает `ValueError`; старый конфиг с `small`/`base` логирует warning и нормализуется к `large-v3-turbo` |
| **REQ-5** | Новое | S1, S9, S10 | Чистая установка с GPU (`Full`) и без GPU (`Lite`), 4 ветки `tinyasr.dll` | `tests/test_setup_dicto.py` и ручной проход `install.bat → setup_dicto.py → start_dicto.bat / python -m dicto --check`; при отсутствии `tinyasr.dll` — честная диагностика, 0 `.part`, ненулевой код выхода в `Lite`; существующий `config.json` сохраняется |

**Out of Scope:** готовые адаптеры macOS/Linux; облачные LLM API (`docs/plans/cloud-llm-*`); `git push` и создание публичного репозитория; CI автосборка релизов (если не запрошена в `UDN-1`).

---

## 2. Журнал устранения дельт критики (`D-01..D-09`)

| Дельта | Статус | Что изменено в плане | Срезы |
|---|---|---|---|
| `D-01` | `ACCEPTED` | В S1 добавлено обновление `.gitignore` (`config.json`, `whisper-config.json`, `dicto*.log`, `*.log`, `build/`, `dist/`, `*.egg-info/`); в §3.6/S3/S9 зафиксирован корень хранения (`app_dir` по умолчанию, override через `platform.get_app_data_dir`) и авточтение/миграция `whisper-config.json` | S1, S3, S9 |
| `D-02` | `ACCEPTED` / `USER_DECISION_NEEDED` (`UDN-2`) | В `PlatformAdapter` добавлены `is_instance_running(app_id) -> bool` (non-owning `OpenMutexW`) и `show_alert(title, message, level="info") -> None` (`MessageBoxW`); создан `dicto/constants.py` (`SINGLE_INSTANCE_MUTEX_NAME`, `STANDALONE_MUTEX_NAME`, `IPC_HOST`, `IPC_PORT`); в S4/S6 добавлены `load_engine_with_fallback`, `language` из конфига и ребрендинг `"Whisper-Type"` → `"Dicto"` | S1, S2, S4, S6 |
| `D-03` | `ACCEPTED` / `USER_DECISION_NEEDED` (`UDN-5`) | Имя теста исправлено на `tests/test_registry.py`; сохранены возвращаемый `int`, `MEDIA_EXTENSIONS` и ключ реестра `WhisperTranscribe` (если в будущем переименовывать — обязательная очистка старого ключа) | S2 |
| `D-04` | `ACCEPTED` | Корневые `register_context_menu.py`, `asr_engines.py`, `post_processor.py`, `file_transcriber.py`, `ipc_server.py`, `floating_card.py` на время S2–S7 остаются тонкими stateless re-export шимами на `dicto.*`; все 6 шимов удаляются единым шагом в S8 после миграции всех 17 тестов и `whisper-dictate.py`, с явной проверкой отсутствия | S2, S4–S6, S8, S10 |
| `D-05` | `ACCEPTED` / `USER_DECISION_NEEDED` (`UDN-1`) | Устранено противоречие между старыми п. 3 и п. 10 Варианта Б; проверка SHA-256 обязательна при автоскачивании `tinyasr.dll` (ручной `--tinyasr-url` без хеша требует `--allow-unverified-dll`); при недоступности — ненулевой код выхода в `Lite`, понятная инструкция, чистка `.part` | §0, §3.8, S9, §7 |
| `D-06` | `ACCEPTED` | В S1 добавлена полная таблица судьбы (`удалить / заменить / оставить / архивировать`) всех 13 позиций: `*.bak`, пустые `*.txt`, `hackernoon-article.md`, `reddit-post.md`, `latest_silero_models.yml`, `start_whisper.bat`, `whisper-dictate.bat`, `whisper-restart.bat`, `verify_whisper_engine.py`, `scratch_verify_cleaner.py`, `create-demo-gif.py`, `CLAUDE.md`, `docs/` | S1, S9, S10 |
| `D-07` | `ACCEPTED` | `setup_dicto.py` ставит `[whisper,slm]` на CPU-only `Full` и добавляет `[cuda]` только при NVIDIA GPU или `--cuda`; задана точная генерация `config.json` для `Lite` vs `Full`; runtime fallback `whisper → tinyasr` с предупреждением при отсутствии `faster-whisper` | §3.7, S4, S9 |
| `D-08` | `ACCEPTED` | Удалён `set_paste_settle_delay`, объявлены `paste_into_window()` и `capture_selected_text()`; AST-тест `test_platform_boundary.py` расширен (`win32api`, `win32con`, `keyboard`, `os.startfile`, `ctypes.WinDLL`); убран потолок `min(4, ...)` для `n_threads`; `time.sleep(0.5)` в `cli.py` заменён на exponential backoff с константой таймаута; добавлена валидация пользовательских regex; исправлен grep `small`/`base` в S10 | §3.3, S2, S3, S5, S6, S10 |
| `D-09` | `ACCEPTED` | Устранено дословное дублирование Варианта Б: в §0 оставлены 7 компактных пунктов чистым русским языком; в §7 приведён краткий реестр решений (`UDN-1..UDN-5` + влияние смены мьютекса + `DEFERRED`) | §0, §7 |

*(Отклонено/отложено вне скоупа: автосборка релизов CI — только через выбор `UDN-1`; облачные LLM `docs/plans/cloud-llm-*`; адаптеры не-Windows; `git push`.)*

---

## 3. Корневые причины и целевая архитектура `dicto/`

### 3.1. Корневые причины (кратко)

1. **Монолит и import side-effects:** `os.chdir(...)` ([whisper-dictate.py](file:///c:/Projects/whisper-type/whisper-dictate.py#L18)), Win32 mutex (`#L21-L25`), NVIDIA DLL patch (`#L28-L39`), `ctypes.windll.user32` выполняются при импорте → выносится в `dicto/platform/` и `dicto/app.py:main()`.
2. **Mojibake UTF-8 → CP1251** в `SPOKEN_PUNCTUATION`, `HALLUCINATION_PHRASES`, капитализации `r'([.!?]\s+)([a-zР°-СЏС‘])'` → перезапись в чистом UTF-8 + вынос в `config.example.json` + регрессионный тест.
3. **Личные словари и немецкие остатки** (`TryoTrix`, `Meeting Analyst`, `TSP`, `intent.md`, `Single Living Plan`, `Gemini 4 Argon`, `CLAUDE.md`, `RTX 4060`) в [whisper-dictate.py](file:///c:/Projects/whisper-type/whisper-dictate.py) и [post_processor.py](file:///c:/Projects/whisper-type/post_processor.py) → вынос в `config.example.json` и нейтральные базовые промпты.
4. **Hardcode CUDA** в [asr_engines.py](file:///c:/Projects/whisper-type/asr_engines.py) (`device="cuda", compute_type="int8_float16"`, `language="ru"`) → `dicto/hardware.py`, `device="auto"`, `language` из конфига.
5. **Блокеры CPU-only в постобработчике:** `get_free_vram_mb()` возвращает `float("inf")` без `torch`/CUDA; `SmartPostProcessor.initialize()` не передаёт `n_gpu_layers` (`0`/`-1`); скрытый потолок `min(4, ...)` на `n_threads`.
6. **Баг fallback `1.5b → 0.5b`:** `LlamaCppBackend.load()` игнорирует целевой файл, качает `self.filename` и передаёт устаревший `local_dir_use_symlinks=False`.
7. **Зависимость `av` в Lite** для `TinyAsrEngine.transcribe_file_segments()` → `av` в базовых `[project.dependencies]`.
8. **Утечки Win32 вне единого слоя** в 5 точках ([whisper-dictate.py](file:///c:/Projects/whisper-type/whisper-dictate.py), [floating_card.py](file:///c:/Projects/whisper-type/floating_card.py), [whisper-transcribe.py](file:///c:/Projects/whisper-type/whisper-transcribe.py), [register_context_menu.py](file:///c:/Projects/whisper-type/register_context_menu.py), [asr_engines.py](file:///c:/Projects/whisper-type/asr_engines.py)).
9. **Асимметрия Mirror-Flows и жёсткий выход:** `try_begin_mode` без лока только в `AI_LOOKUP`; `AI_LOOKUP` затирает буфер; `DICTATION` не использует общий clipboard/focus-слой; `VOICE_EDIT`/`AI_LOOKUP` не проверяют `enabled && is_ready`; `os._exit(0)` обходит `unload()`/`ipc.stop()`; слепой `time.sleep(0.5)` в `cli.py`.
10. **Невалидируемые пользовательские regex** → битый паттерн в конфиге роняет приложение вместо логирования и пропуска.
11. **Поставка `tinyasr.dll` без Rust/MSVC** → детерминированная цепочка с обязательным SHA-256 (§3.8).

### 3.2. Дерево целевых файлов

```text
c:\Projects\whisper-type\
├── dicto/
│   ├── __init__.py, __main__.py, app.py
│   ├── constants.py                # APP_NAME, mutex/IPC/model/timeout/backoff константы
│   ├── config.py                   # AppConfig, data_dir, миграция whisper-config.json, валидация regex и моделей
│   ├── state.py                    # AppState, DictationMode, контексты, DAG локов + Condition
│   ├── hardware.py                 # HardwareInfo, detect_hardware, resolve_whisper_device, resolve_slm_gpu_layers, probe_nvidia_smi
│   ├── logging_setup.py            # Файловые логи в <data_dir>/ без import side-effects
│   ├── audio/   {__init__, capture, decode}.py
│   ├── asr/     {__init__, base, tinyasr, whisper, manager}.py
│   ├── postprocess/ {__init__, rules, prompts, llm, processor}.py
│   ├── modes/   {__init__, common, dictation, voice_edit, ai_lookup}.py
│   ├── transcribe/ {__init__, file_transcriber, ipc_server, cli}.py
│   ├── ui/      {__init__, tray, overlay, floating_card, dashboard}.py
│   └── platform/ {__init__, base, win32, win32_context_menu}.py
├── whisper-dictate.py, whisper-transcribe.py   # тонкие CLI-обёртки (~20 строк)
├── setup_dicto.py, install.bat, start_dicto.bat
├── pyproject.toml, config.example.json, .gitignore, LICENSE
├── README.md, README.ru.md, CLAUDE.md
└── tests/ {fakes.py, test_*.py}                # 17 мигрированных + новые тесты
```

### 3.3. Контракт `dicto/platform/base.py`

Типы: `SoundCue`, `Point`, `Rect`, `CursorContext`, `ClipboardSnapshot`, `SingleInstanceGuard(Protocol)` (`release()`).
`PlatformAdapter(ABC)`:
- **Хоткеи:** `register_hotkey(hotkey, callback) -> Any`, `unregister_all_hotkeys() -> None`, `send_hotkey(shortcut) -> None`
- **Буфер и вставка:** `clipboard_copy(text, retries=5, initial_delay=0.02) -> bool`, `clipboard_paste(retries=5, initial_delay=0.02) -> Optional[str]`, `clipboard_has_text() -> bool`, `snapshot_clipboard() -> ClipboardSnapshot`, `restore_clipboard(snapshot) -> bool`, `paste_into_window(hwnd: Optional[int] = None) -> bool`, `capture_selected_text(timeout_sec: float = ...) -> Optional[str]` *(задержка Win32 paste-sync инкапсулирована внутри `win32.py`; `set_paste_settle_delay` удалён)*
- **Звуки:** `play_cue(cue: SoundCue) -> None`
- **Экземпляры и уведомления:** `acquire_single_instance(app_id: str) -> Optional[SingleInstanceGuard]`, `is_instance_running(app_id: str) -> bool` *(non-owning `OpenMutexW` + immediate `CloseHandle`)*, `show_alert(title: str, message: str, level: str = "info") -> None` *(`MessageBoxW`)*
- **Автозапуск и контекстное меню:** `is_autostart_enabled(app_name) -> bool`, `set_autostart(app_name, command, enabled) -> bool`, `is_context_menu_registered() -> bool`, `register_context_menu(python_exe: Path, script_path: Path) -> int`, `unregister_context_menu() -> None`
- **Окна и среда:** `get_foreground_window() -> int`, `set_foreground_window(hwnd) -> bool`, `attach_thread_input_and_focus(hwnd) -> bool`, `get_cursor_context() -> CursorContext`, `set_process_dpi_aware() -> None`, `apply_window_chrome(hwnd, *, topmost=False, no_activate=False, click_through=False, dark_titlebar=False) -> None`, `shared_lib_filename(stem: str) -> str`, `register_runtime_library_dirs(dirs: Sequence[Path]) -> None`, `get_app_data_dir(app_dir: Path) -> Path`, `open_path(path: Path) -> None`

`get_platform()` возвращает `Win32Platform()` на `sys.platform == "win32"`, иначе бросает `NotImplementedError`.

### 3.4. `dicto/constants.py`, состояние и DAG локов

`dicto/constants.py` (без внешних зависимостей — единый источник истины):
- `APP_NAME = "Dicto"`
- `SINGLE_INSTANCE_MUTEX_NAME = "Dicto_SingleInstance_Mutex"` *(см. `UDN-2`)*
- `STANDALONE_MUTEX_NAME = "Dicto_StandaloneTranscribe_Mutex"`
- `IPC_HOST = "127.0.0.1"` и `IPC_PORT = <текущий порт из ipc_server.py без изменения значения>`
- `IPC_READY_TIMEOUT_SEC`, `IPC_RETRY_INITIAL_DELAY_SEC`, `IPC_RETRY_MAX_DELAY_SEC` *(экспоненциальный backoff по `time.monotonic()` вместо `time.sleep(0.5)`)*
- `ALLOWED_WHISPER_MODELS = ("large-v3-turbo",)`, `DEFAULT_ENGINE_NAME = "tinyasr"`, `DEFAULT_WHISPER_MODEL = "large-v3-turbo"`, `DEFAULT_LANGUAGE = "ru"`
- `SHUTDOWN_TIMEOUT_SEC = 5.0`

**DAG локов в `AppState` (`dicto/state.py`):** `model_lock → engine_state_lock` и `recording_lock → engine_state_lock`; `model_lock ↔ recording_lock` запрещено; `post_processor._infer_lock` — листовой. `try_begin_mode(target)` атомарно проверяет и переводит `current_mode` под `recording_lock`, `finish_mode()` гарантированно сбрасывает в `IDLE` в `finally`. `EngineManager` (`dicto/asr/manager.py`) держит `begin_file_job()` / `switch_engine()` на `engine_state_cond` и включает `load_engine_with_fallback()` (если настроен `"whisper"`, но `faster-whisper` не установлен — пишет warning, фиксирует `engine_error_message` и безопасно переключается на `"tinyasr"`).

### 3.5. Stateless шимы до S8 (`D-04`)

В S2–S7 корневые модули (`register_context_menu.py`, `asr_engines.py`, `post_processor.py`, `file_transcriber.py`, `ipc_server.py`, `floating_card.py`) **не удаляются сразу**, а преобразуются в тонкие stateless re-export шимы (`from dicto.<module> import ...`, 0 глобального состояния, 0 логики, 0 Win32). Так `whisper-dictate.py` и ещё не мигрированные тесты остаются **100% зелёными на каждом срезе S1..S10**. В конце S8 (после миграции всех 17 тестов и сжатия `whisper-dictate.py`) все 6 шимов удаляются единым шагом с явной проверкой отсутствия. `tests/test_platform_boundary.py` сканирует строго `dicto/` (кроме `dicto/platform/win32*.py`).

### 3.6. Конфигурация, каталог данных, миграция и `.gitignore`

- **Каталог данных:** по умолчанию — корень проекта `app_dir` (без `os.chdir` на уровне импорта), с переопределением через `platform.get_app_data_dir(app_dir)` (CLI `--data-dir` / env `DICTO_DATA_DIR`). Логи пишутся в `<data_dir>/dicto.log` и `<data_dir>/dicto_crash.log`.
- **Порядок чтения конфига (`dicto/config.py`):** явный `--config` → `<data_dir>/config.json` → существующий `<data_dir>/whisper-config.json` (авточтение/миграция с warning без удаления старого файла; сохранение идёт в `<data_dir>/config.json`). Поддерживаются и старые плоские ключи (`engine_name`, `whisper_model`, `tinyasr_threads` и т.д.).
- **Валидация:** `whisper.model ∈ {"small", "base"}` (или вне `ALLOWED_WHISPER_MODELS`) → warning и нормализация к `"large-v3-turbo"` (`UDN-3`). Каждый пользовательский regex (`text_rules.spoken_punctuation` и др.) компилируется в `try/except re.error`: битый паттерн логируется и пропускается, не роняя программу.
- **`n_threads`:** в `post_processor.n_threads` по умолчанию `null` → `max(1, (os.cpu_count() or 2) // 2)` без потолка `min(4, ...)`.
- **Чистый шаблон `config.example.json`:** UTF-8, `word_corrections: {}`, `project_terms: []`, `system_prompt: ""`, `whisper.initial_prompt: ""`, `whisper.language: "ru"`, нейтральные русские `spoken_punctuation` и `hallucination_phrases` без личных токенов и `small`/`base`.
- **`.gitignore` (S1):** дополнить недостающими записями (сохраняя существующие): `config.json`, `whisper-config.json`, `dicto*.log`, `*.log`, `build/`, `dist/`, `*.egg-info/`.

### 3.7. Профили `pyproject.toml` и поведение `setup_dicto.py` (`D-07`)

- Базовые зависимости (**Lite**, без `torch`/CUDA): `numpy`, `sounddevice`, `pyperclip`, `pystray`, `Pillow`, `av`, `keyboard; sys_platform == "win32"`, `pywin32; sys_platform == "win32"` (границы версий снять из `pip freeze` в S1).
- Extras: `whisper = ["faster-whisper"]`, `slm = ["huggingface-hub", "llama-cpp-python"]`, `cuda = ["nvidia-cublas-cu12", "nvidia-cudnn-cu12"]`, `full = ["faster-whisper", "huggingface-hub", "llama-cpp-python", "nvidia-cublas-cu12", "nvidia-cudnn-cu12"]`, `dev = ["pytest"]`.
- **Установка пакетов и генерация `config.json` (существующий `config.json` НЕ перезаписывается):**
  - `Lite` (нет GPU или `--profile lite`): только base deps → `config.json`: `engine="tinyasr"`, `whisper.device="auto"`, `whisper.compute_type="auto"`, `whisper.language="ru"`, `post_processor.mode="rules_only"`, `post_processor.enabled=false`.
  - `Full` на CPU-only (`--profile full`, `has_cuda=False`, нет `--cuda`): ставит **`[whisper,slm]` (БЕЗ `[cuda]`)** и CPU wheel `llama-cpp-python` → `engine="tinyasr"` (или `"whisper"` при `--engine whisper`), `whisper.device="auto"`, `compute_type="auto"`, `post_processor.mode="slm"`, `post_processor.enabled=true` (если не передан `--no-slm`; в рантайме `n_gpu_layers=0`).
  - `Full` на NVIDIA GPU (`has_cuda=True` или `--cuda`): ставит **`[whisper,slm,cuda]`** и CUDA wheel `llama-cpp-python` → `engine="whisper"` (или `"tinyasr"` при `--engine tinyasr`), `whisper.device="auto"`, `compute_type="auto"`, `post_processor.mode="slm"`, `post_processor.enabled=true` (если не передан `--no-slm`).

### 3.8. Поставка `tinyasr.dll` и весов (`D-05`)

Атомарная запись `<file>.part → os.replace()` с обязательной очисткой `.part` в `finally` при ошибке/обрыве:
1. Веса `en-ru-uk.tzf` и `silero_vad.onnx`: переиспользовать если непустые, иначе скачать.
2. `tinyasr.dll`:
   - **3a:** Если валидный файл уже есть в `models/tinyasr/tinyasr.dll` — использовать.
   - **3b:** Автоскачивание выполняется **только** при наличии URL и закреплённого SHA-256 (манифест релиза проекта или `--tinyasr-url` + `--tinyasr-sha256`). Проверка SHA-256 **обязательна**. Пользовательский `--tinyasr-url` без `--tinyasr-sha256` отклоняется, пока явно не передан `--allow-unverified-dll`.
   - **3c:** При недоступности скачивания и наличии `cargo`+`rustc` — предложить (или с `--build-tinyasr` выполнить) сборку из `dkaraush/tinyasr` (`cargo rustc --release --features c-api --lib --crate-type cdylib`).
   - **3d:** Если библиотека не получена: удалить любые `.part`, вывести инструкцию (путь `models/tinyasr/tinyasr.dll`, x64, `dkaraush/tinyasr`, флаги `--tinyasr-url`/`--tinyasr-sha256`/`--allow-unverified-dll`) и завершить `setup_dicto.py` **ненулевым кодом выхода** в режиме `Lite` (и в любом профиле, где выбран `tinyasr`).

---

## 4. Радиус поражения и граничные случаи

| Слой | Граничные случаи |
|---|---|
| Конфиг / логи / `.gitignore` | Миграция `whisper-config.json` и плоских ключей; битый JSON или битый regex; неперезапись существующего `config.json`; override `--data-dir` |
| Аудио / ASR / Fallback | Нет микрофона; overflow; хвост `resample(None)`; откат `whisper → tinyasr` при отсутствии `faster-whisper`; отказ `small`/`base`; `active_file_jobs` во время `switch_engine` |
| Постобработка | `rules_only`; отсутствие `torch`/`llama_cpp`; нехватка VRAM без `float("inf")`; `1.5b → 0.5b` при отсутствии обоих файлов; `n_threads=None` |
| Режимы / Win32 / UI | Одновременные хоткеи; не-текстовый буфер в `AI_LOOKUP`; выключенная SLM в `VOICE_EDIT`/`AI_LOOKUP`; повторный запуск (`is_instance_running`); не-Windows (`NotImplementedError` + `FakePlatform`); закрытие без `os._exit(0)` |
| Установщик | Нет `nvidia-smi`; CPU-only `Full` без `[cuda]`; неверный SHA-256 или `--tinyasr-url` без хеша и без `--allow-unverified-dll`; обрыв сети с чисткой `.part` |
| БД / облачные API | **N/A** (отсутствуют, Out of Scope) |

---

## 5. Анти-заплаточная верификация (Anti-Patch Verification Table)

| Критерий | Оценка | Обоснование |
|---|---|---|
| 1. Устранение корневой причины | **PASS** | Исправлены mojibake, `device="cuda"` hardcode, `float("inf")` VRAM, `n_gpu_layers`, баг скачивания `0.5b`, `os._exit(0)`, import side-effects; шимы строго временные (удаляются в S8) |
| 2. Без магии, слепых `sleep()` и глушения ошибок | **PASS** | `time.sleep(0.5)` заменён на exponential backoff с `IPC_READY_TIMEOUT_SEC`; Win32 paste-sync инкапсулирован в `win32.py`; битые regex логируются и пропускаются; SHA-256 обязателен при автоскачивании |
| 3. Отсутствие скрытых лимитов | **PASS** | Удалён потолок `min(4, ...)` для `n_threads`; нет усечений текста/истории; таймаут закрытия `5.0 с` явно вынесен в §0 п. 5 |
| 4. Чистые границы и ноль дублей | **PASS** | Единый `dicto/constants.py`; расширенный AST-тест `dicto/`; `DummyPostProcessorBackend`/`FakePlatform` в `tests/fakes.py`; явная проверка удаления 6 шимов в S8; Вариант Б без дублей |
| 5. 100% трассировка `REQ-*` и Mirror-Flows | **PASS** | Все `REQ-1..REQ-5`, 4 режима, 2 UI-точки, профили `Lite`/`Full` и зелёный `pytest` на каждом срезе S1..S10 |

**Итог: 5/5 PASS**

---

## 6. Пошаговый вертикальный TDD-план (Tracer-Bullet Slices)

*(Цикл каждого среза: `RED → GREEN → REFACTOR`. Перед удалением файлов в S1/S8/S9 вывести `WARNING: POTENTIALLY DESTRUCTIVE ACTION REQUIRED`, проверить ссылки grep-поиском и `git status`.)*

- [ ] **Срез S1 — Инвентаризация, `.gitignore`, `pyproject.toml`, `config.example.json`, `dicto/constants.py`** (`REQ-1`, `REQ-3`, `REQ-4`, `REQ-5`, `D-01`, `D-02`, `D-06`)
  - **Таблица судьбы файлов корня и `docs/` (`D-06`):**

    | Путь / группа | Судьба | Причина / этап |
    |---|---|---|
    | `*.bak` | **Удалить** | Устаревшие резервные копии (S1) |
    | Пустые `*.txt` (размер 0 байт) | **Удалить** | Пустые временные файлы; непустые не трогать (S1) |
    | `hackernoon-article.md`, `reddit-post.md` | **Удалить** | Черновые/сторонние статьи, не относятся к коду Dicto (S1) |
    | `latest_silero_models.yml` | **Удалить** | Проверить grep-отсутствие ссылок в коде; лишний файл метаданных (S1) |
    | `start_whisper.bat`, `whisper-dictate.bat` | **Заменить** | Заменяются на `install.bat` / `start_dicto.bat` в S9; удалить старые батники после проверки (S9) |
    | `whisper-restart.bat` | **Удалить** | Устаревший перезапуск под старое имя процесса (S1 после grep-проверки) |
    | `verify_whisper_engine.py` | **Удалить** | Разовый скрипт диагностики; заменяется `python -m dicto --check` и `tests/` (S1) |
    | `scratch_verify_cleaner.py` | **Удалить** | Временный scratch-скрипт; покрывается тестами `dicto/postprocess/rules.py` (S1) |
    | `create-demo-gif.py` | **Архивировать** | Перенести в `docs/archive/` (или `scripts/` по желанию владельца) — убрать из корня (S1) |
    | `CLAUDE.md` | **Оставить** | Обновить пути/команды под `dicto/` в S10 |
    | `docs/prompts/`, `docs/audits/`, `docs/critiques/` | **Архивировать** | Перенести в `docs/archive/` (внутренние рабочие артефакты, не публичная дока) (S1) |
    | `docs/plans/cloud-llm-*` | **Оставить** | Отложенный этап Out of Scope (облачные LLM), не удалять |

  - **Создать/обновить:** `.gitignore` (`config.json`, `whisper-config.json`, `dicto*.log`, `*.log`, `build/`, `dist/`, `*.egg-info/`), `pyproject.toml` (сверить версии с `pip freeze`, `av` в base deps), `config.example.json`, `dicto/__init__.py`, `dicto/constants.py`, проверить `LICENSE` (MIT + Daniel Gächter).
  - **TDD:** `tests/test_config_and_packaging.py` — валидность JSON, ноль личных токенов и `small`/`base`, `av` в base deps, extras `[whisper,slm,cuda,full,dev]`, записи `.gitignore`, константы `dicto/constants.py`.
  - **Проверка:** `.\venv\Scripts\python.exe -m pytest -q`

- [ ] **Срез S2 — `dicto/platform/`, `tests/test_registry.py` и расширенный AST-тест** (`REQ-2`, `D-02`, `D-03`, `D-04`, `D-08`)
  - **Файлы:** `dicto/platform/{__init__,base,win32,win32_context_menu}.py`, `tests/fakes.py` (`FakePlatform`), `tests/test_platform_win32.py`, `tests/test_platform_boundary.py`; мигрировать **`tests/test_registry.py`** (сохранив возвращаемый `int`, `MEDIA_EXTENSIONS` и ключ `WhisperTranscribe`); корневой `register_context_menu.py` оставить stateless re-export шимом до S8.
  - **Контракты:** все методы §3.3 (включая `is_instance_running`, `show_alert`, `paste_into_window`, `capture_selected_text`, без `set_paste_settle_delay`).
  - **TDD:** non-owning `is_instance_running`, `acquire_single_instance`/`release`, `show_alert` levels, `snapshot_clipboard`/`restore_clipboard`, `shared_lib_filename("tinyasr") == "tinyasr.dll"`; AST-тест сканирует `dicto/` (кроме `dicto/platform/win32*.py`) и запрещает: `winreg`, `winsound`, `win32gui`, `win32process`, `win32clipboard`, `win32api`, `win32con`, `keyboard`, `os.startfile`, `ctypes.windll`, `ctypes.WinDLL`, а также module-level `os.chdir`.
  - **Проверка:** `.\venv\Scripts\python.exe -m pytest -q`

- [ ] **Срез S3 — `hardware.py`, `config.py`, `state.py`, `logging_setup.py`** (`REQ-1`, `REQ-3`, `REQ-4`, `D-01`, `D-08`)
  - **Файлы:** `dicto/{hardware,config,state,logging_setup}.py`, `tests/test_hardware.py`, `tests/test_state_concurrency.py`, расширить `tests/test_config_and_packaging.py`.
  - **TDD:** без `torch`/CUDA → `has_cuda=False`, `resolve_whisper_device("auto")==("cpu","int8")`, `resolve_slm_gpu_layers("auto")==0`; default `data_dir=app_dir` и override `get_app_data_dir`; авточтение/миграция `whisper-config.json` без удаления старого файла; `small`/`base` → warning + `"large-v3-turbo"`; битый пользовательский regex логируется и пропускается; конкурентный `state.try_begin_mode()`.
  - **Проверка:** `.\venv\Scripts\python.exe -m pytest -q`

- [ ] **Срез S4 — `dicto/audio/` и `dicto/asr/`** (`REQ-1..REQ-4`, `D-02`, `D-04`, `D-07`)
  - **Файлы:** `dicto/audio/{__init__,capture,decode}.py`, `dicto/asr/{__init__,base,tinyasr,whisper,manager}.py` (включая `load_engine_with_fallback`, `language` из конфига); мигрировать тесты `asr_engines` на `dicto.asr.*`; корневой `asr_engines.py` → stateless re-export шим до S8.
  - **TDD:** `WhisperEngine("small"|"base")` → `ValueError`; CPU-only `device="auto"` → `("cpu","int8")`; `shared_lib_filename`; отсутствие `faster-whisper` при `engine="whisper"` → warning + fallback на `"tinyasr"`; `EngineManager.switch_engine()` ждёт `active_file_jobs`; `resample(None)` в PyAV.
  - **Проверка:** `.\venv\Scripts\python.exe -m pytest -q`

- [ ] **Срез S5 — `dicto/postprocess/`** (`REQ-1`, `REQ-3`, `D-04`, `D-08`)
  - **Файлы:** `dicto/postprocess/{__init__,rules,prompts,llm,processor}.py`, перенос `DummyPostProcessorBackend` в `tests/fakes.py`; мигрировать тесты `post_processor` на `dicto.postprocess.*`; корневой `post_processor.py` → stateless re-export шим до S8.
  - **TDD:** UTF-8 русская пунктуация/галлюцинации/капитализация; пропуск битых regex; нейтральные промпты; `rules_only` с 0 вызовами LLM; `n_gpu_layers=0` на CPU (без `float("inf")`); откат `1.5b → 0.5b` качает `0.5b` без `local_dir_use_symlinks`; `n_threads=None` → `max(1, (os.cpu_count() or 2) // 2)` (проверить при >8 ядрах отсутствие потолка `4`).
  - **Проверка:** `.\venv\Scripts\python.exe -m pytest -q`

- [ ] **Срез S6 — `dicto/transcribe/` и обёртка `whisper-transcribe.py`** (`REQ-1..REQ-3`, `D-02`, `D-04`, `D-08`)
  - **Файлы:** `dicto/transcribe/{__init__,file_transcriber,ipc_server,cli}.py`, тонкий `whisper-transcribe.py` (~20 строк); мигрировать тесты `file_transcriber`/`ipc_server`/`whisper-transcribe`; корневые `file_transcriber.py` и `ipc_server.py` → stateless re-export шимы до S8.
  - **Ключевые правки `cli.py`:** `load_engine_with_fallback` из `dicto.asr.manager`, `language` из `dicto.config`, `SINGLE_INSTANCE_MUTEX_NAME`/`STANDALONE_MUTEX_NAME`/`IPC_HOST`/`IPC_PORT` из `dicto.constants`, `platform.is_instance_running()`/`show_alert()`, exponential backoff с `IPC_READY_TIMEOUT_SEC` вместо `time.sleep(0.5)`, ребрендинг `"Whisper-Type"` → `"Dicto"`.
  - **TDD:** чистый `ipc_server.stop()`, backoff с таймаутом при недоступном IPC, ребрендинг алертов/логов, 0 Win32-импортов в `dicto/transcribe/`.
  - **Проверка:** `.\venv\Scripts\python.exe -m pytest -q`

- [ ] **Срез S7 — `dicto/modes/` и паритет Mirror-Flows** (`REQ-1..REQ-3`)
  - **Файлы:** `dicto/modes/{__init__,common,dictation,voice_edit,ai_lookup}.py`; мигрировать `tests/test_ai_lookup.py`, `tests/test_voice_edit.py`, `tests/test_engine_config_and_fallback.py`, `tests/test_engine_switching.py` на `dicto.*` + `FakePlatform`.
  - **Правки:** единый `try_begin_mode`/`finish_mode`; `DICTATION` через `platform.clipboard_*` + `paste_into_window` + `attach_thread_input_and_focus`; `AI_LOOKUP` делает `snapshot_clipboard()` / `restore_clipboard()` (сохраняя не-текстовый буфер); `VOICE_EDIT` и `AI_LOOKUP` проверяют `enabled && is_ready` (в `rules_only` → `SoundCue.WARNING`, уведомление, возврат в `IDLE` с сохранённым буфером).
  - **Проверка:** `.\venv\Scripts\python.exe -m pytest -q`

- [ ] **Срез S8 — `dicto/ui/`, `dicto/app.py`, чистый shutdown и удаление всех 6 шимов** (`REQ-1`, `REQ-2`, `REQ-4`, `D-04`)
  - **Файлы:** `dicto/ui/{__init__,tray,overlay,floating_card,dashboard}.py`, `dicto/{app,__main__}.py`, тонкий `whisper-dictate.py` (~20 строк, 0 `os.chdir`/Win32 при импорте); мигрировать все оставшиеся из 17 тестов (вкл. `floating_card`).
  - **Ребрендинг:** `"Whisper-Type"` → `"Dicto"`; убрать `small`/`base` из трея и дашборда.
  - **Shutdown (без `os._exit(0)`):** `ipc_server.stop()` → join фоновых потоков до `SHUTDOWN_TIMEOUT_SEC` (`5.0 с`) → стоп аудио → `unregister_all_hotkeys()` → закрытие UI → `engine_manager.unload()` / `post_processor.unload()` → `single_instance_guard.release()` → return `0`.
  - **Единое удаление шимов (`D-04`):** после подтверждения, что ни один тест и ни одна обёртка не импортируют старые корневые модули, удалить все 6 шимов: `register_context_menu.py`, `asr_engines.py`, `post_processor.py`, `file_transcriber.py`, `ipc_server.py`, `floating_card.py`.
  - **TDD:** тест отсутствия 6 шимов в корне; тест `shutdown()`; тест импорта `whisper-dictate.py` без сайд-эффектов; полный AST-тест по `dicto/`.
  - **Проверка:** `.\venv\Scripts\python.exe -m pytest -q` и `.\venv\Scripts\python.exe -m dicto --check`

- [ ] **Срез S9 — `setup_dicto.py`, `install.bat`, `start_dicto.bat`** (`REQ-3..REQ-5`, `D-01`, `D-05`, `D-06`, `D-07`)
  - **Файлы:** `setup_dicto.py`, `install.bat`, `start_dicto.bat`, `tests/test_setup_dicto.py`; заменить/убрать `start_whisper.bat` и `whisper-dictate.bat` (проверив отсутствие ссылок).
  - **Функции:** `probe_nvidia_smi()`; `--profile auto|lite|full`, `--cuda`, `--engine`, `--no-slm`, `--autostart`, `--context-menu`, `--non-interactive`, `--tinyasr-url`, `--tinyasr-sha256`, `--allow-unverified-dll`, `--build-tinyasr`, `--data-dir`, `--verify`; пакеты и генерация `config.json` строго по §3.7 (не перезаписывая существующий, мигрируя `whisper-config.json`); `tinyasr.dll` строго по §3.8 (SHA-256, `--allow-unverified-dll`, ненулевой код выхода в `Lite`, чистка `.part`).
  - **TDD:** моки `subprocess`/сети/`probe_nvidia_smi` на все ветки: `Lite`, CPU-only `Full` (без `[cuda]`), GPU `Full` (с `[cuda]`), `--cuda`, отказ `small`/`base`, все 4 ветки `tinyasr.dll` (включая отказ без хеша, несовпадение хеша, `.part` cleanup, exit code != 0), сохранность `config.json` и миграция `whisper-config.json`.
  - **Проверка:** `.\venv\Scripts\python.exe -m pytest tests/test_setup_dicto.py -q`

- [ ] **Срез S10 — Двуязычная документация, `CLAUDE.md` и финальный аудит** (`REQ-5`, `D-04`, `D-06`, `D-08`)
  - **Файлы:** `README.md` (EN), `README.ru.md` (RU), обновление путей/команд в `CLAUDE.md`.
  - **Содержание README:** 4 режима, таблица `Lite vs Full` (включая CPU-only `Full`), быстрый старт `install.bat → start_dicto.bat`, хоткеи, кастомизация `config.json` (словарь, regex, `n_threads`, `--data-dir`), поставка/сборка `tinyasr.dll` и SHA-256 (инструкция публикации релиза), устранение неполадок, лицензия MIT и благодарности (Daniel Gächter, TinyASR, faster-whisper, Qwen).
  - **Финальная проверка:**
    1. `.\venv\Scripts\python.exe -m pytest -q` (127+ старых и все новые тесты зелёные)
    2. `.\venv\Scripts\python.exe -m dicto --check`
    3. Точный поиск `small`/`base` как имён моделей (regex `\bwhisper[_-]?model\b.*["'](small|base)["']|["'](small|base)["']` в `dicto/`, `config.example.json`, `setup_dicto.py`, `README*.md`, исключая `base.py`, `BaseLLMBackend`, `base_dir`, `base_url`) — 0 ложных совпадений и 0 остатков моделей; поиск личных токенов (`TryoTrix`, `Meeting Analyst`, `gemini четыре аргон`, `РґРІРѕ`) и прямых Win32-импортов вне `dicto/platform/win32*.py`; проверка отсутствия всех 6 корневых шимов.
    4. `git status --porcelain` (0 мусора; без `git push`).

---

## 7. Краткий реестр решений (`USER_DECISION_NEEDED` и `DEFERRED`)

*(Без дублирования текста §0 — здесь только техническая привязка решений, умолчаний и альтернатив.)*

| ID | Решение / умолчание в плане | Альтернатива / влияние | Связь с §0 |
|---|---|---|---|
| `UDN-1` | Поставка `tinyasr.dll` через ручной GitHub Release + pinned SHA-256; ручной `--tinyasr-url` без хеша требует `--allow-unverified-dll` (`D-05`) | Добавить GitHub Actions workflow автосборки или оставить только локальный файл / Cargo | §0 п. 2 |
| `UDN-2` | Смена мьютекса на `Dicto_SingleInstance_Mutex` (`D-02`) | Старая и новая версии не увидят друг друга при одновременном запуске; можно оставить прежнее имя мьютекса | §0 п. 6 |
| `UDN-3` | Устаревший `whisper.model ∈ {"small", "base"}` логирует warning и нормализуется к `"large-v3-turbo"` | Завершать запуск ошибкой (`ValueError`) при старом конфиге | §0 п. 4 |
| `UDN-4` | `VOICE_EDIT`/`AI_LOOKUP` в `rules_only` предупреждают и возвращают буфер; `SHUTDOWN_TIMEOUT_SEC = 5.0` | Скрывать хоткеи при отключённой SLM или изменить таймаут | §0 п. 3, 5 |
| `UDN-5` | Сохранить ключ реестра `WhisperTranscribe` (`D-03`), обёртку `whisper-transcribe.py`, `DEFAULT_LANGUAGE = "ru"`, дефолт `engine="whisper"` в GPU `Full` и `"tinyasr"` в `Lite`/CPU | Переименовать ключ с автоочисткой `WhisperTranscribe`, убрать обёртку, сменить язык или дефолтный движок | §0 п. 1, 4, 6, 7 |
| `DEFERRED` | Облачные LLM (`docs/plans/cloud-llm-*`), адаптеры macOS/Linux, CI-автосборка `tinyasr.dll`, `git push` | Отложено за пределы текущей фазы | §0 «Не делаем» |
