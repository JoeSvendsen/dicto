"""Тесты фонового воркера _LiveGlassWorker (mailbox, backoff, pacing, force, lifecycle)."""

from __future__ import annotations

import threading
import time
from typing import Any

import numpy as np
from PIL import Image

from dicto.platform.base import CaptureResult, CaptureStatus


class _DummyRenderer:
    def __init__(self) -> None:
        self.render_calls = 0

    def render_frame(self, rgb: np.ndarray) -> Image.Image:
        self.render_calls += 1
        h, w = rgb.shape[:2]
        return Image.fromarray(rgb, mode="RGB") if (h, w) else Image.new("RGB", (1, 1))


def test_worker_unchanged_and_error_do_not_render_and_dxgi_paces():
    from dicto.ui.dashboard import _LiveGlassWorker

    frame = np.full((20, 30, 3), 50, dtype=np.uint8)
    grab_forces: list[bool] = []
    grab_threads: set[int] = set()
    closed = threading.Event()

    class FakeDxgiCapturer:
        active_backend = "dxgi"

        def __init__(self) -> None:
            self.seq = [
                CaptureResult(status=CaptureStatus.FRAME, frame=frame),
                CaptureResult(status=CaptureStatus.UNCHANGED),
                CaptureResult(status=CaptureStatus.ERROR, reason="transient", fatal=False),
                CaptureResult(status=CaptureStatus.UNCHANGED),
            ]

        def grab(self, x, y, w, h, *, force=False):
            grab_threads.add(threading.get_ident())
            grab_forces.append(bool(force))
            if self.seq:
                return self.seq.pop(0)
            return CaptureResult(status=CaptureStatus.UNCHANGED)

        def close(self) -> None:
            closed.set()

    renderer = _DummyRenderer()
    worker = _LiveGlassWorker(capturer_factory=FakeDxgiCapturer)
    worker.start()
    try:
        ready = worker.configure_session(1, renderer, 10, 20, 30, 20, force=True)
        assert ready.wait(timeout=1.0)

        item = worker.pop_frame()
        assert item is not None
        gen, img = item
        assert gen == 1 and img.size == (30, 20)
        assert worker.pop_frame() is None

        # Даём поработать ~80 мс в состоянии UNCHANGED/ERROR
        time.sleep(0.08)
        # Ни одного лишнего рендера на UNCHANGED и ERROR!
        assert renderer.render_calls == 1
        assert worker.pop_frame() is None
        # Одноразовый force: первый вызов True, последующие False
        assert grab_forces[0] is True
        assert all(f is False for f in grab_forces[1:])
        # Pacing DXGI (~16 мс): не busy-spin (за 80 мс не больше ~12 опросов, а не сотни/тысячи)
        assert len(grab_forces) <= 15
        # Захват выполнялся строго в фоновом потоке
        assert threading.get_ident() not in grab_threads
    finally:
        worker.stop()
        worker.join(timeout=1.0)
    assert closed.is_set()


def test_worker_bitblt_backoff_grows_and_resets_on_update_rect_and_configure_session():
    from dicto.ui.dashboard import _LiveGlassWorker

    frame1 = np.full((20, 30, 3), 80, dtype=np.uint8)
    frame2 = np.full((20, 30, 3), 160, dtype=np.uint8)
    rects_seen: list[tuple[int, int, int, int, bool]] = []

    class FakeBitBltCapturer:
        active_backend = "bitblt"

        def __init__(self) -> None:
            self.calls = 0

        def grab(self, x, y, w, h, *, force=False):
            self.calls += 1
            rects_seen.append((x, y, w, h, bool(force)))
            if self.calls == 1:
                return CaptureResult(status=CaptureStatus.FRAME, frame=frame1)
            if force:
                return CaptureResult(status=CaptureStatus.FRAME, frame=frame2)
            return CaptureResult(status=CaptureStatus.UNCHANGED)

        def close(self) -> None:
            pass

    renderer = _DummyRenderer()
    worker = _LiveGlassWorker(capturer_factory=FakeBitBltCapturer, active_interval_s=0.01, max_idle_interval_s=0.08)
    worker.start()
    try:
        ready1 = worker.configure_session(1, renderer, 0, 0, 30, 20, force=True)
        assert ready1.wait(timeout=1.0)
        assert worker.pop_frame() is not None

        # Ждём роста backoff при UNCHANGED
        time.sleep(0.09)
        assert worker.current_backoff_s >= 0.04

        # update_rect мгновенно будит воркер, сбрасывает backoff и передаёт force=True ровно 1 раз
        worker.update_rect(100, 50, 30, 20, force=True)
        deadline = time.monotonic() + 0.5
        got = None
        while time.monotonic() < deadline and got is None:
            got = worker.pop_frame()
            if got is None:
                time.sleep(0.005)
        assert got is not None
        assert got[0] == 1
        assert worker.current_backoff_s <= 0.02

        # configure_session для нового поколения (например _reopen) очищает старый mailbox и выдаёт новый Event
        ready2 = worker.configure_session(2, renderer, 100, 50, 30, 20, force=True)
        assert ready2 is not ready1
        assert ready2.wait(timeout=1.0)
        got2 = worker.pop_frame()
        assert got2 is not None and got2[0] == 2
    finally:
        worker.stop()
        worker.join(timeout=1.0)


def test_worker_exits_cleanly_when_capturer_factory_returns_none():
    from dicto.ui.dashboard import _LiveGlassWorker

    renderer = _DummyRenderer()
    worker = _LiveGlassWorker(capturer_factory=lambda: None)
    worker.start()
    ready = worker.configure_session(1, renderer, 0, 0, 30, 20, force=True)
    assert ready.wait(timeout=1.0)
    worker.join(timeout=1.0)
    assert not worker.is_alive()
    assert worker.unavailable is True
    assert renderer.render_calls == 0
