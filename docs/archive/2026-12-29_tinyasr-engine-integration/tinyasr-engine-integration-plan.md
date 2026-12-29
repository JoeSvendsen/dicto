# План реализации: Интеграция лёгкой модели распознавания речи TinyASR с переключением внутри диктовщика

> **Статус:** `[Hardened]`
> **Дата:** 2026-12-29
> **Slug фазы:** `tinyasr-engine-integration`
> **Базовый коммит:** не зафиксирован (в среде планировщика нет доступа к терминалу; зафиксировать через `git rev-parse HEAD` перед стартом Среза 1)
> **Режим:** TSP v2.1 — Single Living Implementation Plan (ждёт одобрения на Gate 1)

---

## 0. Человеческое резюме для Gate 1

### Что изменится для пользователей
- **REQ-1 (Локальная работа лёгкой модели):** Пользователь запускает диктовщик с активной моделью TinyASR и надиктовывает речь — программа полностью локально распознаёт слова на этом компьютере и вставляет готовый текст.
- **REQ-2 (Переключение между моделями внутри программы):** Пользователь выбирает TinyASR или Whisper прямо в меню у часов или на панели управления диктовщика — программа сразу переключается на выбранную модель без перезапуска.
- **REQ-3 (TinyASR по умолчанию):** Сразу после внедрения диктовщик запускается на лёгкой модели TinyASR, а при желании пользователь в любой момент переключается на Whisper.
- **REQ-4 (Единая модель для длинных файлов):** Когда пользователь запускает расшифровку длинного аудио- или видеофайла из контекстного меню, файл расшифровывается именно той моделью, которая сейчас выбрана в диктовщике (и то же правило действует, когда диктовщик выключен).

### Согласованные правила (уже утверждены тобой)
- Переключение между моделями работает на лету без перезапуска программы, а выбранная модель запоминается между запусками.
- При переходе с Whisper на TinyASR программа принудительно выгружает Whisper и очищает видеопамять, чтобы видеокарта сразу освобождалась.
- Если при запуске файлы лёгкой модели отсутствуют или повреждены, программа не падает, а автоматически запускается на Whisper с записью в журнал ошибок; во время записи фразы переключение блокируется до её окончания.
- Для TinyASR используется русско-английский региональный пакет в режиме полного контекста, а собранный модуль и файлы модели хранятся локально в папке программы, не попадающей в историю изменений.

### Допущения, ограничения и страховки от агента (Вариант Б)
*(Любой пункт ниже ты можешь убрать или изменить на Gate 1.)*
- **Блокировка смены модели во время расшифровки файла** — пока длинный аудио- или видеофайл расшифровывается из контекстного меню, переключить модель нельзя: программа показывает короткое уведомление и просит дождаться окончания, чтобы не оборвать обработку на середине. *Можешь убрать или изменить (например, поставить смену в очередь до окончания файла).*
- **Сохранение твоего выбора при аварийном старте** — если файлы лёгкой модели пропадут или окажутся повреждены, программа запустится на запасной модели и честно покажет именно её на экране и в меню у часов, но в настройках оставит выбранной лёгкую модель (в том числе при изменении любых других параметров вроде тихого режима), чтобы после восстановления файлов снова вернуться на неё автоматически. *Можешь убрать или изменить (например, сразу сохранять запасную модель как выбранную).*
- **Без ограничения на длину файла** — искусственного лимита на длительность записи или количество фраз нет. При расшифровке лёгкой моделью звук файла временно загружается в оперативную память (для двухчасового видео это около полугигабайта), а сразу после окончания память освобождается. *Можешь убрать или изменить (если хочешь лимит или предупреждение для сверхдлинных файлов).*
- **Русский и английский языки без украинского по умолчанию** — хотя региональный пакет поддерживает три языка, по умолчанию включаем русский и английский, чтобы не снижать точность на смешанной речи. *Можешь убрать или изменить (включить украинский язык прямо сразу).*

### Что сознательно НЕ делаем
- Потоковый вывод текста по словам прямо во время речи.
- Удаление Whisper или его существующих настроек.
- Подключение любых других языковых пакетов TinyASR кроме русско-английского регионального пакета.

---

## 1. Метаданные, якорь требований и таблица трассировки

### Якорь требований (REQ-1..REQ-4)
- **REQ-1 [Новое]:** Интегрировать лёгкую модель распознавания речи TinyASR в диктовщик с локальной сборкой компонента на этом компьютере.
- **REQ-2 [Новое]:** Добавить внутри диктовщика возможность по необходимости переключаться между моделью TinyASR и моделью Whisper.
- **REQ-3 [Изменение]:** Сразу после внедрения сделать модель TinyASR движком распознавания по умолчанию.
- **REQ-4 [Изменение]:** Использовать текущий выбранный в диктовщике движок (TinyASR или Whisper) также при транскрибации длинных аудио- и видеофайлов из контекстного меню.

### Границы (Out of Scope / Non-Goals)
- Нет потокового (partial/word-by-word) вывода текста во время речи.
- Whisper, его D-02 CUDA→CPU fallback и настройки не удаляются.
- Другие языковые пакеты TinyASR кроме `en-ru-uk` не добавляются.
- Поведение `cfg.pop("engine", None)` (D-05) в [whisper-dictate.py](file:///c:/Projects/whisper-type/whisper-dictate.py#L866) и совместимость [verify_whisper_engine.py](file:///c:/Projects/whisper-type/verify_whisper_engine.py#L45-L49) (D-01) не нарушаются.

### Таблица трассировки `REQ-1..REQ-4 → Срезы → Тесты`

| Требование | Вертикальные срезы | Параллельные ветки / Зеркальные сценарии | Бизнес-сценарий проверки (тест) |
| --- | --- | --- | --- |
| **REQ-1** [Новое] | Срез 1, Срез 2, Срез 3, Срез 7 | Живая диктовка через TinyASR; фильтрация галлюцинаций и пунктуация; локальная сборка `tinyasr.dll` (Rust ≥ 1.85, проверка экспортов DLL) и весов; изоляция негативных тестов при `panic = "abort"` | При активном `TinyAsrEngine` локальная сборка загружает `en-ru-uk.tzf` + `silero_vad.onnx`, освобождает локальные буферы если `tinyasr_load` копирует их, распознаёт русскую и английскую речь через `tinyasr_file_new`/`tinyasr_file_next`, возвращает сегменты `.text/.start/.end` и передаёт их в `filter_hallucinations` / `process_segments_and_punctuation` |
| **REQ-2** [Новое] | Срез 2, Срез 4, Срез 5, Срез 7 | Переключение из трея И с Dashboard (`btn_asr`); `Whisper → TinyASR` (с `empty_cache()`); `TinyASR → Whisper`; блокировка при `recording`, `_is_draining`, `_is_transcribing`, `_active_file_jobs > 0` и `_is_switching_engine`; защита всех 3 хоткей-воркеров **до** `capture_selected_text(cfg)` и откат при `start_recording(...) -> False`; одинарный и двойной сбой отката | Выбор движка в трее или клик по `btn_asr` меняет активный движок под `_model_lock` без перезапуска, пишет `configured_engine_name` в `"asr.engine"`, освобождает VRAM при уходе с Whisper; во время записи/дочитывания/расшифровки/переключения старт новых режимов и смена модели отклоняются без залипания UI; при двойном сбое отката приложение переходит в честный статус ошибки (`model = None`, `active_engine_name = None`) с возможностью повтора |
| **REQ-3** [Изменение] | Срез 2, Срез 3, Срез 5, Срез 6, Срез 7 | Первый запуск без секции `"asr"` в конфиге; запуск при отсутствующих/повреждённых файлах TinyASR (fallback на Whisper без перезаписи `configured_engine_name` даже при последующем сохранении `Calm Mode` / SLM); отложенная публикация `model` и реальный тег движка в `load_model()`; автономный `whisper-transcribe.py` | Пустой или новый конфиг инициализирует `TinyAsrEngine`; при отсутствии `tinyasr.dll`/`en-ru-uk.tzf`/`silero_vad.onnx` `load_model()` дописывает ошибку в `whisper-error.log` (append), не публикует недогруженную модель, стартует на `WhisperEngine`, логирует `WHISPER`, отображает `Whisper` в UI, а сохранение `Calm Mode` / SLM оставляет `"asr.engine": "tinyasr"` на диске |
| **REQ-4** [Изменение] | Срез 4, Срез 6, Срез 7 | Расшифровка файла через IPC при работающем диктовщике (с ожиданием на `Condition(_engine_state_lock)` и мгновенным освобождением до `transcribe_file()`); сброс хвоста `resampler.resample(None)` и `pcm.size == 0`; зеркальный сценарий `whisper-transcribe.py` (`run_standalone`) при выключенном диктовщике с чужого CWD; `.md`-отчёт с реальным именем движка | При выбранном `TinyASR` или `Whisper` файл расшифровывается именно активным движком (и в работающем приложении, и в standalone-режиме), хвост аудио не теряется, пустой PCM не вызывает падение, `.txt`/`.md` пишутся инкрементально с корректным полем «Модель», остановка сервера будит воркер через `notify_all()`, а `switch_engine()` не может выгрузить движок посреди обработки |

---

## 2. Технический аудит и корневые причины (Root Cause)

1. **Единственный жёстко зашитый движок и отсутствие очистки VRAM**
   - В [asr_engines.py](file:///c:/Projects/whisper-type/asr_engines.py#L18-L106) существует только `WhisperEngine`, нет обёртки над C API `tinyasr` и нет фабрики выбора движка.
   - В [asr_engines.py](file:///c:/Projects/whisper-type/asr_engines.py#L61-L69) `WhisperEngine.unload()` вызывает `gc.collect()`, но не очищает кэш видеопамяти PyTorch (`torch.cuda.empty_cache()`).
   - В [asr_engines.py](file:///c:/Projects/whisper-type/asr_engines.py#L110) определён синглтон `engine = WhisperEngine()`, проверяемый в [verify_whisper_engine.py](file:///c:/Projects/whisper-type/verify_whisper_engine.py#L45-L49), где также стоят явные запреты на `GigaAMEngine`, `EngineManager` и `BaseEngine`.

2. **Хардкод `WhisperEngine`, гонки жизненного цикла и залипание состояния в основном приложении**
   - `load_model()` в [whisper-dictate.py](file:///c:/Projects/whisper-type/whisper-dictate.py#L1569-L1601) жёстко создаёт `WhisperEngine`, **рано присваивает `model` (L1573) до завершения `load()`**, **хардкодит тег `WHISPER` (L1577)** и открывает `whisper-error.log` в режиме `"w"`, затирая историю ошибок.
   - `save_config()` в [whisper-dictate.py](file:///c:/Projects/whisper-type/whisper-dictate.py#L852-L870) содержит `cfg.pop("engine", None)` на [L866](file:///c:/Projects/whisper-type/whisper-dictate.py#L866) (инвариант D-05), поэтому верхнеуровневый ключ `"engine"` использовать нельзя. Кроме того, без разделения `configured_engine_name` и runtime `active_engine_name` сохранение любой несвязанной настройки (`Calm Mode`, SLM) во время аварийного fallback способно перезаписать выбор пользователя.
   - `build_tray_menu()` ([whisper-dictate.py](file:///c:/Projects/whisper-type/whisper-dictate.py#L883-L897)) не содержит элементов выбора движка, а `update_tray_status_ready()` ([whisper-dictate.py](file:///c:/Projects/whisper-type/whisper-dictate.py#L873-L880)) не вызывает `tray_icon.update_menu()`.
   - В `RecordingOverlay._create_dashboard()` ([whisper-dictate.py](file:///c:/Projects/whisper-type/whisper-dictate.py#L1314-L1536)) элемент `btn_asr` ([L1492](file:///c:/Projects/whisper-type/whisper-dictate.py#L1492)) — некликабельный `tk.Label`; индикатор статуса ([L1370](file:///c:/Projects/whisper-type/whisper-dictate.py#L1370)) учитывает только `recording` и `model is not None`, игнорируя `_is_switching_engine` и двойной сбой загрузки (`model is None`).
   - `stop_recording_and_transcribe()` ([whisper-dictate.py](file:///c:/Projects/whisper-type/whisper-dictate.py#L1686-L1868)) хардкодит `eng_tag = "WHISPER"` ([L1791](file:///c:/Projects/whisper-type/whisper-dictate.py#L1791)) и читает `model.name` без гарантии удержания `_model_lock`.
   - `start_recording()` ([whisper-dictate.py](file:///c:/Projects/whisper-type/whisper-dictate.py#L1638)) и 3 хоткей-воркера (`_toggle_dictation_worker`, `_toggle_voice_edit_worker`, `_toggle_ai_lookup_worker`) не проверяют `_is_switching_engine` и `model is None` до вызова `capture_selected_text(cfg)`; без возврата `bool` из `start_recording()` и очистки состояния залипают `_current_mode`, `_active_*_context` и цвет оверлея.
   - В переключении движков необходимо учитывать не только `recording`, но и флаги `_is_draining` и `_is_transcribing`, а также строгую иерархию `_recording_lock` / `_model_lock` / `_engine_state_lock`.

3. **Опасная распаковка `model.model`, хардкод заголовка отчёта и гонка IPC ↔ `switch_engine()`**
   - В [file_transcriber.py](file:///c:/Projects/whisper-type/file_transcriber.py#L51-L57) ветка `elif hasattr(model, "model") and getattr(model, "model", None) is not None` напрямую разворачивает внутренний `model.model` под контракт `faster-whisper`.
   - В [file_transcriber.py](file:///c:/Projects/whisper-type/file_transcriber.py#L72-L78) строка модели в `.md`-отчёте жёстко задана как `faster-whisper`.
   - В [ipc_server.py](file:///c:/Projects/whisper-type/ipc_server.py#L163-L184) воркер получает `model = self.model_getter()` на L165 и передаёт её в `transcribe_file()`, где `model_lock` освобождается между сегментами и во время паузы `live_event` ([file_transcriber.py](file:///c:/Projects/whisper-type/file_transcriber.py#L86-L108)). Без ожидания через `threading.Condition(_engine_state_lock)` и атомарной регистрации `_active_file_jobs += 1` `switch_engine()` может вызвать `tinyasr_free(m)` при живом `tinyasr_file *f` (**use-after-free segfault**), а ожидание под обычным `Lock` приводит к deadlock.

4. **Расхождение зеркального сценария**
   - `run_standalone()` в [whisper-transcribe.py](file:///c:/Projects/whisper-type/whisper-transcribe.py#L77-L96) при выключенном диктовщике напрямую создаёт `WhisperModel`, игнорируя выбранный движок в `whisper-config.json`.

5. **Особенности локальной Windows-сборки `dkaraush/tinyasr`**
   - Rust (`cargo`/`rustc`) пока не установлен в окружении Windows x64; репозиторий использует `edition = "2024"` (нужен **Rust ≥ 1.85**).
   - `Cargo.toml` может задавать `crate-type = ["rlib", "staticlib"]`, поэтому сборка `cdylib` требует проверки экспортов DLL (и fallback через правку локального клона в `%TEMP%` или `.def`).
   - Конфигурация `panic = "abort"` означает, что необработанная паника Rust мгновенно завершает процесс Python (негативные smoke-тесты требуют изоляции в подпроцессе).
   - Артефакты `tinyasr.dll`, `en-ru-uk.tzf`, `silero_vad.onnx` отсутствуют в `models/tinyasr/`.

---

## 3. Архитектурный дизайн и доказательство не-заплаточности

### Лестница минимализма (Minimalism Ladder)
1. **Пропустить лишнее:** не вводим абстрактную иерархию классов (`BaseEngine`, `EngineManager`), не создаём отдельный модуль конфигурации — переиспользуем `asr_engines.py`, `file_transcriber.py`, `ipc_server.py`.
2. **Переиспользовать существующее:** используем уже установленные в `venv` библиотеки `av` (PyAV) для декодирования аудио/видео в `16 kHz mono float32`, `torch` для очистки кэша CUDA, `huggingface_hub` (или `urllib`+`gzip` из stdlib) для скачивания весов, `ctypes`/`json`/`dataclasses`/`threading`/`subprocess` из stdlib.
3. **Не трогать чужое:** `filter_hallucinations` ([L673](file:///c:/Projects/whisper-type/whisper-dictate.py#L673)) и `process_segments_and_punctuation` ([L703](file:///c:/Projects/whisper-type/whisper-dictate.py#L703)) уже требуют только `.text`, `.start`, `.end` (опционально `.no_speech_prob`) — адаптируем выход `TinyAsrEngine` к `TranscriptSegment`, не меняя постобработку.

### Инженерные правила гигиены (вынесены из чернового Варианта Б)
Эти решения являются чистой технической гигиеной без нежелательных ограничений для пользователя:
- **Pre-flight проверка файлов до выгрузки Whisper** — при переходе `Whisper → TinyASR` отсутствие файлов ловится до выгрузки рабочей модели.
- **Блокировка старта записи во время смены модели** — защита от гонки, напрямую следующая из согласованного правила безопасного переключения.
- **Поиск файлов модели относительно папки программы** (`Path(__file__).resolve().parent`) — исправляет запуск из контекстного меню с любого диска/CWD.
- **Режим добавления (`"a"`) в `whisper-error.log`** с датой и временем — сохраняет историю сбоев.
- **Явная ошибка `ValueError` для видео без аудиодорожки** (отдельно от корректной обработки пустого аудиопотока `pcm.size == 0`).
- **Автоподбор потоков процессора (`tinyasr_threads = None`)** с возможностью переопределить целым числом в конфиге.
- **Клонирование и сборка исходников во временной папке `%TEMP%\tinyasr-build`** — не засоряет репозиторий.
- **Хранение параметров в отдельной секции `"asr"`** — обязательно для сохранения инварианта D-05 (`cfg.pop("engine", None)`).

### Контракты данных и модулей

#### A. Секция конфигурации в `whisper-config.json` (совместимость с D-05)
```json
{
  "...существующие настройки Whisper без изменений...": "...",
  "asr": {
    "engine": "tinyasr"
  }
}
```
Опциональные поля внутри `"asr"` (не обязательны, имеют чистые дефолты):
- `tinyasr_dir`: путь к папке артефактов; по умолчанию `Path(__file__).resolve().parent / "models" / "tinyasr"` (не зависит от CWD).
- `tinyasr_threads`: `Optional[int]`, по умолчанию `None` (**авто-выбор** `min(4, os.cpu_count() or 1)` либо штатный auto библиотеки). Целые значения (`0`, `1`, `2`, ...) **не** подменяются на auto, поскольку по `include/tinyasr.h` `0`/`1` могут означать однопоточный режим (точная семантика проверяется в Срезе 1). Некорректные отрицательные / нецелые значения логируются warning-ом и сбрасываются в `None`.
- `tinyasr_langs`: по умолчанию `"ru,en"` (точная строка формата подтверждается по `include/tinyasr.h` в Срезе 1).
- `tinyasr_beam`: по умолчанию `0` (дефолт библиотеки, уточняется в Срезе 1).

**Инвариант сохранения конфигурации (`D-08`):**
- `configured_engine_name: str` — сохранённый выбор пользователя (`"tinyasr"` или `"whisper"`), читается из `config["asr"]["engine"]` (дефолт `"tinyasr"`), меняется **только** при успешном явном переключении пользователем в `switch_engine()`.
- `active_engine_name: Optional[str]` — фактически работающий в памяти движок (`"tinyasr"`, `"whisper"` или `None` после двойного сбоя отката). Используется **только** для отображения в трее / `btn_asr`, проверки no-op и тега лога (`eng_tag`).
- `save_config()` **всегда** записывает `cfg["asr"]["engine"] = configured_engine_name` (сохраняя прочие ключи `"asr"` и выполняя `cfg.pop("engine", None)` на [L866](file:///c:/Projects/whisper-type/whisper-dictate.py#L866)) и **никогда** не подставляет `active_engine_name`. Поэтому переключение `Calm Mode`, SLM или любой другой настройки во время аварийного fallback на Whisper не затирает `"tinyasr"` на диске.

#### B. Публичный API [asr_engines.py](file:///c:/Projects/whisper-type/asr_engines.py)
С учётом [verify_whisper_engine.py](file:///c:/Projects/whisper-type/verify_whisper_engine.py#L45-L49) (запрещены `GigaAMEngine`, `EngineManager`, `BaseEngine`; обязательны `engine` и `WhisperEngine`):
- `DEFAULT_ENGINE_NAME = "tinyasr"`
- `DEFAULT_TINYASR_DIR = Path(__file__).resolve().parent / "models" / "tinyasr"`
- `@dataclass class TranscriptSegment`: `text: str`, `start: float`, `end: float`, `no_speech_prob: float = 0.0`
- `class WhisperEngine` (существующий, сохраняет все текущие атрибуты и D-02):
  - `model_label` property: `f"faster-whisper ({self.model_size}, {self.device})"`
  - `unload()`: фиксирует `was_cuda = (self.device == "cuda")`, удаляет `self.model`, вызывает `gc.collect()`, и если `was_cuda`, безопасно вызывает `torch.cuda.empty_cache()` (только если `torch.cuda.is_available()`, ошибки логируются как warning без падения).
  - `transcribe_file_segments(file_path, vad_filter=True, language="ru", cancel_event=None)` → `(segments_iter, total_duration)`: оборачивает `self.model.transcribe(...)`.
- `class TinyAsrEngine`:
  - `self.name = "tinyasr"`, `self.is_loaded = False`, **`self._handle = None`** (намеренно НЕ `self.model`, чтобы ни один legacy-код не попытался развернуть C-указатель!).
  - `model_label` property: `"TinyASR (en-ru-uk, VAD: Silero)"`
  - `validate_artifacts(model_dir) -> tuple[Path, Path, Path]`: проверяет наличие и ненулевой размер `tinyasr.dll`, `en-ru-uk.tzf`, `silero_vad.onnx` (используется и в `load()`, и для pre-flight проверки до выгрузки Whisper).
  - **Управление памятью C API (`ctypes`) и честная семантика выгрузки DLL (`D-05`, `D-06`):**
    - На Срезе 1 проверяются точные сигнатуры, calling convention (`CDLL`), формат `langs`, значение `beam`, семантика `tinyasr_set_threads(handle, threads)` для `0`/`1`/не вызывать и владение буферами `asr`/`vad` и строкой `tinyasr_file_next` в реальном `include/tinyasr.h` (и исходниках Rust).
    - При `load()`: локальные переменные `asr_bytes` и `vad_bytes` удерживаются на всё время вызова `tinyasr_load(asr, asr_len, vad, vad_len, err, err_len)`; проверяется `NULL` и декодируется буфер ошибки `err`. **Если `include/tinyasr.h` подтверждает, что `tinyasr_load` копирует данные внутрь Rust-структуры**, немедленно выполняется `del asr_bytes, vad_bytes` после возврата `tinyasr_load`, чтобы не дублировать веса в RAM. (Только если заголовок прямо указывает на хранение borrowed-указателей — буферы сохраняются на `self` до `unload()`.) Затем при `self.threads is not None` (или вычисленном auto-значении, уточнённом по `tinyasr.h`) вызывается `tinyasr_set_threads(handle, effective_threads)`. Для поиска соседних runtime-DLL на Windows используется `os.add_dll_directory` в контекстном менеджере.
    - При `unload()`: если `self._handle`, вызывает `tinyasr_free(self._handle)` — **именно это освобождает оперативную память весов модели, VAD-сессии и графа/буферов инференса**; затем сбрасывает `self._handle = None`, `self.is_loaded = False` и вызывает `gc.collect()`. **Явная оговорка (D-06):** `unload()` **не** полагается на `FreeLibrary` и не обещает выгрузку образа `tinyasr.dll` из адресного пространства процесса Windows (сброс Python-ссылки на `ctypes.CDLL` не гарантирует `FreeLibrary`, а выгрузка Rust-DLL с TLS небезопасна). Небольшой бинарный образ DLL остаётся загруженным и переиспользуется при повторном выборе TinyASR.
    - При декодировании файла (`_decode_audio_to_pcm16k(file_path, cancel_event)` — **`D-07`**): открывает файл через `with av.open(str(file_path)) as container:`. Если звукового потока нет (`not container.streams.audio`) — явное исключение `ValueError("Аудиодорожка не найдена в файле: ...")`. Ресемплирует через `av.AudioResampler(format="fltp", layout="mono", rate=16000)`, проверяя `cancel_event` на каждом кадре. **После завершения цикла кадров обязательно вызывает `resampler.resample(None)`** для сброса буферизованного хвоста (нормализуя возвращаемое значение PyAV — одиночный кадр или список — в итерацию кадров). Если итоговых чанков нет или итоговый **`pcm.size == 0`** (валидная дорожка нулевой длины/тишины) — возвращает `(np.zeros(0, dtype=np.float32), 0.0)` без падения `np.concatenate([])` и без вызова `tinyasr_file_new` на пустом буфере. Иначе собирает `np.ascontiguousarray(pcm, dtype=np.float32)`, `duration = pcm.size / 16000.0`.
    - Внутри `_iter_tinyasr_segments(pcm, langs, beam)`: при `pcm.size == 0` сразу завершает генератор (0 сегментов). Иначе удерживает `pcm` и `ctypes`-указатель в живых до `finally: tinyasr_file_free(f); del pcm`. На каждом шаге `tinyasr_file_next(f)` немедленно копирует C-строку в Python `bytes` → `str` (`ctypes.string_at(ptr).decode("utf-8")`) до следующего вызова `tinyasr_file_next` / `tinyasr_file_free`, парсит JSON-массив `[{"text", "start", "end"}, ...]` и последовательно `yield TranscriptSegment(...)`.
  - `transcribe(audio_data, duration, context=None) -> str`: преобразует `audio_data` в contiguous `np.float32` 16kHz mono (переиспользует `_iter_tinyasr_segments`), применяет `filter_hallucinations` и `process_segments_and_punctuation` при наличии в `context` (дефенсивная обработка `context=None`, как в D-04).
  - `transcribe_file_segments(file_path, vad_filter=True, language="ru", cancel_event=None)` → `(segments_iter, total_duration)`: декодирует файл через `_decode_audio_to_pcm16k`, возвращает генератор `_iter_tinyasr_segments` (или пустой `iter(())` при `pcm.size == 0`) и `total_duration`. (TinyASR использует встроенный `silero_vad.onnx`; при `vad_filter=False` поведение честно фиксируется в логе и по `tinyasr.h`.)
- `resolve_asr_config(config: Optional[dict] = None) -> dict`: нормализует `config.get("asr", {})`, возвращает `{"engine": "tinyasr"|"whisper", "tinyasr_dir": Path, "tinyasr_threads": Optional[int], "tinyasr_langs": str, "tinyasr_beam": int}`. При неизвестном значении `engine` логирует warning и возвращает `"tinyasr"`.
- `create_engine(config: Optional[dict] = None)`: единая фабрика (НЕ называть `EngineManager`!).
- `load_engine_with_fallback(config: Optional[dict], error_log_path: Optional[Path] = None, on_fallback=None)`: пытается загрузить выбранный движок; при сбое `tinyasr` дописывает запись с таймстампом в `whisper-error.log` (режим `"a"`), вызывает `on_fallback(err)` и загружает `WhisperEngine` **без мутации** `config["asr"]["engine"]`. Если не загрузился и `WhisperEngine` — пробрасывает/возвращает явный сбой (для обработки двойного отказа в `load_model()` и `whisper-transcribe.py`).
- `engine = WhisperEngine()` ([L110](file:///c:/Projects/whisper-type/asr_engines.py#L110)) остаётся без изменений ради D-01 и [verify_whisper_engine.py](file:///c:/Projects/whisper-type/verify_whisper_engine.py#L45-L49).

#### C. Диспетчеризация [file_transcriber.py](file:///c:/Projects/whisper-type/file_transcriber.py)
- Приоритет 1: если `callable(getattr(model, "transcribe_file_segments", None))` → вызов `model.transcribe_file_segments(str(media_path), vad_filter=vad_filter, language=language, cancel_event=cancel_event)`.
- Приоритет 2 (legacy compatibility для старых тестов / сырых `WhisperModel` / mock): существующая логика L51–67.
- Строка модели в `.md`-отчёте ([L72-L78](file:///c:/Projects/whisper-type/file_transcriber.py#L72-L78)): использует `getattr(model, "model_label", None)` с fallback на `f"faster-whisper (VAD: Silero, Язык: {language})"`.
- Цикл чтения сегментов ([L86-L108](file:///c:/Projects/whisper-type/file_transcriber.py#L86-L108)) без изменений сохраняет: инкрементальную запись `.txt`/`.md` с `flush()` + `os.fsync()`, `live_event` паузу, `cancel_event` маркер прерывания и `model_lock` вокруг каждого `next(segments_iter)`.

#### D. Протокол синхронизации (Строгий DAG локов + `Condition` — Zero Deadlock, Zero Use-After-Free)

**Неизменяемая иерархия захвата локов (ациклический граф `D-01`):**
- `_model_lock → _engine_state_lock` (разрешено: публикация/сброс ссылки `model` в `load_model`/`switch_engine`, снимок `model` + `eng_tag` в `stop_recording_and_transcribe`).
- `_recording_lock → _engine_state_lock` (разрешено: проверка допуска в `start_recording()` и `switch_engine()`).
- **`_model_lock` ↔ `_recording_lock` — ЗАПРЕЩЕНО в обе стороны!** (`_model_lock` никогда не захватывается внутри `_recording_lock`, и `_recording_lock` никогда не захватывается внутри `_model_lock`.)
- **`_engine_state_lock` — строгий лист:** внутри него запрещены `_model_lock`, `_recording_lock`, файловый/сетевой I/O, C API, PyAV, Tk и pystray.
- Создаётся **`_engine_state_cond = threading.Condition(_engine_state_lock)`**, защищающий `_is_switching_engine: bool` (на старте `True` до завершения `load_model()`), `_active_file_jobs: int`, `active_engine_name: Optional[str]` и O(1)-ссылку `model`. (В Срезе 5 перед правкой проверяются все существующие точки захвата `_model_lock` и `_recording_lock` в `whisper-dictate.py`, чтобы исключить скрытое обратное ребро.)

```mermaid
flowchart TD
    ML["Уровень 1A: _model_lock (load / unload / inference / next segment)"]
    RL["Уровень 1B: _recording_lock (recording / _is_draining / _is_transcribing)"]
    COND["Лист (Уровень 2): _engine_state_cond = Condition(_engine_state_lock)<br/>_is_switching_engine, _active_file_jobs, active_engine_name, model"]

    ML -->|"только O(1) снимок/публикация"| COND
    RL -->|"только O(1) допуск"| COND
    IPC["ipc_server._worker_loop()"] -->|"wait(!_is_switching_engine или stop) -> _active_file_jobs+=1 -> ВЫХОД из with cond"| JOB["transcribe_file() (finally: release_model -> notify_all)"]
```

**Точные сценарии синхронизации:**
1. **`ipc_server._worker_loop()` (`D-02`):**
   - `FileTranscriptionServer.__init__` ([ipc_server.py](file:///c:/Projects/whisper-type/ipc_server.py#L29-L51)) сохраняет полную совместимость со старым `model_getter` и получает опциональные `acquire_model(stop_event) -> Optional[Any]`, `release_model() -> None` и `engine_state_cond: Optional[threading.Condition] = None`.
   - `acquire_model(stop_event)` работает строго внутри `with _engine_state_cond:`:
     - `while not stop_event.is_set() and _is_switching_engine: _engine_state_cond.wait()`
     - Если `stop_event.is_set()` → `return None` (чистый выход при остановке).
     - Если `model is None` (т.е. `_is_switching_engine == False`, загрузка завершилась двойным отказом `D-06`!) → **`return None` без вечного ожидания**; воркер фиксирует понятную ошибку для задания и переходит к следующему.
     - Иначе: `_active_file_jobs += 1`, снимает локальную ссылку `acquired = model` и **немедленно выходит из `with _engine_state_cond:`** до вызова `transcribe_file(acquired, ...)`.
   - В `finally:` после `transcribe_file()` вызывается `release_model()`: под `_engine_state_cond` уменьшает `_active_file_jobs = max(0, _active_file_jobs - 1)` и при `0` вызывает `notify_all()`.
   - `FileTranscriptionServer.stop()` выставляет `self._stop_event.set()` и, если передан `engine_state_cond`, выполняет `with engine_state_cond: engine_state_cond.notify_all()` для мгновенного пробуждения воркера (без `sleep()` и magic-таймаутов).
   - `is_busy() -> bool`: для production использует общий `_active_file_jobs > 0` под `_engine_state_lock` (без split-brain), а в legacy-режиме с одним `model_getter` — собственный локальный счётчик сервера.

2. **`load_model()` (`D-04`, `D-06`):**
   - На входе (под `_engine_state_cond`): `_is_switching_engine = True`, `model = None`, `active_engine_name = None` (**не** публикует недогруженную модель на L1573!).
   - Под `_model_lock` (не внутри `_recording_lock`!): загружает в локальную переменную `loaded_engine` через `load_engine_with_fallback(...)`.
   - Успех (либо удачный fallback на Whisper): под `_engine_state_cond` публикует `model = loaded_engine`, `active_engine_name = loaded_engine.name` (не мутируя `configured_engine_name`!). Пишет в лог **фактический тег** `loaded_engine.name.upper()` (вместо хардкода `WHISPER` на L1577).
   - Двойной сбой (не загрузился ни основной движок, ни Whisper): `model = None`, `active_engine_name = None`, append-лог ошибки, уведомление и статус ошибки в трее и на панели управления.
   - В `finally:`: под `_engine_state_cond` выставляет `_is_switching_engine = False` и вызывает `notify_all()`. Затем обновляет UI через `root.after(0, ...)` и `tray_icon.update_menu()`.

3. **3 хоткей-воркера и `start_recording(...) -> bool` (`D-01`, `D-03`):**
   - Единый helper `_is_engine_ready_for_input() -> bool`: под `_engine_state_lock` проверяет `(not _is_switching_engine) and (model is not None)`.
   - В **ветке старта** каждого из 3 воркеров (`_toggle_dictation_worker`, `_toggle_voice_edit_worker`, `_toggle_ai_lookup_worker`):
     1. **ДО вызова `capture_selected_text(cfg)`** и ДО изменения `_current_mode`, `_active_*_context` и цвета оверлея: проверить `_is_engine_ready_for_input()`. При `False` — показать уведомление («Модель переключается» или «Модель недоступна»), ничего не менять и выйти.
     2. Вызвать `if not start_recording(...):` (защита от TOCTOU, если переключение началось между проверкой и захватом) → сбросить `_current_mode`, очистить `_active_*_context`, вернуть исходный цвет/состояние оверлея и выйти.
   - Внутри `start_recording(...) -> bool`: под `_recording_lock` → `_engine_state_lock` проверяет `not _is_switching_engine`, `model is not None`, `not recording`, `not _is_draining`, `not _is_transcribing`; при отказе возвращает `False` (и уведомляет при недоступном/переключаемом движке). При успехе переводит `recording = True` и возвращает `True` (при сбое открытия аудиопотока откатывает `recording = False` и возвращает `False`).
   - Ветка **остановки** уже идущей записи работает без блокировки на `_is_engine_ready_for_input()`.

4. **`stop_recording_and_transcribe()` (`D-04`):**
   - Внутри `_model_lock` одновременно снимает локальную ссылку `current_model = model`, вычисляет `eng_tag = getattr(current_model, "name", "whisper").upper()` (L1791) и вызывает `current_model.transcribe(...)` (не читая `model.name` вне `_model_lock`). Если `current_model is None` — чисто завершает транскрибацию с записью в лог и уведомлением без `AttributeError`.

5. **`switch_engine(target)` (фоновый daemon-поток, `D-01`, `D-06`, `D-08`):**
   - **Admission gate** (порядок строго `_recording_lock` → `_engine_state_lock`):
     - Если `recording` or `_is_draining` or `_is_transcribing` or `_active_file_jobs > 0` or `_is_switching_engine`: отказ + короткое уведомление, возврат `False`.
     - Если `target == active_engine_name` and `model is not None`: no-op, возврат `True`.
     - Зафиксировать `old_engine = model`, `prev_engine_name = active_engine_name`, выставить `_is_switching_engine = True`.
     - *(Замечание: повторный клик при `model is None` и `not _is_switching_engine` **разрешён**, чтобы пользователь мог вручную повторить загрузку после двойного сбоя `D-06`!)*
   - **Pre-flight** (вне локов): если `target == "tinyasr"`, вызвать `TinyAsrEngine.validate_artifacts(...)`. При ошибке: append в `whisper-error.log`, уведомление, сброс `_is_switching_engine = False` + `notify_all()` под `_engine_state_cond`; старый движок (если был) и `configured_engine_name` не тронуты.
   - **Выгрузка / загрузка под `_model_lock`** (вне `_recording_lock`!):
     - Под `_engine_state_cond` (порядок `_model_lock` → `_engine_state_lock`): `model = None`, `active_engine_name = None` (чтобы ни один читатель не увидел ссылку на выгружаемый объект).
     - Если `old_engine is not None`: вызвать `old_engine.unload()` (`tinyasr_free` освобождает RAM модели/VAD; у `WhisperEngine` дополнительно `torch.cuda.empty_cache()`).
     - Попытаться создать и загрузить `new_engine.load()`:
       - **Успех:** под `_engine_state_cond`: `model = new_engine`, `active_engine_name = target`, `configured_engine_name = target`.
       - **Сбой `new_engine.load()`:** append-лог, уведомление; **не** менять `configured_engine_name` на сломанный `target`. Если `prev_engine_name is not None` — попытаться загрузить `rollback_engine` для `prev_engine_name`:
         - *Откат успешен:* под `_engine_state_cond`: `model = rollback_engine`, `active_engine_name = prev_engine_name`.
         - *Двойной сбой отката (`D-06`):* под `_engine_state_cond`: `model = None`, `active_engine_name = None`. Append-критический лог, уведомление с просьбой проверить файлы/лог, UI переводится в явный статус ошибки («Ошибка модели» в трее и на панели управления).
   - **Сохранение конфига (вне всех локов):** только при успехе `new_engine.load()` вызвать `save_config()` (запишет `configured_engine_name`).
   - **`finally:`:** под `_engine_state_cond`: `_is_switching_engine = False`, `_engine_state_cond.notify_all()`. Обновить Dashboard через `root.after(0, ...)` и трей через `tray_icon.update_menu()`.

#### E. Матрица зеркальных сценариев (Mirror-Flows & Parallel Branches)
- Все 3 голосовых режима (`_toggle_dictation_worker`, `_toggle_voice_edit_worker`, `_toggle_ai_lookup_worker`) + `start_recording(...) -> bool`: единый pre-check до `capture_selected_text(cfg)` + откат при `False`.
- Оба канала переключения: меню в трее (`build_tray_menu` + `update_tray_status_ready`) и панель управления (`btn_asr` в `RecordingOverlay._create_dashboard`) вызывают один `switch_engine(target)` и отображают фактический `active_engine_name` (или статус ошибки при `None`).
- Оба канала файловой транскрибации: работающий диктовщик (`ipc_server.py` → `file_transcriber.py`) и закрытый диктовщик (`whisper-transcribe.py:run_standalone` → `load_engine_with_fallback` → `file_transcriber.py`).
- Оба направления переключения: `Whisper → TinyASR` и `TinyASR → Whisper`, плюс сбой на старте, одинарный сбой переключения и двойной сбой отката.
- Примечание по VRAM: `ctranslate2` освобождает свой CUDA-пул при удалении `WhisperModel` и `gc.collect()`, а `torch.cuda.empty_cache()` дополнительно сбрасывает кэш аллокатора PyTorch внутри процесса.

### Доказательство отсутствия заплаток и скрытых лимитов
- Нет `sleep()`-костылей и polling-циклов: ожидание IPC реализовано событием `threading.Condition(_engine_state_lock)` с `notify_all()` (включая `stop()` и завершение `load_model()`/`switch_engine()`).
- Нет произвольных `LIMIT N`, обрезания длинных аудиофайлов или потери хвоста аудио (`resampler.resample(None)` обязателен; `pcm.size == 0` обрабатывается безопасно).
- Нет подмены `tinyasr_threads = 0` на авто-выбор (`None` = авто, целые числа сохраняются явно по `include/tinyasr.h`).
- Нет тихого подавления ошибок и нет перезаписи `configured_engine_name` значением `active_engine_name` (даже при сохранении `Calm Mode` / SLM в fallback-режиме).
- Нет иллюзии `FreeLibrary` для `tinyasr.dll` (выгружается RAM модели/VAD через `tinyasr_free`).
- Нет нежелательной привязки к CWD при запуске из контекстного меню.

---

## 4. Радиус поражения (Blast Radius) и граничные случаи

| Слой | Затронут? | Детали / Граничные случаи |
| --- | --- | --- |
| Нативные артефакты (`models/tinyasr/`) | ДА | `tinyasr.dll`, `en-ru-uk.tzf`, `silero_vad.onnx` (в `.gitignore`); **Rust ≥ 1.85** (`edition = "2024"`); `crate-type = ["rlib", "staticlib"]` → проверка экспортов DLL и fallback через локальный клон в `%TEMP%` или `.def`; `panic = "abort"` → подпроцессная изоляция негативных тестов; образ DLL не выгружается через `FreeLibrary` |
| ASR-движки ([asr_engines.py](file:///c:/Projects/whisper-type/asr_engines.py)) | ДА | Проверка владения буферами в `tinyasr.h` (`del asr_bytes, vad_bytes` после `tinyasr_load`, если копируются); `tinyasr_threads: Optional[int] = None` vs `0`/`1`; `pcm` и копирование `tinyasr_file_next`; `tinyasr_free` освобождает RAM; `resampler.resample(None)` и `pcm.size == 0`; D-01 (`engine`, `WhisperEngine`, запрет имён); CPU/no-CUDA `unload()` |
| Конфигурация (`whisper-config.json`) | ДА | Разделение `configured_engine_name` и `active_engine_name`; `save_config()` всегда пишет `configured_engine_name` (проверено при переключении `Calm Mode` / SLM в fallback); D-05 (`cfg.pop("engine", None)`) |
| Основное приложение ([whisper-dictate.py](file:///c:/Projects/whisper-type/whisper-dictate.py)) | ДА | Ациклический DAG (`_model_lock`/`_recording_lock` → `_engine_state_cond`); `_is_draining` + `_is_transcribing` в `switch_engine()`; `start_recording(...) -> bool` + pre-check до `capture_selected_text(cfg)` и откат `_current_mode`/`_active_*_context`/оверлея во всех 3 воркерах; `load_model()` L1573/L1577; `stop_recording_and_transcribe()` L1791 внутри `_model_lock`; двойной сбой отката + статус ошибки и повтор; трей + `update_menu()` + кликабельный `btn_asr` + статус L1370; append-лог |
| Файловая транскрибация ([file_transcriber.py](file:///c:/Projects/whisper-type/file_transcriber.py)) | ДА | Видео без аудиодорожки (`ValueError`); валидный пустой/тихий поток (`pcm.size == 0`); сброс хвоста `resampler.resample(None)`; 1–2 часовое видео (~230–460 МБ `float32`, освобождается в `finally:`); `cancel_event`; заголовок `.md`; legacy-вызовы |
| IPC-сервер ([ipc_server.py](file:///c:/Projects/whisper-type/ipc_server.py)) | ДА | `Condition(_engine_state_lock)` с `stop()` → `notify_all()`; немедленный выход с ошибкой при `not _is_switching_engine and model is None` (D-06); освобождение `_active_file_jobs` в `finally:`; обратная совместимость с `model_getter` |
| Автономный запуск ([whisper-transcribe.py](file:///c:/Projects/whisper-type/whisper-transcribe.py)) | ДА | Запуск из контекстного меню с CWD на другом диске; fallback на Whisper при битых/отсутствующих файлах TinyASR; `unload()` в `finally:` |
| LLM-постобработка / промпты / AI-запросы | N/A | Контракт текста на выходе из `transcribe()` не меняется |
| Библиотека глобальных хоткеев / захват микрофона | N/A | Формат `audio_data` не меняется; добавлена только проверка `_is_engine_ready_for_input()` и возврат `bool` из `start_recording()` |
| База данных / миграции | N/A | В проекте нет БД |
| Фильтрация галлюцинаций и пунктуация | N/A | Контракт `.text`, `.start`, `.end`, `.no_speech_prob` полностью соблюдён |

---

## 5. Таблица Anti-Patch Verification (5/5 PASS)

| Критерий | Оценка | Обоснование |
| --- | --- | --- |
| 1. Устранена корневая причина, а не симптом | PASS | Введены `transcribe_file_segments`, `TinyAsrEngine._handle`, фабрика `create_engine`, разделение `configured_engine_name`/`active_engine_name`, ациклический DAG локов с `Condition(_engine_state_lock)` и `start_recording(...) -> bool` вместо точечных обходов |
| 2. Ноль скрытых лимитов и тихих урезаний | PASS | Нет лимитов длительности или сегментов; `resampler.resample(None)` сохраняет хвост аудио; `pcm.size == 0` не падает; `tinyasr_threads = None` (auto) отделён от `0`/`1`; все 4 пользовательских решения вынесены в Вариант Б |
| 3. Ноль гонок, `sleep()`-костылей и утечек памяти | PASS | Ожидание через `Condition.wait()`/`notify_all()` (без polling/`sleep`); проверены `_is_draining` и `_is_transcribing`; `_model_lock` защищает `unload/load` и снимок `model`/`eng_tag` (L1791); локальные `bytes` освобождаются после `tinyasr_load` (если копируются); `tinyasr_free` освобождает RAM (без иллюзии `FreeLibrary`); `pcm` освобождается в `finally:`; `empty_cache()` для CUDA |
| 4. Обратная совместимость и зеркальные сценарии | PASS | D-01 (`verify_whisper_engine.py`), D-02 (CUDA→CPU), D-04 (`context=None`), D-05 (`cfg.pop("engine", None)`), legacy `file_transcriber` и `ipc_server`, зеркальный `whisper-transcribe.py`, ранний прогон `test_asr_vad_parameters.py`, `test_file_transcriber.py`, `test_ipc_server.py` в Срезах 3, 4, 6 |
| 5. Полная трассируемость `REQ-1..REQ-4` и минимализм | PASS | Каждый срез и каждая закрытая дельта `D-01..D-08` привязаны к `REQ-*` и TDD-тесту; переиспользованы `av`, `torch`, `huggingface_hub` и stdlib; негативные smoke-тесты изолированы для `panic = "abort"` |

---

## 6. Журнал отработки критики (Critique Remediation Log)

> Все 8 дельт из [tinyasr-engine-integration-critique.md](file:///c:/Projects/whisper-type/docs/critiques/tinyasr-engine-integration-critique.md) учтены явно. Отклонённых/отложенных (`DEFERRED / REJECTED`) дельт нет — все находки лежат строго в рамках `REQ-1..REQ-4`.

| ID | Вердикт триажа | Суть замечания | Минимальное чистое исправление в плане | Срез / Проверка |
| --- | --- | --- | --- | --- |
| **D-01** | `ACCEPTED` | Пропущены `_is_draining`/`_is_transcribing`, нет `_model_lock` при `unload`/`load`, не задана иерархия локов | Зафиксирован ациклический DAG: `_model_lock → _engine_state_lock`, `_recording_lock → _engine_state_lock`, запрет `_model_lock ↔ _recording_lock`; admission gate проверяет `recording`, `_is_draining`, `_is_transcribing`, `_active_file_jobs`, `_is_switching_engine`; `unload`/`load` выполняются под `_model_lock` | Срез 5 (`tests/test_engine_switching.py`) |
| **D-02** | `ACCEPTED` | Deadlock при ожидании `!switching` под обычным leaf-lock | Введён `threading.Condition(_engine_state_lock)` с ожиданием по `_is_switching_engine`, проверкой `stop_event`, немедленным выходом при `model is None` и `notify_all()` в `load_model`/`switch_engine`/`stop`/`release_model`; выход из `with cond:` до `transcribe_file()` | Срез 4, Срез 5 (`tests/test_ipc_engine_guard.py`, `tests/test_ipc_server.py`) |
| **D-03** | `ACCEPTED` | Залипание `_current_mode`, `_active_*_context` и цвета оверлея при отказе `start_recording()` | `start_recording(...) -> bool`; единый pre-check `_is_engine_ready_for_input()` **до** `capture_selected_text(cfg)` во всех 3 хоткей-воркерах + полный откат режима/контекста/оверлея при возврате `False` | Срез 5 (`tests/test_engine_switching.py`) |
| **D-04** | `ACCEPTED` | Хардкод `WHISPER` в `load_model()` (L1577), ранняя публикация `model` (L1573), чтение `model.name` (L1791) вне `_model_lock` | В `load_model()` — локальная загрузка при `_is_switching_engine = True`, публикация `model` после `load()`, лог реального тега движка; в `stop_recording_and_transcribe()` — снимок `model` и `eng_tag` строго внутри `_model_lock` + защита от `model is None` | Срез 3 (`tests/test_engine_config_and_fallback.py`) |
| **D-05** | `ACCEPTED` | Windows-сборка: `edition = "2024"` (Rust ≥ 1.85), `crate-type = ["rlib", "staticlib"]`, `panic = "abort"`, освобождение `bytes` после `tinyasr_load`, `tinyasr_threads = None` vs `0`/`1` | Требование Rust ≥ 1.85, проверка экспортов DLL + fallback через `%TEMP%`-клон/`.def`, `subprocess`-изоляция негативных smoke-тестов, сверка копирования и `del asr_bytes, vad_bytes` после `tinyasr_load`, дефолт `tinyasr_threads: Optional[int] = None` с сохранением явных `0`/`1` | Срез 1, Срез 2 (`tests/test_tinyasr_native_smoke.py`, `tests/test_asr_engines.py`) |
| **D-06** | `ACCEPTED` | Двойной сбой отката в `switch_engine()` и иллюзия `FreeLibrary` для DLL | При двойном сбое: `model = None`, `active_engine_name = None`, сохранение `configured_engine_name`, статус ошибки в трее/Dashboard, разрешённый ручной повтор, мгновенный отказ IPC без зависания; честная формулировка про выгрузку RAM через `tinyasr_free` без обещания `FreeLibrary` | Срез 2, Срез 4, Срез 5 (`tests/test_engine_switching.py`, `tests/test_ipc_engine_guard.py`) |
| **D-07** | `ACCEPTED` | Поздний прогон существующих регрессионных тестов, отсутствие `resampler.resample(None)` и обработки `pcm.size == 0` | Обязательный `resampler.resample(None)` и безопасный пустой результат при `pcm.size == 0` (отдельно от `ValueError` при отсутствии аудиопотока); ранние прогоны `tests/test_asr_vad_parameters.py`, `tests/test_file_transcriber.py`, `tests/test_ipc_server.py` добавлены в Срезы 3, 4 и 6 | Срез 3, Срез 4, Срез 6 |
| **D-08** | `USER_DECISION_NEEDED` + `ACCEPTED` | Перегруженный «Вариант Б» в Разделе 0 и риск перезаписи `"asr.engine"` при сохранении настроек в fallback-режиме | `ACCEPTED`: разделены `configured_engine_name` и `active_engine_name` (`save_config()` всегда пишет `configured_engine_name`, тест с `Calm Mode`/SLM). `USER_DECISION_NEEDED`: Раздел 0 сокращён до 4 реальных пользовательских решений на чистом русском (блокировка при файле, сохранение выбора в fallback, без лимита длины, языки без украинского по умолчанию); остальные 8 технических пунктов перенесены в Раздел 3 без тихих потерь | Раздел 0, Раздел 3, Срез 3 (`tests/test_engine_config_and_fallback.py`) |

---

## 7. Пошаговый вертикальный TDD-план реализации

> Порядок строго последовательный. В каждом срезе: сначала тест (`RED`), затем минимальная чистая реализация (`GREEN`), затем локальный `REFACTOR` и прогон проверки (включая ранние регрессии в Срезах 3, 4, 6).

### Срез 1 — Локальная сборка `tinyasr.dll`, загрузка весов и дымовой контракт C API
**Покрывает:** `REQ-1`
**Целевые файлы:** `models/tinyasr/tinyasr.dll`, `models/tinyasr/en-ru-uk.tzf`, `models/tinyasr/silero_vad.onnx` (в `.gitignore`), `tests/test_tinyasr_native_smoke.py`
- [ ] Зафиксировать базовый коммит: `git rev-parse HEAD`.
- [ ] Убедиться, что установлены MSVC C++ Build Tools (`link.exe`) и **Rust ≥ 1.85** (`rustc --version` — требуется для `edition = "2024"`, `x86_64-pc-windows-msvc` через `rustup`).
- [ ] Склонировать `https://github.com/dkaraush/tinyasr` во временную папку `%TEMP%\tinyasr-build`, зафиксировать commit hash, **прочитать `Cargo.toml` и `include/tinyasr.h`** и сверить:
  - `crate-type` (если задан `["rlib", "staticlib"]` — проверить сборку `cdylib` и все экспорты!);
  - точные сигнатуры, calling convention (`CDLL`), формат `langs`, поведение `beam`;
  - семантику `tinyasr_set_threads(handle, threads)` для `0`, `1` и варианта без вызова (auto);
  - владение буферами `asr`/`vad` в `tinyasr_load` (копирует ли Rust байты внутрь) и указателем `tinyasr_file_next`.
- [ ] Собрать DLL: `cargo rustc --release --features c-api --lib --crate-type cdylib`. Проверить наличие всех экспортируемых функций (`tinyasr_load`, `tinyasr_set_threads`, `tinyasr_file_new`, `tinyasr_file_next`, `tinyasr_file_free`, `tinyasr_free`) через `dumpbin /exports` или `ctypes`. **Fallback (`D-05`):** если сборка или экспорты неполны — точечно дополнить `Cargo.toml` **только в `%TEMP%\tinyasr-build`** (`"cdylib"` и/или `.def` для линкера MSVC, либо минимальная C-обёртка вокруг `staticlib`) и повторно проверить экспорты. Скопировать `tinyasr.dll` (и соседние runtime-DLL, если созданы) в `c:\Projects\whisper-type\models\tinyasr\`.
- [ ] Скачать через `venv`-Python (`huggingface_hub` или `urllib`+`gzip`, без `curl`/`wget`) `en-ru-uk.tzf.gz` → распаковать в `models/tinyasr/en-ru-uk.tzf` и скачать `silero_vad.onnx` в `models/tinyasr/silero_vad.onnx`. Проверить ненулевые размеры и целостность.
- [ ] **RED:** Написать `tests/test_tinyasr_native_smoke.py`:
  - позитивный сценарий: загрузка `tinyasr.dll`, `tinyasr_load`, `tinyasr_set_threads`, прогон короткого RU+EN PCM 16kHz float32 через `tinyasr_file_new` → цикл `tinyasr_file_next` с немедленным копированием строки → `tinyasr_file_free` → `tinyasr_free`, проверка непустого JSON-массива с ключами `text`, `start`, `end`;
  - негативные сценарии (битые/усечённые буферы, невалидные аргументы): **строго в изолированном подпроцессе (`subprocess.run`)**, чтобы `panic = "abort"` в Rust не обрушил основной процесс pytest.
- [ ] **GREEN / REFACTOR:** Устранить расхождения сигнатур (если найдены в `tinyasr.h`), убедиться, что в `git status --porcelain` нет артефактов сборки и `models/tinyasr/` остаётся игнорируемым.
- **Проверка:** `venv\Scripts\python.exe -m pytest tests/test_tinyasr_native_smoke.py -v`

### Срез 2 — `TinyAsrEngine`, `TranscriptSegment`, фабрика `create_engine` и очистка VRAM в `WhisperEngine.unload()`
**Покрывает:** `REQ-1`, `REQ-3`
**Целевые файлы:** [asr_engines.py](file:///c:/Projects/whisper-type/asr_engines.py), `tests/test_asr_engines.py`
- [ ] **RED:** Написать `tests/test_asr_engines.py` на бизнес-сценарии:
  - `TinyAsrEngine.load()` удерживает локальные `asr_bytes` и `vad_bytes` во время вызова `tinyasr_load` и освобождает их после возврата (если в Срезе 1 подтверждено копирование), корректно передаёт `threads` (`None` → авто, `0`/`1`/N → явно по `tinyasr.h`), при отсутствующем/повреждённом файле кидает понятное исключение; атрибут `model` отсутствует (используется `_handle`).
  - `TinyAsrEngine.unload()` вызывает `tinyasr_free(self._handle)`, сбрасывает `_handle = None` и `is_loaded = False` (без попыток небезопасного `FreeLibrary`).
  - `TinyAsrEngine.transcribe(audio_data, duration, context=None)` и с `filter_hallucinations` / `process_segments_and_punctuation` передаёт `TranscriptSegment` (`.text`, `.start`, `.end`, `.no_speech_prob`), немедленно копирует строку из `tinyasr_file_next` и гарантированно вызывает `tinyasr_file_free` даже при исключении.
  - `WhisperEngine.unload()` при `device == "cuda"` вызывает `torch.cuda.empty_cache()` (через mock/monkeypatch); при `device == "cpu"` не падает и не инициализирует CUDA.
  - `resolve_asr_config({})` возвращает `"tinyasr"`, путь относительно `asr_engines.py`, и `tinyasr_threads: None`; явные `tinyasr_threads: 0` и `1` сохраняются без подмены на auto; неизвестное значение `engine` откатывается на `"tinyasr"`.
  - `create_engine(cfg)` возвращает `TinyAsrEngine` по умолчанию и `WhisperEngine` при `"asr": {"engine": "whisper"}` с сохранением параметров Whisper; `load_engine_with_fallback(...)` не мутирует `cfg`.
  - В `asr_engines` присутствуют `engine` и `WhisperEngine`, отсутствуют `GigaAMEngine`, `EngineManager`, `BaseEngine`.
- [ ] **GREEN:** Реализовать `TranscriptSegment`, `TinyAsrEngine`, `DEFAULT_ENGINE_NAME`, `DEFAULT_TINYASR_DIR`, `resolve_asr_config`, `create_engine`, `load_engine_with_fallback`, `model_label` и `empty_cache()` в `WhisperEngine.unload()`. Оставить `engine = WhisperEngine()` на [L110](file:///c:/Projects/whisper-type/asr_engines.py#L110).
- [ ] **REFACTOR:** Вынести единый helper `_iter_tinyasr_segments(...)` для `transcribe()` и `transcribe_file_segments()`.
- **Проверка:** `venv\Scripts\python.exe -m pytest tests/test_asr_engines.py -v && venv\Scripts\python.exe verify_whisper_engine.py`

### Срез 3 — Конфигурация `"asr"`, `configured_engine_name` vs `active_engine_name`, `load_model()` / L1791 и append-журнал
**Покрывает:** `REQ-1`, `REQ-3`
**Целевые файлы:** [whisper-dictate.py](file:///c:/Projects/whisper-type/whisper-dictate.py) (`load_config` [L793-L850](file:///c:/Projects/whisper-type/whisper-dictate.py#L793-L850), `save_config` [L852-L870](file:///c:/Projects/whisper-type/whisper-dictate.py#L852-L870), `load_model` [L1569-L1601](file:///c:/Projects/whisper-type/whisper-dictate.py#L1569-L1601) вкл. L1573 и L1577, `stop_recording_and_transcribe` [L1791](file:///c:/Projects/whisper-type/whisper-dictate.py#L1791)), `tests/test_engine_config_and_fallback.py`
- [ ] **RED:** Написать тесты:
  - Конфиг без секции `"asr"` загружается с дефолтом `"asr": {"engine": "tinyasr"}`, а `save_config()` сохраняет `"asr"` и по-прежнему удаляет верхнеуровневый `"engine"` (D-05).
  - `load_model()` во время загрузки держит `_is_switching_engine = True` и `model = None` (нет раннего присваивания L1573 до завершения `load()`!), а по завершении будит ожидающих через `Condition.notify_all()` и пишет в лог реальный тег движка (`"TINYASR"` или `"WHISPER"`, без хардкода L1577).
  - При отсутствии/порче файлов TinyASR `load_model()` дописывает ошибку с таймстампом в `whisper-error.log` (режим `"a"`, старые строки сохраняются!), запускает `WhisperEngine`, выставляет `active_engine_name = "whisper"` и оставляет `configured_engine_name = "tinyasr"`.
  - **Проверка `D-08`:** находясь в аварийном fallback (`configured_engine_name == "tinyasr"`, `active_engine_name == "whisper"`), переключить `Calm Mode` и SLM и вызвать `save_config()` → в `whisper-config.json` остаётся `"asr": {"engine": "tinyasr"}`, а UI по-прежнему видит `Whisper`.
  - В `stop_recording_and_transcribe()` (L1791) снимок `model` и `eng_tag` берутся **строго внутри `_model_lock`** (`"TINYASR"` / `"WHISPER"`), а при `model is None` функция чисто выходит с логом без `AttributeError`.
- [ ] **GREEN:** Разделить `configured_engine_name` и `active_engine_name`; обновить `save_config()` (писать строго `configured_engine_name`, сохраняя `cfg.pop("engine", None)` на [L866](file:///c:/Projects/whisper-type/whisper-dictate.py#L866)); перевести `load_model()` на `_engine_state_cond` + локальную загрузку через `load_engine_with_fallback` + реальный тег лога + `"a"` для `whisper-error.log`; защитить чтение `model` и `eng_tag` на [L1791](file:///c:/Projects/whisper-type/whisper-dictate.py#L1791) через `_model_lock`.
- [ ] **REFACTOR:** Проверить отсутствие прямых созданий `WhisperEngine()` в обход фабрики.
- **Проверка (включая раннюю регрессию `D-07`):** `venv\Scripts\python.exe -m pytest tests/test_engine_config_and_fallback.py tests/test_asr_vad_parameters.py -v`

### Срез 4 — Файловая транскрибация (PyAV с `resample(None)` и `pcm.size == 0`) и `Condition`-защита IPC
**Покрывает:** `REQ-4` (и безопасность `REQ-2`)
**Целевые файлы:** [asr_engines.py](file:///c:/Projects/whisper-type/asr_engines.py), [file_transcriber.py](file:///c:/Projects/whisper-type/file_transcriber.py), [ipc_server.py](file:///c:/Projects/whisper-type/ipc_server.py), `tests/test_file_transcriber_engines.py`, `tests/test_ipc_engine_guard.py`
- [ ] **RED:** Написать тесты:
  - `TinyAsrEngine.transcribe_file_segments(...)` декодирует медиафайл через `av` в 16kHz mono `float32`, **вызывает `resampler.resample(None)`** для сброса хвоста аудио (не теряя последние сэмплы!), кидает `ValueError` при видео без аудиодорожки, корректно возвращает пустой итератор и `duration = 0.0` при валидной пустой/тихой дорожке (`pcm.size == 0`, без `np.concatenate` crash и без вызова `tinyasr_file_new`), прерывается по `cancel_event`, держит `pcm` живым до `tinyasr_file_free` в `finally:` и освобождает его.
  - `file_transcriber.transcribe_file()` для `TinyAsrEngine` **не** разворачивает `model.model`, вызывает `transcribe_file_segments(...)`, пишет реальную метку движка в `.md`-заголовок, сохраняет инкрементальную запись с `flush()`/`fsync()`, паузу по `live_event`, маркер прерывания по `cancel_event` и `model_lock` вокруг `next(segments_iter)`.
  - `file_transcriber.transcribe_file()` для `WhisperEngine` и для сырого `WhisperModel`/mock работает без регрессий и пишет `faster-whisper`.
  - `FileTranscriptionServer` (`D-02`):
    - ждёт на `Condition(_engine_state_lock)` пока `_is_switching_engine == True`, **выходит из `with cond:` до входа в `transcribe_file()`**, атомарно увеличивает `_active_file_jobs` и сбрасывает в `finally:` даже при исключении;
    - при вызове `server.stop()` пробуждается немедленно через `notify_all()` без зависания и без `sleep()`;
    - при `not _is_switching_engine and model is None` (двойной сбой `D-06`) немедленно фиксирует ошибку задания и **не** зависает навечно;
    - полностью обратно совместим со старым `model_getter`.
- [ ] **GREEN:** Реализовать `_decode_audio_to_pcm16k` (с `resampler.resample(None)` и `pcm.size == 0`) и `transcribe_file_segments` в `asr_engines.py`; обновить диспетчеризацию и `.md`-заголовок в [file_transcriber.py](file:///c:/Projects/whisper-type/file_transcriber.py#L51-L78); добавить `acquire_model` / `release_model` / `engine_state_cond` и `is_busy()` в [ipc_server.py](file:///c:/Projects/whisper-type/ipc_server.py#L29-L51) и [L163-L200](file:///c:/Projects/whisper-type/ipc_server.py#L163-L200).
- [ ] **REFACTOR:** Проверить закрытие `av.container` контекстным менеджером и освобождение больших `pcm`-буферов (`del pcm`) в `finally:`.
- **Проверка (включая ранние регрессии `D-07`):** `venv\Scripts\python.exe -m pytest tests/test_file_transcriber_engines.py tests/test_ipc_engine_guard.py tests/test_file_transcriber.py tests/test_ipc_server.py -v`

### Срез 5 — Переключение движков на лету, DAG блокировок, 3 хоткей-воркера, трей и кликабельный Dashboard
**Покрывает:** `REQ-2`, `REQ-3`
**Целевые файлы:** [whisper-dictate.py](file:///c:/Projects/whisper-type/whisper-dictate.py) (`_engine_state_cond`, `_recording_lock`, `_model_lock`, `switch_engine`, `_is_engine_ready_for_input`, 3 хоткей-воркера, `start_recording` [L1638](file:///c:/Projects/whisper-type/whisper-dictate.py#L1638), `update_tray_status_ready` [L873-L880](file:///c:/Projects/whisper-type/whisper-dictate.py#L873-L880), `build_tray_menu` [L883-L897](file:///c:/Projects/whisper-type/whisper-dictate.py#L883-L897), `RecordingOverlay._create_dashboard` [L1314-L1536](file:///c:/Projects/whisper-type/whisper-dictate.py#L1314-L1536), статус [L1370](file:///c:/Projects/whisper-type/whisper-dictate.py#L1370), `btn_asr` [L1492](file:///c:/Projects/whisper-type/whisper-dictate.py#L1492)), `tests/test_engine_switching.py`
- [ ] Перед правкой проверить все существующие вхождения `_model_lock` и `_recording_lock` в `whisper-dictate.py`, чтобы гарантировать отсутствие ребра `_model_lock ↔ _recording_lock` (`D-01`).
- [ ] **RED:** Написать `tests/test_engine_switching.py`:
  - `switch_engine()` отказывает с уведомлением при каждом из условий: `recording == True`, **`_is_draining == True`**, **`_is_transcribing == True`**, `_active_file_jobs > 0` (`ipc_server.is_busy()`), `_is_switching_engine == True`.
  - Для **всех 3 хоткей-воркеров** (`_toggle_dictation_worker`, `_toggle_voice_edit_worker`, `_toggle_ai_lookup_worker`):
    - при `_is_switching_engine == True` или `model is None` **`capture_selected_text(cfg)` НЕ вызывается**, `_current_mode`, `_active_*_context` и цвет оверлея не меняются;
    - в TOCTOU-сценарии, когда `start_recording(...)` возвращает `False`, `_current_mode`, `_active_*_context` и цвет оверлея чисто откатываются к исходному состоянию;
    - остановка уже активной записи не блокируется.
  - `Whisper → TinyASR`: при отсутствующих артефактах `Whisper` не выгружается; при наличии артефактов строгий порядок под `_model_lock`: сброс ссылки → `old.unload()` (с `empty_cache()`) → `new.load()` → публикация `model` / `active_engine_name` / `configured_engine_name` → `save_config()`; при сбое `new.load()` — откат на `WhisperEngine` без перезаписи `configured_engine_name`.
  - `TinyASR → Whisper`: выгрузка `TinyASR` (`tinyasr_free`), загрузка `Whisper`, сохранение `"asr.engine": "whisper"` только после успеха; при сбое — откат на `TinyASR`.
  - **Двойной сбой отката (`D-06`):** `new.load()` и откат на `prev_engine_name` оба падают → `model is None`, `active_engine_name is None`, `configured_engine_name` не изменён, в трее и на Dashboard отображается статус ошибки, запись и IPC отказываются чисто (без зависания), а повторный вызов `switch_engine()` **разрешён**.
  - Трей и `btn_asr` отражают фактический `active_engine_name`, `update_tray_status_ready()` вызывает `tray_icon.update_menu()`, `btn_asr` кликабелен (`cursor="hand2"`), статус L1370 отображает переключение и ошибку.
  - Многопоточный стресс-тест: параллельные вызовы `ipc_server._worker_loop()`, `stop_recording_and_transcribe()` и `switch_engine()` завершаются без deadlock и без use-after-free.
- [ ] **GREEN:** Внедрить `_engine_state_cond`, подключить `acquire_model` / `release_model` / `engine_state_cond` к `FileTranscriptionServer`, реализовать фоновый `switch_engine()` с соблюдением DAG и двойным откатом, обновить `start_recording(...) -> bool`, 3 хоткей-воркера, меню трея, `update_tray_status_ready()`, `btn_asr` и статус L1370 (все UI-обновления через `root.after(0, ...)`).
- [ ] **REFACTOR:** Вынести общий pre-check/откат старта для 3 хоткей-воркеров без дублирования.
- **Проверка:** `venv\Scripts\python.exe -m pytest tests/test_engine_switching.py -v`

### Срез 6 — Зеркальный сценарий: автономная транскрибация (`whisper-transcribe.py`) при выключенном диктовщике
**Покрывает:** `REQ-3`, `REQ-4` (Mirror Flow)
**Целевые файлы:** [whisper-transcribe.py](file:///c:/Projects/whisper-type/whisper-transcribe.py#L77-L96), `tests/test_standalone_transcribe.py`
- [ ] **RED:** Написать тесты:
  - При выключенном диктовщике `run_standalone()` читает `whisper-config.json` (относительно папки скрипта, даже при CWD на другом диске), вызывает `load_engine_with_fallback(...)` и передаёт полученный движок (`TinyASR` по умолчанию или `Whisper`, если выбран) в `transcribe_file(...)`.
  - При отсутствии файлов TinyASR в standalone-режиме происходит fallback на `WhisperEngine` с append-записью в `whisper-error.log` без перезаписи `"asr.engine"`.
  - В `finally:` вызывается `engine.unload()`.
- [ ] **GREEN:** Заменить хардкод `WhisperModel` в `run_standalone()` ([L77-L96](file:///c:/Projects/whisper-type/whisper-transcribe.py#L77-L96)) на чтение конфига рядом со скриптом + `load_engine_with_fallback(...)` + `transcribe_file(...)` + `engine.unload()` в `finally:`.
- [ ] **REFACTOR:** Проверить единообразие уведомлений и лог-файла с основным приложением.
- **Проверка (включая регрессии `D-07`):** `venv\Scripts\python.exe -m pytest tests/test_standalone_transcribe.py tests/test_asr_vad_parameters.py tests/test_file_transcriber.py tests/test_ipc_server.py -v`

### Срез 7 — Сквозная интеграционная проверка и приёмочный чек-лист
**Покрывает:** `REQ-1`, `REQ-2`, `REQ-3`, `REQ-4`
- [ ] Прогнать полный набор тестов и проверок синтаксиса:
  - `venv\Scripts\python.exe -m py_compile asr_engines.py file_transcriber.py ipc_server.py whisper-dictate.py whisper-transcribe.py`
  - `venv\Scripts\python.exe verify_whisper_engine.py`
  - `venv\Scripts\python.exe -m pytest tests/ -v`
- [ ] Проверить чистоту репозитория: `git status --porcelain` (нет случайных исходников сборки, `models/tinyasr/` в `.gitignore`).
- [ ] Ручная приёмочная проверка (E2E):
  1. Первый запуск диктовщика → активен `TinyASR` в меню у часов и на панели управления; короткая RU+EN диктовка вставляется корректно; в логе `TINYASR`.
  2. Переключение на `Whisper` через панель управления и через меню у часов → работает без перезапуска; диктовка работает; после перезапуска выбран `Whisper`.
  3. Переключение `Whisper → TinyASR` → проверить в `nvidia-smi`, что видеопамять освобождается сразу.
  4. Расшифровка медиафайла из контекстного меню при работающем диктовщике (сначала на `TinyASR`, затем на `Whisper`) → проверить заголовок «Модель» в `.md`, отсутствие обрыва последних слов записи и что попытка переключить движок во время обработки блокируется с уведомлением.
  5. Выключить диктовщик и запустить расшифровку из контекстного меню с другого диска → файл обрабатывается выбранным в конфиге движком.
  6. Временно переименовать `models/tinyasr/en-ru-uk.tzf`, запустить диктовщик → запускается на `Whisper`, в `whisper-error.log` дописана ошибка с таймстампом, трей и панель показывают `Whisper`. Переключить `Calm Mode` и убедиться, что в `whisper-config.json` **осталось** `"asr": {"engine": "tinyasr"}`. Вернуть имя файла и убедиться, что следующий запуск снова стартует на `TinyASR`.
