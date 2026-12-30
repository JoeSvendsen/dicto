# Тикет 06 (S6): Расшифровка файлов, IPC-сервер и CLI (`dicto/transcribe/`)
**Статус:** `pending`
**Требования:** `REQ-1`, `REQ-2`, `REQ-3`

## Цель
Перенести транскрибацию файлов, IPC-сервер и CLI в `dicto/transcribe/`, сжать `whisper-transcribe.py` до тонкой обёртки (~20 строк). Использовать `dicto.constants`, `dicto.config`, `dicto.asr.manager.load_engine_with_fallback`, `platform.is_instance_running()` / `show_alert()`, exponential backoff с `IPC_READY_TIMEOUT_SEC`, ребрендинг `"Dicto"`. Корневые `file_transcriber.py` и `ipc_server.py` оставить stateless re-export шимами до S8.

## Целевые файлы
- `dicto/transcribe/__init__.py`, `file_transcriber.py`, `ipc_server.py`, `cli.py`
- `whisper-transcribe.py` (тонкая обёртка)
- `file_transcriber.py`, `ipc_server.py` (stateless re-export шимы)
- Миграция `tests/test_file_transcriber.py`, `tests/test_ipc_server.py`, `tests/test_ipc_engine_guard.py`, `tests/test_standalone_transcribe.py`

## TDD-сценарии
- Чистый `ipc_server.stop()` без висящих потоков и сокетов
- Exponential backoff с таймаутом вместо `time.sleep(0.5)` при недоступном IPC
- Использование `is_instance_running` и `show_alert` через `PlatformAdapter`, 0 прямых Win32-импортов
- Ребрендинг `"Whisper-Type"` → `"Dicto"`

## Проверка
`.\venv\Scripts\python.exe -m pytest -q`
