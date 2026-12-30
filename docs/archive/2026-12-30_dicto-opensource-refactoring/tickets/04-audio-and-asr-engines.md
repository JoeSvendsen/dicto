# Тикет 04 (S4): Аудио и ASR-движки (`dicto/audio/`, `dicto/asr/`)
**Статус:** `pending`
**Требования:** `REQ-1`, `REQ-2`, `REQ-3`, `REQ-4`

## Цель
Разнести захват и декодирование аудио в `dicto/audio/`, а движки распознавания — в `dicto/asr/`. Убрать `small`/`base` (`ValueError`), внедрить `device="auto"`, `language` из конфига, `shared_lib_filename`, `EngineManager` с `load_engine_with_fallback` (включая fallback `whisper → tinyasr` при отсутствии `faster-whisper`) и строгим DAG локов. Корневой `asr_engines.py` превратить в stateless re-export шим до S8.

## Целевые файлы
- `dicto/audio/__init__.py`, `capture.py`, `decode.py`
- `dicto/asr/__init__.py`, `base.py`, `tinyasr.py`, `whisper.py`, `manager.py`
- `asr_engines.py` (stateless re-export шим)
- Миграция `tests/test_asr_engines.py`, `tests/test_asr_vad_parameters.py`, `tests/test_audio_tail_padding.py`, `tests/test_file_transcriber_engines.py`

## TDD-сценарии
- `WhisperEngine("small")` и `WhisperEngine("base")` → `ValueError` без загрузки модели
- На CPU-only `WhisperEngine(device="auto")` выбирает `("cpu", "int8")`
- `TinyAsrEngine.validate_artifacts` использует `platform.shared_lib_filename("tinyasr")`
- При `engine="whisper"` и отсутствующем `faster-whisper` → warning + fallback на `tinyasr`
- `EngineManager.switch_engine()` ждёт завершения `active_file_jobs`
- PyAV `decode_audio_to_pcm16k()` сбрасывает хвост `resample(None)`

## Проверка
`.\venv\Scripts\python.exe -m pytest -q`
