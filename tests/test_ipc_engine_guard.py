"""Тесты Condition-защиты FileTranscriptionServer (D-02, D-06)."""

import threading
import time
from unittest.mock import MagicMock

from dicto.transcribe import ipc_server


def test_ipc_waits_on_condition_exits_before_transcribe_and_releases_on_error(tmp_path, monkeypatch):
    media = tmp_path / "job.mp3"
    media.write_bytes(b"audio")

    state_lock = threading.Lock()
    state_cond = threading.Condition(state_lock)
    state = {"switching": True, "active_jobs": 0, "model": MagicMock(name="tinyasr", is_loaded=True)}
    cond_was_free = []

    def acquire_model(stop_event):
        with state_cond:
            while not stop_event.is_set() and state["switching"]:
                state_cond.wait()
            if stop_event.is_set() or state["model"] is None:
                return None
            state["active_jobs"] += 1
            return state["model"]

    def release_model():
        with state_cond:
            state["active_jobs"] = max(0, state["active_jobs"] - 1)
            if state["active_jobs"] == 0:
                state_cond.notify_all()

    def fake_transcribe(**kwargs):
        acquired = state_cond.acquire(blocking=False)
        cond_was_free.append(acquired)
        if acquired:
            state_cond.release()
        assert state["active_jobs"] == 1
        raise RuntimeError("boom during file job")

    monkeypatch.setattr(ipc_server, "transcribe_file", fake_transcribe)
    notes = []
    server = ipc_server.FileTranscriptionServer(
        acquire_model=acquire_model,
        release_model=release_model,
        engine_state_cond=state_cond,
        is_busy_getter=lambda: state["active_jobs"] > 0,
        on_notify=lambda t, m, s="asterisk": notes.append((t, m)),
        port=0,
    )
    server.start()
    try:
        server.task_queue.put({"action": "transcribe_file", "file_path": str(media)})
        time.sleep(0.05)
        assert cond_was_free == []

        with state_cond:
            state["switching"] = False
            state_cond.notify_all()

        server.task_queue.join()
        assert cond_was_free == [True]
        assert state["active_jobs"] == 0
        assert server.is_busy() is False
        assert any("boom during file job" in msg for _, msg in notes)
    finally:
        server.stop()


def test_ipc_stop_wakes_worker_waiting_on_condition(tmp_path):
    media = tmp_path / "wait.mp3"
    media.write_bytes(b"audio")
    state_cond = threading.Condition(threading.Lock())

    def acquire_model(stop_event):
        with state_cond:
            while not stop_event.is_set():
                state_cond.wait()
            return None

    server = ipc_server.FileTranscriptionServer(
        acquire_model=acquire_model,
        release_model=lambda: None,
        engine_state_cond=state_cond,
        port=0,
    )
    server.start()
    server.task_queue.put({"action": "transcribe_file", "file_path": str(media)})
    time.sleep(0.05)
    server.stop()
    server._worker_thread.join(timeout=2.0)
    assert not server._worker_thread.is_alive()


def test_ipc_double_fault_model_none_fails_fast_without_hanging(tmp_path):
    media = tmp_path / "err.mp3"
    media.write_bytes(b"audio")
    state_cond = threading.Condition(threading.Lock())
    notes = []

    def acquire_model(stop_event):
        with state_cond:
            return None

    server = ipc_server.FileTranscriptionServer(
        acquire_model=acquire_model,
        release_model=lambda: None,
        engine_state_cond=state_cond,
        on_notify=lambda t, m, s="asterisk": notes.append((t, m)),
        port=0,
    )
    server.start()
    try:
        server.task_queue.put({"action": "transcribe_file", "file_path": str(media)})
        server.task_queue.join()
        assert any("недоступна" in msg for _, msg in notes)
    finally:
        server.stop()
