"""Тесты конфигурации, миграции и EngineManager fallback (S4, S8)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

from dicto.asr import EngineManager
from dicto.asr import manager as asr_manager
from dicto.config import load_config, save_config
from dicto.state import AppState
from tests.fakes import FakePlatform


def test_load_and_save_config_normalizes_engine_and_preserves_choice(tmp_path):
    legacy = tmp_path / "whisper-config.json"
    legacy.write_text(json.dumps({"calm_mode": False, "asr": {"engine": "tinyasr"}}), encoding="utf-8")

    cfg = load_config(tmp_path)
    assert cfg["engine"] == "tinyasr"

    cfg["ui"]["calm_mode"] = True
    saved = save_config(tmp_path, cfg)
    assert saved == tmp_path / "config.json"
    on_disk = json.loads(saved.read_text(encoding="utf-8"))
    assert on_disk["engine"] == "tinyasr"
    assert on_disk["ui"]["calm_mode"] is True


def test_engine_manager_fallback_preserves_configured_engine(tmp_path, monkeypatch):
    state = AppState()
    mgr = EngineManager(state, platform=FakePlatform())
    err_log = tmp_path / "dicto.log"
    err_log.write_text("OLD\n", encoding="utf-8")

    fake_whisper = MagicMock()
    fake_whisper.name = "whisper"

    def fake_loader(config=None, error_log_path=None, on_fallback=None, platform=None):
        Path(error_log_path).open("a", encoding="utf-8").write("FALLBACK\n")
        if on_fallback:
            on_fallback(RuntimeError("missing dll"))
        return fake_whisper

    monkeypatch.setattr(asr_manager, "load_engine_with_fallback", fake_loader)
    cfg = {"engine": "tinyasr"}
    mgr.load_initial(cfg, error_log_path=err_log)

    assert state.active_engine_name == "whisper"
    assert state.configured_engine_name == "tinyasr"
    assert cfg["engine"] == "tinyasr"
    assert "missing dll" in state.engine_error_message
    txt = err_log.read_text(encoding="utf-8")
    assert "OLD" in txt and "FALLBACK" in txt
