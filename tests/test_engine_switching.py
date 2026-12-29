"""Тесты переключения движков (D-01..D-08), 3 хоткей-воркеров, трея, Dashboard и стресс-теста."""

import importlib.util
import json
import threading
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_wd(name: str):
    spec = importlib.util.spec_from_file_location(name, PROJECT_ROOT / "whisper-dictate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeOverlay:
    def __init__(self):
        self._theme_color = "#00ff66"
        self.root = None
        self._dashboard_visible = False

    def set_theme_color(self, color):
        self._theme_color = color


@pytest.fixture
def wd(tmp_path, monkeypatch):
    mod = _load_wd(f"wd_sw_{id(tmp_path)}")
    monkeypatch.setattr(mod, "__file__", str(tmp_path / "whisper-dictate.py"))
    cfg_path = tmp_path / "whisper-config.json"
    cfg_path.write_text(json.dumps({"calm_mode": False, "asr": {"engine": "whisper"}}), encoding="utf-8")
    monkeypatch.setattr(mod, "CONFIG_PATH", str(cfg_path))
    monkeypatch.setattr(mod, "tray_icon", MagicMock())
    monkeypatch.setattr(mod, "overlay", _FakeOverlay())
    monkeypatch.setattr(mod, "update_tray", lambda *a, **kw: None)
    monkeypatch.setattr(mod, "play_ai_lookup_start_sound", lambda: None)
    monkeypatch.setattr(mod, "play_voice_edit_start_sound", lambda: None)
    monkeypatch.setattr(mod, "play_stop_sound", lambda: None)
    monkeypatch.setattr(mod, "winsound", MagicMock())

    mod.model = MagicMock(name="whisper", is_loaded=True)
    mod.model.name = "whisper"
    mod.active_engine_name = "whisper"
    mod.configured_engine_name = "whisper"
    mod._is_switching_engine = False
    mod._active_file_jobs = 0
    mod.recording = False
    mod._is_draining = False
    mod._is_transcribing = False
    mod._current_mode = mod.DictationMode.IDLE
    mod._active_voice_edit_context = None
    mod._active_ai_lookup_context = None
    return mod


@pytest.mark.parametrize("flag_name,value", [
    ("recording", True),
    ("_is_draining", True),
    ("_is_transcribing", True),
    ("_active_file_jobs", 1),
    ("_is_switching_engine", True),
])
def test_switch_engine_blocked_on_busy_states(wd, flag_name, value):
    setattr(wd, flag_name, value)
    assert wd.switch_engine("tinyasr", async_mode=False) is False
    assert wd.active_engine_name == "whisper"


def test_all_three_hotkey_workers_precheck_and_toctou_rollback(wd, monkeypatch):
    capture_mock = MagicMock(return_value=wd.VoiceEditContext("sel", 1, None, False, 0.0))
    monkeypatch.setattr(wd, "capture_selected_text", capture_mock)
    monkeypatch.setattr(wd, "get_cursor_and_work_area", lambda: ((10, 10), (0, 0, 1000, 800)))

    for switching, mdl in [(True, wd.model), (False, None)]:
        wd._is_switching_engine = switching
        wd.model = mdl
        for worker in (wd._toggle_dictation_worker, wd._toggle_voice_edit_worker, wd._toggle_ai_lookup_worker):
            worker()
            assert capture_mock.called is False
            assert wd._current_mode == wd.DictationMode.IDLE
            assert wd._active_voice_edit_context is None
            assert wd._active_ai_lookup_context is None
            assert wd.overlay._theme_color == "#00ff66"

    wd._is_switching_engine = False
    wd.model = MagicMock(name="whisper", is_loaded=True)
    monkeypatch.setattr(wd, "start_recording", lambda play_sound=True: False)
    for worker in (wd._toggle_dictation_worker, wd._toggle_voice_edit_worker, wd._toggle_ai_lookup_worker):
        worker()
        assert wd._current_mode == wd.DictationMode.IDLE
        assert wd._active_voice_edit_context is None
        assert wd._active_ai_lookup_context is None
        assert wd.overlay._theme_color == "#00ff66"

    stop_mock = MagicMock()
    monkeypatch.setattr(wd, "stop_recording_and_transcribe", stop_mock)
    wd.recording = True
    wd._is_switching_engine = True
    wd._current_mode = wd.DictationMode.AI_LOOKUP
    wd._toggle_ai_lookup_worker()
    wd._toggle_dictation_worker()
    wd._toggle_voice_edit_worker()
    assert stop_mock.call_count == 3


def test_switch_whisper_to_tinyasr_preflight_order_and_rollback(wd, monkeypatch):
    monkeypatch.setattr(wd.asr_engines.TinyAsrEngine, "validate_artifacts", staticmethod(lambda _: (_ for _ in ()).throw(FileNotFoundError("no dll"))))
    old_whisper = wd.model
    assert wd.switch_engine("tinyasr", async_mode=False) is False
    assert wd.model is old_whisper
    assert wd.active_engine_name == "whisper"
    old_whisper.unload.assert_not_called()

    events = []
    monkeypatch.setattr(wd.asr_engines.TinyAsrEngine, "validate_artifacts", staticmethod(lambda _: (Path("a"), Path("b"), Path("c"))))

    def old_unload():
        assert wd.model is None
        events.append("old.unload")

    old_whisper.unload.side_effect = old_unload

    class NewEngine:
        def __init__(self, eng_name):
            self.name = eng_name
            self.is_loaded = False
        def load(self):
            events.append(f"{self.name}.load")
            self.is_loaded = True
        def unload(self):
            events.append(f"{self.name}.unload")
            self.is_loaded = False

    monkeypatch.setattr(wd.asr_engines, "create_engine", lambda config=None, engine_name=None, **kw: NewEngine(engine_name))
    assert wd.switch_engine("tinyasr", async_mode=False) is True
    assert events == ["old.unload", "tinyasr.load"]
    assert wd.active_engine_name == "tinyasr"
    assert wd.configured_engine_name == "tinyasr"
    assert json.loads(Path(wd.CONFIG_PATH).read_text(encoding="utf-8"))["asr"]["engine"] == "tinyasr"


def test_switch_double_fault_sets_error_state_and_allows_retry(wd, monkeypatch):
    monkeypatch.setattr(wd.asr_engines.TinyAsrEngine, "validate_artifacts", staticmethod(lambda _: (Path("a"), Path("b"), Path("c"))))
    fail_all = {"flag": True}

    class FlakyEngine:
        def __init__(self, eng_name):
            self.name = eng_name
            self.is_loaded = False
        def load(self):
            if fail_all["flag"]:
                raise RuntimeError(f"fail {self.name}")
            self.is_loaded = True
        def unload(self):
            self.is_loaded = False

    monkeypatch.setattr(wd.asr_engines, "create_engine", lambda config=None, engine_name=None, **kw: FlakyEngine(engine_name))
    assert wd.switch_engine("tinyasr", async_mode=False) is False
    assert wd.model is None
    assert wd.active_engine_name is None
    assert wd.configured_engine_name == "whisper"

    ui_state = wd._get_dashboard_engine_ui_state()
    assert ui_state["status_text"] == "Ошибка модели"
    assert ui_state["asr_target"] == "whisper"
    assert wd.start_recording() is False

    fail_all["flag"] = False
    assert wd.switch_engine("tinyasr", async_mode=False) is True
    assert wd.active_engine_name == "tinyasr"
    assert wd.configured_engine_name == "tinyasr"


def test_tray_update_menu_and_dashboard_state(wd):
    wd.active_engine_name = "tinyasr"
    wd.update_tray_status_ready()
    wd.tray_icon.update_menu.assert_called()

    ui_tiny = wd._get_dashboard_engine_ui_state()
    assert "TinyASR" in ui_tiny["asr_text"] and ui_tiny["asr_target"] == "whisper"

    wd._is_switching_engine = True
    ui_sw = wd._get_dashboard_engine_ui_state()
    assert ui_sw["status_text"] == "Переключение модели..."
    assert ui_sw["asr_target"] is None


def test_switch_pins_already_active_fallback_engine_to_config(wd):
    """После автоотката (active=whisper, configured=tinyasr) выбор whisper закрепляет его в конфиге."""
    wd.active_engine_name = "whisper"
    wd.configured_engine_name = "tinyasr"
    wd.save_config()
    assert json.loads(Path(wd.CONFIG_PATH).read_text(encoding="utf-8"))["asr"]["engine"] == "tinyasr"

    old_model = wd.model
    assert wd.switch_engine("whisper", async_mode=False) is True
    assert wd.model is old_model
    old_model.unload.assert_not_called()
    assert wd.configured_engine_name == "whisper"
    assert json.loads(Path(wd.CONFIG_PATH).read_text(encoding="utf-8"))["asr"]["engine"] == "whisper"


def test_multithreaded_stress_ipc_dictation_and_switch(wd, tmp_path, monkeypatch):
    media = tmp_path / "stress.mp3"
    media.write_bytes(b"audio")
    monkeypatch.setattr(wd.asr_engines.TinyAsrEngine, "validate_artifacts", staticmethod(lambda _: (Path("a"), Path("b"), Path("c"))))
    monkeypatch.setattr(wd.pyperclip, "paste", lambda: "")
    monkeypatch.setattr(wd.pyperclip, "copy", lambda _: None)
    monkeypatch.setattr(wd.keyboard, "send", lambda _: None)
    monkeypatch.setattr(wd.time, "sleep", lambda _: None)

    class FastEngine:
        def __init__(self, eng_name):
            self.name = eng_name
            self.is_loaded = True
            self.model_label = eng_name
        def load(self):
            self.is_loaded = True
        def unload(self):
            self.is_loaded = False
        def transcribe(self, audio, duration, context):
            return "ok"
        def transcribe_file_segments(self, file_path, vad_filter=True, language="ru", cancel_event=None):
            return iter([wd.asr_engines.TranscriptSegment("ok", 0.0, 0.5)]), 0.5

    monkeypatch.setattr(wd.asr_engines, "create_engine", lambda config=None, engine_name=None, **kw: FastEngine(engine_name))
    wd.model = FastEngine("whisper")
    wd.active_engine_name = "whisper"

    from ipc_server import FileTranscriptionServer
    srv = FileTranscriptionServer(
        acquire_model=wd._acquire_model_for_file_job,
        release_model=wd._release_model_for_file_job,
        engine_state_cond=wd._engine_state_cond,
        is_busy_getter=wd._is_file_job_busy,
        model_lock=wd._model_lock,
        port=0,
    )
    srv.start()
    errors = []

    def switch_loop():
        try:
            for tgt in ("tinyasr", "whisper", "tinyasr", "whisper"):
                wd.switch_engine(tgt, async_mode=False)
        except Exception as e:
            errors.append(e)

    def dictate_loop():
        try:
            for _ in range(4):
                wd.audio_chunks = [np.zeros(16000, dtype=np.float32)]
                wd.recording = True
                wd._is_draining = False
                wd._is_transcribing = False
                wd.stop_recording_and_transcribe()
        except Exception as e:
            errors.append(e)

    try:
        for _ in range(3):
            srv.task_queue.put({"action": "transcribe_file", "file_path": str(media)})
        t1 = threading.Thread(target=switch_loop)
        t2 = threading.Thread(target=dictate_loop)
        t1.start()
        t2.start()
        t1.join(timeout=5.0)
        t2.join(timeout=5.0)
        srv.task_queue.join()
        assert not t1.is_alive() and not t2.is_alive()
        assert errors == []
        assert wd._active_file_jobs == 0
    finally:
        srv.stop()
