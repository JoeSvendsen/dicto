# Тикет 09 (S9): Умный установщик `setup_dicto.py` и батники запуска
**Статус:** `pending`
**Требования:** `REQ-3`, `REQ-4`, `REQ-5`

## Цель
Реализовать кросс-профильный установщик Windows (`setup_dicto.py`, `install.bat`, `start_dicto.bat`) с автодетектом GPU через `probe_nvidia_smi()`, профилями `Lite`, CPU-only `Full` (без `[cuda]`) и GPU `Full` (с `[cuda]`), генерацией `config.json` без перезаписи существующего и с миграцией `whisper-config.json`, поставкой `tinyasr.dll` с обязательным SHA-256 (`--allow-unverified-dll` для ручного URL без хеша, чистка `.part`, ненулевой код выхода в `Lite`). Заменить старые `start_whisper.bat` и `whisper-dictate.bat`.

## Целевые файлы
- `setup_dicto.py`, `install.bat`, `start_dicto.bat`
- `tests/test_setup_dicto.py`
- Удалить `start_whisper.bat`, `whisper-dictate.bat` (после проверки ссылок)

## TDD-сценарии
- Автовыбор `Lite` без GPU и `Full` с GPU
- CPU-only `Full` ставит `[whisper,slm]` без `[cuda]`, GPU `Full` ставит `[whisper,slm,cuda]`
- Отклонение `--whisper-model small`/`base`
- Все 4 ветки поставки `tinyasr.dll` (локальный reuse, download + SHA-256, отказ без хеша без `--allow-unverified-dll`, Cargo fallback / ошибка с чисткой `.part` и exit code != 0)
- Неперезапись существующего `config.json` и миграция `whisper-config.json`

## Проверка
`.\venv\Scripts\python.exe -m pytest -q`
