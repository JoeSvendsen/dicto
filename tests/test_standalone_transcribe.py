"""Тесты автономного запуска whisper-transcribe.py с любого CWD (REQ-3, REQ-4)."""

import importlib.util
import json
from pathlib import Path
from unittest.mock import MagicMock

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_standalone(name: str):
    spec = importlib.util.spec_from_file_location(name, PROJECT_ROOT / "whisper-transcribe.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_run_standalone_reads_config_from_script_dir_and_unloads_in_finally(tmp_path, monkeypatch):
    mod = _load_standalone("wt_standalone_ok")
    script_dir = tmp_path / "app"
    other_cwd = tmp_path / "foreign_cwd"
    script_dir.mkdir()
    other_cwd.mkdir()
    media = other_cwd / "rec.mp3"
    media.write_bytes(b"audio")

    cfg_path = script_dir / "whisper-config.json"
    cfg_path.write_text(json.dumps({"asr": {"engine": "tinyasr"}}), encoding="utf-8")

    monkeypatch.setattr(mod, "__file__", str(script_dir / "whisper-transcribe.py"))
    monkeypatch.chdir(other_cwd)
    monkeypatch.setattr(mod, "show_alert", lambda *a, **kw: None)
    fake_k32 = MagicMock()
    fake_k32.CreateMutexW.return_value = 123
    fake_k32.GetLastError.return_value = 0
    monkeypatch.setattr(mod.ctypes, "windll", MagicMock(kernel32=fake_k32))

    fake_engine = MagicMock()
    fake_engine.name = "tinyasr"
    captured = {}

    import asr_engines
    import file_transcriber

    def fake_load(config=None, error_log_path=None, on_fallback=None, **kw):
        captured["config"] = config
        captured["error_log_path"] = error_log_path
        return fake_engine

    def fake_transcribe(model=None, file_path=None, language="ru"):
        captured["model"] = model
        captured["file_path"] = file_path
        raise RuntimeError("stop after check")

    monkeypatch.setattr(asr_engines, "load_engine_with_fallback", fake_load)
    monkeypatch.setattr(file_transcriber, "transcribe_file", fake_transcribe)

    mod.run_standalone(str(media))

    assert captured["config"] == {"asr": {"engine": "tinyasr"}}
    assert captured["error_log_path"] == script_dir / "whisper-error.log"
    assert captured["model"] is fake_engine
    assert captured["file_path"] == str(media)
    fake_engine.unload.assert_called_once()
    fake_k32.CloseHandle.assert_called_once_with(123)


def test_run_standalone_fallback_preserves_config_and_appends_log(tmp_path, monkeypatch):
    mod = _load_standalone("wt_standalone_fb")
    script_dir = tmp_path / "app"
    script_dir.mkdir()
    media = tmp_path / "rec.mp3"
    media.write_bytes(b"audio")
    cfg_path = script_dir / "whisper-config.json"
    cfg_path.write_text(json.dumps({"asr": {"engine": "tinyasr"}}), encoding="utf-8")
    err_log = script_dir / "whisper-error.log"
    err_log.write_text("OLD\n", encoding="utf-8")

    monkeypatch.setattr(mod, "__file__", str(script_dir / "whisper-transcribe.py"))
    monkeypatch.setattr(mod, "show_alert", lambda *a, **kw: None)
    fake_k32 = MagicMock()
    fake_k32.CreateMutexW.return_value = 456
    fake_k32.GetLastError.return_value = 0
    monkeypatch.setattr(mod.ctypes, "windll", MagicMock(kernel32=fake_k32))

    fake_whisper = MagicMock()
    fake_whisper.name = "whisper"
    import asr_engines
    import file_transcriber

    def fake_load(config=None, error_log_path=None, on_fallback=None, **kw):
        Path(error_log_path).open("a", encoding="utf-8").write("STANDALONE_FALLBACK\n")
        if on_fallback:
            on_fallback(RuntimeError("missing"))
        return fake_whisper

    monkeypatch.setattr(asr_engines, "load_engine_with_fallback", fake_load)
    monkeypatch.setattr(file_transcriber, "transcribe_file", lambda **kw: {"status": "completed"})

    mod.run_standalone(str(media))

    assert json.loads(cfg_path.read_text(encoding="utf-8"))["asr"]["engine"] == "tinyasr"
    log_text = err_log.read_text(encoding="utf-8")
    assert "OLD" in log_text and "STANDALONE_FALLBACK" in log_text
    fake_whisper.unload.assert_called_once()
