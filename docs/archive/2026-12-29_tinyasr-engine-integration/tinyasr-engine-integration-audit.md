# Forensic Audit Report: Интеграция TinyASR с горячим переключением (`c:\Projects\whisper-type`)

## 1. Executive Summary и маппинг `REQ-1..REQ-4`

Кодовая база уже имеет абстракцию `WhisperEngine` (`asr_engines.py:18-106`) и динамический `model_getter` в IPC-сервере (`ipc_server.py:31-38`). Однако внедрение `TinyAsrEngine` с горячим переключением упирается в 4 архитектурных блокера:

1. **`save_config()` активно удаляет ключ `"engine"`** (`whisper-dictate.py:865-866`) — нужно использовать выделенный ключ/секцию `"asr"` (или удалить устаревший `pop`).
2. **`file_transcriber.py` жёстко привязан к `faster-whisper`** (`file_transcriber.py:52-67`) — небезопасно разворачивает `.model` и хардкодит `"faster-whisper"` в `.md`-заголовке (`L77`).
3. **Гонка между горячим переключением и активной транскрибацией файла** — `model_lock` отпускается между сегментами и во время ожидания `live_event` (`file_transcriber.py:61-108`), нет флага активности файловой задачи.
4. **`WhisperEngine.unload()` не очищает кэш GPU** (`asr_engines.py:63-70`), а `load_model()`, `build_tray_menu()`, `btn_asr` в Dashboard и `eng_tag` в логах жёстко зашиты под Whisper.

## 2. Ключевые координаты в коде
- `asr_engines.py:18-110`: `WhisperEngine`, `load()`, `unload()`, `transcribe()`, синглтон `engine`.
- `whisper-dictate.py:790-897`: `load_config()`, `save_config()` (`L866: cfg.pop("engine", None)`), `update_tray_status_ready()`, `build_tray_menu()`.
- `whisper-dictate.py:1314-1564`: `RecordingOverlay._create_dashboard()`, `btn_asr` (`L1492`), `_dash_toggle_calm()` (`L1554`).
- `whisper-dictate.py:1569-1868`: `load_model()`, `start_recording()`, `stop_recording_and_transcribe()`, `_model_lock`, `_live_dictation_active`.
- `whisper-dictate.py:1871-1991`: 3 хоткей-воркера (`_toggle_dictation_worker`, `_toggle_voice_edit_worker`, `_toggle_ai_lookup_worker`).
- `ipc_server.py:29-200`: `FileTranscriptionServer`, `_worker_loop()` (`L162: model = self.model_getter()`).
- `file_transcriber.py:25-161`: `transcribe_file()` (`L52-58` разворачивание `.model`, `L77` заголовок `.md`, `L86-135` цикл сегментов).

## 3. Проверенные гипотезы и риски
- **Гонка с файловой транскрибацией (ПОДТВЕРЖДЕНА):** нужен флаг активности файловой задачи (`is_busy` / `_file_job_active`) + исключение TOCTOU между `model_getter()` и стартом `transcribe_file()`.
- **3 точки входа в живую запись:** `_toggle_dictation_worker`, `_toggle_voice_edit_worker`, `_toggle_ai_lookup_worker` должны проверять `_is_switching_engine`.
- **2 UI-точки переключения (Зеркало):** `build_tray_menu()` (с вызовом `tray_icon.update_menu()`) и `Dashboard.btn_asr` (через `root.after(0, ...)` без перезапуска процесса).
- **Fallback при старте:** запись в `whisper-error.log` в режиме `"a"` (не `"w"`), автоматический откат на `WhisperEngine` без перезаписи пользовательского выбора в конфиге, честное отображение реально загруженного движка в UI.
