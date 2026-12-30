# Тикет 08 (S8): UI, `dicto/app.py`, чистый shutdown и удаление 6 шимов
**Статус:** `pending`
**Требования:** `REQ-1`, `REQ-2`, `REQ-4`

## Цель
Вынести трей, оверлей, карточку AI Lookup и дашборд в `dicto/ui/`, собрать `dicto/app.py` и `dicto/__main__.py`, сжать `whisper-dictate.py` до тонкой обёртки (~20 строк, 0 import side-effects). Реализовать чистый `shutdown()` без `os._exit(0)` (`SHUTDOWN_TIMEOUT_SEC = 5.0`), убрать `small`/`base` из UI, провести ребрендинг `"Dicto"`. После миграции всех 17 тестов удалить все 6 корневых шимов (`register_context_menu.py`, `asr_engines.py`, `post_processor.py`, `file_transcriber.py`, `ipc_server.py`, `floating_card.py`).

## Целевые файлы
- `dicto/ui/__init__.py`, `tray.py`, `overlay.py`, `floating_card.py`, `dashboard.py`
- `dicto/app.py`, `dicto/__main__.py`
- `whisper-dictate.py` (тонкая обёртка)
- Удалить 6 шимов: `register_context_menu.py`, `asr_engines.py`, `post_processor.py`, `file_transcriber.py`, `ipc_server.py`, `floating_card.py`
- Финализировать миграцию всех 17 тестов + тест отсутствия шимов и тест `shutdown()`

## TDD-сценарии
- В трее и дашборде доступны только `tinyasr` и `whisper (large-v3-turbo)` (0 упоминаний `small`/`base`)
- `app.shutdown()` вызывает `ipc.stop()`, `unregister_all_hotkeys()`, `engine_manager.unload()`, `post_processor.unload()`, `guard.release()` без `os._exit`
- Импорт `whisper-dictate.py` не вызывает `os.chdir` и Win32
- Отсутствуют все 6 корневых шимов
- Полный AST-тест `tests/test_platform_boundary.py` проходит по всему `dicto/`

## Проверка
`.\venv\Scripts\python.exe -m pytest -q`
`.\venv\Scripts\python.exe -m dicto --check`
