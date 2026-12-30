# Dicto — Architecture & Contributor Guide

## Structure
- `dicto/app.py` — composition root, `--check`, hotkeys, clean `shutdown()` (`SHUTDOWN_TIMEOUT_SEC = 5.0`, no `os._exit`).
- `dicto/constants.py` — single source of truth for app name, mutexes, IPC port/timeouts, allowed Whisper models (`large-v3-turbo` only), media extensions.
- `dicto/config.py` — JSON config loader, atomic save, `whisper-config.json` auto-migration, legacy key support, regex validation, `small`/`base` normalization.
- `dicto/hardware.py` — GPU/CUDA/VRAM detection (`torch` optional, `ctranslate2`, `nvidia-smi` fallback).
- `dicto/state.py` — `AppState` with strict lock DAG: `model_lock -> engine_state_lock`, `recording_lock -> engine_state_lock` (never `model_lock <-> recording_lock`).
- `dicto/platform/` — `PlatformAdapter` ABC (`base.py`), `Win32Platform` (`win32.py`), Explorer context menu (`win32_context_menu.py`). Enforced by `tests/test_platform_boundary.py`.
- `dicto/audio/` — tail fade-out/padding, RMS level, PyAV PCM16k decoder.
- `dicto/asr/` — `TinyAsrEngine`, `WhisperEngine` (`large-v3-turbo` only, `device="auto"`), `EngineManager` (mutual fallback & hot-switch).
- `dicto/postprocess/` — clean UTF-8 deterministic rules, neutral prompts, `LlamaCppBackend` (proper `0.5b` fallback download, no `local_dir_use_symlinks`, uncapped `n_threads`), `SmartPostProcessor` (`rules_only` | `slm`).
- `dicto/modes/` — unified `Dictation`, `Voice Edit`, `AI Lookup` with clipboard snapshot/restore and SLM readiness checks.
- `dicto/transcribe/` — streaming `.txt`/`.md` transcriber, IPC TCP server, standalone CLI.
- `dicto/ui/` — tray menu, overlay, floating AI card, dashboard.
- Thin entry wrappers: `whisper-dictate.py`, `whisper-transcribe.py` (no import side-effects).
- Installer & launchers: `setup_dicto.py`, `install.bat`, `start_dicto.bat`.

## Common Commands
- Run tests: `.\venv\Scripts\python.exe -m pytest -q`
- Self-check: `.\venv\Scripts\python.exe -m dicto --check`
- Start app: `start_dicto.bat` or `.\venv\Scripts\python.exe -m dicto`
- Install/reconfigure: `install.bat --profile auto|lite|full`
