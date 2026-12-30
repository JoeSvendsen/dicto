# Тикет 02 (S2): Изолированный слой `dicto/platform/` и AST-тест границы
**Статус:** `pending`
**Требования:** `REQ-2`

## Цель
Выделить единый контракт `PlatformAdapter` и его Windows-реализацию (`win32.py`, `win32_context_menu.py`), включая `is_instance_running`, `show_alert`, `paste_into_window`, `capture_selected_text`. Корневой `register_context_menu.py` оставить тонким stateless re-export шимом до S8.

## Целевые файлы
- `dicto/platform/__init__.py`, `base.py`, `win32.py`, `win32_context_menu.py` (создать)
- `register_context_menu.py` (превратить в stateless re-export шим)
- `tests/fakes.py` (`FakePlatform`)
- `tests/test_platform_win32.py`, `tests/test_platform_boundary.py` (создать)
- `tests/test_registry.py` (мигрировать на `dicto.platform.win32_context_menu`, сохранить возвращаемый `int`, `MEDIA_EXTENSIONS`, ключ `WhisperTranscribe`)

## TDD-сценарии
- `is_instance_running` (non-owning `OpenMutexW`), `acquire_single_instance` / `release`
- `show_alert` с уровнями `info` / `warning` / `error`
- `snapshot_clipboard` / `restore_clipboard` (текст и не-текстовый буфер)
- `shared_lib_filename("tinyasr") == "tinyasr.dll"` на win32
- AST-тест сканирует `dicto/` (кроме `dicto/platform/win32*.py`) и запрещает: `winreg`, `winsound`, `win32gui`, `win32process`, `win32clipboard`, `win32api`, `win32con`, `keyboard`, `os.startfile`, `ctypes.windll`, `ctypes.WinDLL`, а также module-level `os.chdir`

## Проверка
`.\venv\Scripts\python.exe -m pytest -q`
