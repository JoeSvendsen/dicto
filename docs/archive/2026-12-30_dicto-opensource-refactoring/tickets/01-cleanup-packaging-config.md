# Тикет 01 (S1): Чистка репозитория, упаковка и чистый шаблон настроек
**Статус:** `pending`
**Требования:** `REQ-1`, `REQ-3`, `REQ-4`, `REQ-5`

## Цель
Подготовить чистый фундамент открытого репозитория: обновить `.gitignore`, создать `pyproject.toml` с профилями (`av` в базовых зависимостях), чистый UTF-8 шаблон `config.example.json` без личных данных и `small`/`base`, `dicto/__init__.py` и `dicto/constants.py`, а также убрать/архивировать мусорные файлы по таблице S1.

## Целевые файлы
- `.gitignore` (обновить)
- `pyproject.toml` (создать, сверить версии с `pip freeze`)
- `config.example.json` (создать)
- `dicto/__init__.py`, `dicto/constants.py` (создать)
- `LICENSE` (проверить сохранение MIT + Daniel Gächter)
- `tests/test_config_and_packaging.py` (создать)
- Чистка/архивация по таблице S1 (сохранить `docs/plans/cloud-llm-*`, `CLAUDE.md`, `start_whisper.bat`, `whisper-dictate.bat` до S9)

## TDD-сценарии
- Валидность JSON `config.example.json` и отсутствие личных токенов (`TryoTrix`, `Meeting Analyst`, `TSP`, `intent.md`, `Single Living Plan`, `Gemini 4 Argon`)
- Отсутствие `small`/`base` в `config.example.json` и `dicto/constants.py`
- Наличие `av` в базовых зависимостях `pyproject.toml` и extras `whisper`, `slm`, `cuda`, `full`, `dev`
- Наличие `config.json`, `whisper-config.json`, `dicto*.log`, `build/`, `dist/`, `*.egg-info/` в `.gitignore`

## Проверка
`.\venv\Scripts\python.exe -m pytest -q`
