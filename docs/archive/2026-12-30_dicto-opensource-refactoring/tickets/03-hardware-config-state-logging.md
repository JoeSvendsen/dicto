# Тикет 03 (S3): Железо, конфигурация, состояние и логирование
**Статус:** `pending`
**Требования:** `REQ-1`, `REQ-3`, `REQ-4`

## Цель
Реализовать `dicto/hardware.py` (автодетект GPU/CPU без обязательного `torch`), `dicto/config.py` (авточтение/миграция `whisper-config.json`, нормализация `small`/`base` → `large-v3-turbo`, валидация пользовательских regex), `dicto/state.py` (строгий DAG локов и атомарный `try_begin_mode`/`finish_mode`) и `dicto/logging_setup.py` (без import side-effects).

## Целевые файлы
- `dicto/hardware.py`, `dicto/config.py`, `dicto/state.py`, `dicto/logging_setup.py`
- `tests/test_hardware.py`, `tests/test_state_concurrency.py`
- Расширить `tests/test_config_and_packaging.py`

## TDD-сценарии
- Без `torch`/CUDA → `has_cuda=False`, `resolve_whisper_device("auto") == ("cpu", "int8")`, `resolve_slm_gpu_layers("auto") == 0`
- Авточтение/миграция `whisper-config.json` без удаления старого файла и поддержка плоских ключей
- `whisper.model` ∈ `{"small", "base"}` → warning + `"large-v3-turbo"`
- Битый regex в `text_rules.spoken_punctuation` логируется и пропускается
- Конкурентный вызов `state.try_begin_mode()` из двух потоков пускает ровно один

## Проверка
`.\venv\Scripts\python.exe -m pytest -q`
