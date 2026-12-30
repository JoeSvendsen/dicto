"""Тесты переключения ASR-движков через EngineManager (S4, S8)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from dicto.asr import EngineManager, TinyAsrEngine
from dicto.asr import manager as asr_manager
from dicto.state import AppState
from tests.fakes import FakePlatform


def test_switch_whisper_to_tinyasr_preflight_blocks_unload_on_missing_dll(monkeypatch):
    state = AppState()
    old_whisper = MagicMock()
    old_whisper.name = "whisper"
    state.model = old_whisper
    state.active_engine_name = "whisper"
    mgr = EngineManager(state, platform=FakePlatform())

    monkeypatch.setattr(
        TinyAsrEngine,
        "validate_artifacts",
        staticmethod(lambda *_a, **_kw: (_ for _ in ()).throw(FileNotFoundError("no dll"))),
    )
    with pytest.raises(FileNotFoundError):
        mgr.switch_engine("tinyasr", {"engine": "whisper"})
    old_whisper.unload.assert_not_called()
    assert state.model is old_whisper


def test_switch_engine_rollback_on_load_failure(monkeypatch):
    state = AppState()
    old_eng = MagicMock()
    old_eng.name = "whisper"
    state.model = old_eng
    state.active_engine_name = "whisper"
    mgr = EngineManager(state, platform=FakePlatform())

    monkeypatch.setattr(
        TinyAsrEngine,
        "validate_artifacts",
        staticmethod(lambda *_a, **_kw: (Path("a"), Path("b"), Path("c"))),
    )

    class BrokenTiny:
        def load(self):
            raise RuntimeError("broken")

        def unload(self):
            pass

    monkeypatch.setattr(asr_manager, "create_engine", lambda config, engine_name, platform=None: BrokenTiny())
    ok = mgr.switch_engine("tinyasr", {"engine": "whisper"})
    assert ok is False
    assert state.model is old_eng
    assert "broken" in state.engine_error_message
