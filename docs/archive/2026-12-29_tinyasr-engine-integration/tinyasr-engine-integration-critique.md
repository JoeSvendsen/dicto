# Adversarial Review: `tinyasr-engine-integration-plan.md`

**Вердикт:** `NEEDS_HARDENING`

## Дельты `D-01..D-08`
- **D-01 [`IN-SCOPE BLOCKER`]:** Пропущены `_is_draining` и `_is_transcribing` в `switch_engine()`, нет захвата `_model_lock` при выгрузке/подмене, не определена иерархия `_engine_state_lock` ↔ `_recording_lock` ↔ `_model_lock`.
- **D-02 [`IN-SCOPE BLOCKER`]:** Deadlock-формулировка ожидания `!switching` в `ipc_server._worker_loop()` под обычным leaf-lock; требуется `threading.Condition(_engine_state_lock)` с проверкой остановки сервера и `notify_all()`.
- **D-03 [`IN-SCOPE BLOCKER`]:** Залипание `_current_mode`, `_active_*_context` и цвета оверлея во всех 3 хоткей-воркерах при отказе `start_recording()` → сделать `start_recording(...) -> bool`, проверять `_is_switching_engine` до `capture_selected_text(cfg)` и чистить состояние при `False`.
- **D-04 [`IN-SCOPE RISK`]:** Пропущен хардкод `WHISPER` в `load_model()` (L1577), раннее присваивание `model` (L1573) до `load()` и чтение `model.name` на L1791 вне `_model_lock`.
- **D-05 [`IN-SCOPE RISK`]:** Windows-сборка `dkaraush/tinyasr`: `edition = "2024"` (Rust ≥ 1.85), `crate-type = ["rlib", "staticlib"]` (проверка экспортов DLL + fallback), `panic = "abort"` (негативные smoke-тесты), освобождение локальных `bytes` после `tinyasr_load`, и `tinyasr_threads = None` (авто) vs `0`/`1` (однопоточно по `include/tinyasr.h`).
- **D-06 [`IN-SCOPE RISK`]:** Двойной сбой отката в `switch_engine()` (`model = None`, `active_engine_name = None`, статус ошибки в трее) и корректная формулировка про выгрузку RAM через `tinyasr_free` (без иллюзии `FreeLibrary` для DLL).
- **D-07 [`IN-SCOPE RISK`]:** Ранняя регрессия существующих тестов (`tests/test_asr_vad_parameters.py`, `tests/test_file_transcriber.py`, `tests/test_ipc_server.py`) в Срезах 3, 4, 6; `resampler.resample(None)` и обработка `pcm.size == 0` в `_decode_audio_to_pcm16k`.
- **D-08 [`IN-SCOPE RISK`]:** Сократить раздел «Вариант Б» в Разделе 0 до 3–4 реальных пользовательских решений (`USER_DECISION_NEEDED`), а `configured_engine_name` хранить отдельно от runtime `active_engine_name` в `save_config()`.
