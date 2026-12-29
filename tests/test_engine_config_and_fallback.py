"""Тесты конфигурации 'asr', разделения configured/active (D-08), load_model() и защиты L1791."""

import importlib.util
import json
import threading
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_whisper_dictate_module(name: str):
    spec = importlib.util.spec_from_file_location(name, PROJECT_ROOT / "whisper-dictate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def wd(tmp_path, monkeypatch):
    mod = _load_whisper_dictate_module(f"wd_cfg_{id(tmp_path)}")
    fake_file = tmp_path / "whisper-dictate.py"
    monkeypatch.setattr(mod, "__file__", str(fake_file))
    monkeypatch.setattr(mod, "CONFIG_PATH", str(tmp_path / "whisper-config.json"))
    monkeypatch.setattr(mod, "tray_icon", None)
    monkeypatch.setattr(mod, "overlay", None)
    monkeypatch.setattr(mod, "post_processor", None)
    monkeypatch.setattr(mod, "play_ready_sound", lambda: None)
    monkeypatch.setattr(mod, "play_stop_sound", lambda: None)
    monkeypatch.setattr(mod, "update_tray", lambda *a, **kw: None)
    mod.model = None
    mod.active_engine_name = None
    mod.configured_engine_name = "tinyasr"
    mod._is_switching_engine = True
    mod._active_file_jobs = 0
    return mod


def test_load_config_defaults_and_save_removes_legacy_engine_key(wd, tmp_path):
    cfg_path = Path(wd.CONFIG_PATH)
    cfg_path.write_text(json.dumps({"calm_mode": False, "engine": "legacy_value"}), encoding="utf-8")

    cfg = wd.load_config()
    assert cfg["asr"]["engine"] == "tinyasr"

    wd.configured_engine_name = "tinyasr"
    wd.save_config()
    saved = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert "engine" not in saved
    assert saved["asr"]["engine"] == "tinyasr"


def test_load_model_keeps_model_none_until_loaded_and_logs_real_tag(wd, tmp_path, monkeypatch):
    started = threading.Event()
    release = threading.Event()
    woke = threading.Event()

    class FakeTiny:
        name = "tinyasr"
        is_loaded = True

    def fake_loader(config=None, **kwargs):
        started.set()
        release.wait(timeout=3.0)
        return FakeTiny()

    monkeypatch.setattr(wd.asr_engines, "load_engine_with_fallback", fake_loader)

    def waiter():
        with wd._engine_state_cond:
            while wd._is_switching_engine:
                wd._engine_state_cond.wait(timeout=3.0)
        woke.set()

    t_load = threading.Thread(target=wd.load_model, daemon=True)
    t_wait = threading.Thread(target=waiter, daemon=True)
    t_wait.start()
    t_load.start()

    assert started.wait(timeout=2.0)
    with wd._engine_state_lock:
        assert wd._is_switching_engine is True
        assert wd.model is None

    release.set()
    t_load.join(timeout=2.0)
    assert woke.wait(timeout=2.0)
    assert wd.active_engine_name == "tinyasr"
    assert wd.model is not None

    history = (tmp_path / "whisper-history.log").read_text(encoding="utf-8")
    assert "[STARTUP] Движок TINYASR" in history


def test_fallback_append_log_and_d08_preserves_configured_engine_on_calm_and_slm_save(wd, tmp_path, monkeypatch):
    cfg_path = Path(wd.CONFIG_PATH)
    cfg_path.write_text(json.dumps({"calm_mode": False, "asr": {"engine": "tinyasr"}}), encoding="utf-8")
    err_log = tmp_path / "whisper-error.log"
    err_log.write_text("PREVIOUS_ERROR\n", encoding="utf-8")

    class FakeWhisper:
        name = "whisper"
        is_loaded = True

    def fake_loader(config=None, error_log_path=None, on_fallback=None, **kwargs):
        Path(error_log_path).open("a", encoding="utf-8").write("NEW_FALLBACK_ERROR\n")
        if on_fallback:
            on_fallback(RuntimeError("missing dll"))
        return FakeWhisper()

    monkeypatch.setattr(wd.asr_engines, "load_engine_with_fallback", fake_loader)
    wd.load_model()

    assert wd.active_engine_name == "whisper"
    assert wd.configured_engine_name == "tinyasr"
    err_text = err_log.read_text(encoding="utf-8")
    assert "PREVIOUS_ERROR" in err_text and "NEW_FALLBACK_ERROR" in err_text

    wd.calm_mode = True
    wd.save_config()
    wd.save_config({"smart_post_processing": {"model": "qwen2.5-0.5b"}})
    disk_cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert disk_cfg["calm_mode"] is True
    assert disk_cfg["smart_post_processing"]["model"] == "qwen2.5-0.5b"
    assert disk_cfg["asr"]["engine"] == "tinyasr"
    assert wd.active_engine_name == "whisper"


def test_stop_recording_reads_model_and_eng_tag_under_model_lock_and_handles_none(wd, tmp_path, monkeypatch):
    events = []

    class TrackingLock:
        def __init__(self):
            self._inner = threading.Lock()
            self.held = False
        def __enter__(self):
            self._inner.acquire()
            self.held = True
            return self
        def __exit__(self, *args):
            self.held = False
            self._inner.release()

    lock = TrackingLock()
    monkeypatch.setattr(wd, "_model_lock", lock)
    monkeypatch.setattr(wd.pyperclip, "paste", lambda: "")
    monkeypatch.setattr(wd.pyperclip, "copy", lambda txt: events.append(("copy", txt)))
    monkeypatch.setattr(wd.keyboard, "send", lambda combo: events.append(("send", combo)))
    monkeypatch.setattr(wd.time, "sleep", lambda _: None)

    class FakeTiny:
        name = "tinyasr"
        is_loaded = True
        def transcribe(self, audio, duration, context):
            assert lock.held is True
            return "Проверка движка"

    wd.model = FakeTiny()
    wd.active_engine_name = "tinyasr"
    wd.target_window = 0
    wd.audio_chunks = [np.zeros(16000, dtype=np.float32)]
    wd.recording = True
    wd._is_draining = False
    wd._is_transcribing = False
    wd.stream = None

    wd.stop_recording_and_transcribe()
    history = (tmp_path / "whisper-history.log").read_text(encoding="utf-8")
    assert "[PERF-TINYASR]" in history

    wd.model = None
    wd.active_engine_name = None
    wd.audio_chunks = [np.zeros(16000, dtype=np.float32)]
    wd.recording = True
    wd._is_draining = False
    wd._is_transcribing = False
    wd.stop_recording_and_transcribe()
    assert wd._is_transcribing is False
    history = (tmp_path / "whisper-history.log").read_text(encoding="utf-8")
    assert "Модель недоступна для транскрибации" in history
