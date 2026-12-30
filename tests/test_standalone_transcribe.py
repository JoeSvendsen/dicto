"""Тесты CLI расшифровки файлов dicto.transcribe.cli (S6)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

from dicto.constants import SINGLE_INSTANCE_MUTEX_NAME, STANDALONE_MUTEX_NAME
from dicto.transcribe import cli
from tests.fakes import FakePlatform


def test_run_standalone_reads_legacy_config_and_unloads_in_finally(tmp_path, monkeypatch):
    script_dir = tmp_path / "app"
    script_dir.mkdir()
    media = tmp_path / "rec.mp3"
    media.write_bytes(b"audio")
    (script_dir / "whisper-config.json").write_text(
        json.dumps({"asr": {"engine": "tinyasr"}}),
        encoding="utf-8",
    )

    fake_plat = FakePlatform()
    fake_engine = MagicMock()
    fake_engine.name = "tinyasr"
    captured = {}

    def fake_load(config=None, error_log_path=None, on_fallback=None, language="ru", platform=None):
        captured["config"] = config
        captured["error_log_path"] = error_log_path
        captured["platform"] = platform
        return fake_engine

    def fake_transcribe(model=None, file_path=None, language="ru"):
        captured["model"] = model
        captured["file_path"] = file_path
        raise RuntimeError("stop after check")

    monkeypatch.setattr(cli, "load_engine_with_fallback", fake_load)
    monkeypatch.setattr(cli, "transcribe_file", fake_transcribe)

    ok = cli.run_standalone(str(media), app_dir=script_dir, platform=fake_plat)
    assert ok is False
    assert captured["config"]["engine"] == "tinyasr"
    assert captured["error_log_path"] == script_dir / "dicto.log"
    assert captured["platform"] is fake_plat
    assert captured["model"] is fake_engine
    assert captured["file_path"] == str(media)
    fake_engine.unload.assert_called_once()
    assert STANDALONE_MUTEX_NAME not in fake_plat.active_mutexes
    assert any(title.startswith("Dicto") for title, _, _ in fake_plat.alerts)


def test_send_to_server_uses_exponential_backoff_timeout(monkeypatch):
    fake_plat = FakePlatform()
    sleeps: list[float] = []
    clock = {"t": 0.0}

    def fake_mono():
        return clock["t"]

    def fake_sleep(dt):
        sleeps.append(dt)
        clock["t"] += dt

    class RefusingSocket:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def settimeout(self, t):
            pass

        def connect(self, addr):
            raise ConnectionRefusedError("down")

    monkeypatch.setattr(cli.time, "monotonic", fake_mono)
    monkeypatch.setattr(cli.time, "sleep", fake_sleep)
    monkeypatch.setattr(cli.socket, "socket", RefusingSocket)

    ok = cli.send_to_server(
        "demo.mp3",
        port=1,
        timeout_sec=0.35,
        initial_delay_sec=0.05,
        max_delay_sec=0.2,
        platform=fake_plat,
    )
    assert ok is False
    assert sleeps[0] == 0.05
    assert any(dt > 0.05 for dt in sleeps)
    assert any(title == "Dicto" and level == "warning" for title, _, level in fake_plat.alerts)


def test_main_routes_to_ipc_when_daemon_running(tmp_path, monkeypatch):
    media = tmp_path / "rec.mp3"
    media.write_bytes(b"audio")
    fake_plat = FakePlatform()
    fake_plat.active_mutexes.add(SINGLE_INSTANCE_MUTEX_NAME)

    sent = []
    monkeypatch.setattr(cli, "send_to_server", lambda fp, **kw: (sent.append(fp) or True))
    rc = cli.main([str(media)], platform=fake_plat)
    assert rc == 0
    assert sent == [str(media)]
