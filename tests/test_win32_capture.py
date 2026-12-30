"""Тесты системного захвата экрана (DXGI + BitBlt fallback) и WDA_EXCLUDEFROMCAPTURE."""

from __future__ import annotations

import logging
from typing import Any, Optional
from unittest.mock import MagicMock

import numpy as np
import pytest


def test_platform_adapter_default_create_screen_capturer_returns_none():
    from dicto.platform.base import PlatformAdapter

    # Подкласс без переопределения create_screen_capturer должен инстанцироваться без TypeError
    methods = {}
    for name in getattr(PlatformAdapter, "__abstractmethods__", set()):
        methods[name] = lambda self, *a, **kw: None
    DummyAdapter = type("DummyAdapter", (PlatformAdapter,), methods)
    adapter = DummyAdapter()
    assert adapter.create_screen_capturer() is None


def test_dxgi_capturer_unchanged_out_of_bounds_and_new_rect():
    from dicto.platform.base import CaptureStatus
    from dicto.platform.win32_capture import DxgiScreenCapturer

    frame = np.full((60, 80, 3), 120, dtype=np.uint8)
    calls: list[tuple] = []

    class FakeCamera:
        width = 1920
        height = 1080
        released = 0

        def __init__(self) -> None:
            self.responses: list[Any] = [frame, None, None]

        def grab(self, region=None):
            calls.append(region)
            return self.responses.pop(0) if self.responses else None

        def release(self) -> None:
            self.released += 1

    cam = FakeCamera()
    cap = DxgiScreenCapturer(_dxcam_factory=lambda: cam)
    assert cap.active_backend == "dxgi"

    # 1. Валидный кадр
    r1 = cap.grab(10, 20, 80, 60)
    assert r1.status == CaptureStatus.FRAME
    assert r1.frame is not None and r1.frame.shape == (60, 80, 3)
    assert r1.frame.flags["C_CONTIGUOUS"]

    # 2. None на том же rect -> UNCHANGED
    r2 = cap.grab(10, 20, 80, 60)
    assert r2.status == CaptureStatus.UNCHANGED

    # 3. None на новом rect -> нефатальный ERROR (dxgi_no_frame_for_new_rect)
    r3 = cap.grab(50, 20, 80, 60)
    assert r3.status == CaptureStatus.ERROR
    assert r3.fatal is False
    assert r3.reason == "dxgi_no_frame_for_new_rect"

    # 4. Выход за границы монитора -> нефатальный ERROR (out_of_bounds)
    r4 = cap.grab(-10, 20, 80, 60)
    assert r4.status == CaptureStatus.ERROR
    assert r4.fatal is False
    assert r4.reason == "out_of_bounds"

    r5 = cap.grab(1900, 20, 80, 60)
    assert r5.status == CaptureStatus.ERROR
    assert r5.fatal is False
    assert r5.reason == "out_of_bounds"

    # Идемпотентный close()
    cap.close()
    cap.close()
    assert cam.released == 1


def test_dxgi_capturer_handles_factory_none_non_contiguous_and_invalid_shape():
    from dicto.platform.base import CaptureStatus
    from dicto.platform.win32_capture import DxgiScreenCapturer

    cap_none = DxgiScreenCapturer(_dxcam_factory=lambda: None)
    r_none = cap_none.grab(0, 0, 40, 30)
    assert r_none.status == CaptureStatus.ERROR
    assert r_none.fatal is True

    # Не-contiguous кадр корректно приводится к C-contiguous
    non_contig = np.zeros((30, 40, 3), dtype=np.uint8)[:, ::-1, :]
    assert not non_contig.flags["C_CONTIGUOUS"]

    class FakeCam2:
        width = 1920
        height = 1080

        def __init__(self) -> None:
            self.seq = [non_contig, np.zeros((10, 10, 3), dtype=np.uint8)]

        def grab(self, region=None):
            return self.seq.pop(0)

        def release(self) -> None:
            pass

    cap2 = DxgiScreenCapturer(_dxcam_factory=lambda: FakeCam2())
    r_ok = cap2.grab(0, 0, 40, 30)
    assert r_ok.status == CaptureStatus.FRAME
    assert r_ok.frame is not None and r_ok.frame.flags["C_CONTIGUOUS"]

    # Неверная форма кадра -> фатальный ERROR
    r_bad = cap2.grab(0, 0, 40, 30, force=True)
    assert r_bad.status == CaptureStatus.ERROR
    assert r_bad.fatal is True


def test_adaptive_capturer_transient_vs_fatal_fallback(caplog):
    from dicto.platform.base import CaptureResult, CaptureStatus
    from dicto.platform.win32_capture import AdaptiveScreenCapturer

    fb_frame = np.full((40, 50, 3), 77, dtype=np.uint8)

    class FakePrimary:
        active_backend = "dxgi"
        closed = 0

        def __init__(self, responses: list[CaptureResult]) -> None:
            self.responses = list(responses)

        def grab(self, x, y, w, h, *, force=False):
            return self.responses.pop(0)

        def close(self) -> None:
            self.closed += 1

    class FakeFallback:
        active_backend = "bitblt"
        closed = 0
        calls = 0

        def grab(self, x, y, w, h, *, force=False):
            self.calls += 1
            return CaptureResult(status=CaptureStatus.FRAME, frame=fb_frame)

        def close(self) -> None:
            self.closed += 1

    prim = FakePrimary(
        [
            CaptureResult(status=CaptureStatus.ERROR, reason="out_of_bounds", fatal=False),
            CaptureResult(status=CaptureStatus.ERROR, reason="device_lost", fatal=True),
        ]
    )
    fb = FakeFallback()
    cap = AdaptiveScreenCapturer(primary=prim, fallback_factory=lambda: fb)

    # 1. Транзиентный отказ (out_of_bounds) -> 1 кадр через BitBlt (active_backend отражает bitblt),
    # но primary остаётся живым и закрыт НЕ был
    r1 = cap.grab(-5, 0, 50, 40)
    assert r1.status == CaptureStatus.FRAME
    assert cap.active_backend == "bitblt"
    assert prim.closed == 0
    assert fb.calls == 1

    # 2. Фатальный отказ -> warning, закрытие primary, переключение сессии на BitBlt
    with caplog.at_level(logging.WARNING):
        r2 = cap.grab(10, 10, 50, 40)
    assert r2.status == CaptureStatus.FRAME
    assert cap.active_backend == "bitblt"
    assert prim.closed == 1
    assert any("DXGI" in rec.message or "BitBlt" in rec.message for rec in caplog.records)

    # 3. Последующие кадры идут напрямую в BitBlt
    r3 = cap.grab(10, 10, 50, 40)
    assert r3.status == CaptureStatus.FRAME
    assert fb.calls == 3

    cap.close()
    assert fb.closed == 1


def test_bitblt_capturer_unchanged_no_aliasing_reuse_resize_and_close_order():
    from dicto.platform.base import CaptureStatus
    from dicto.platform.win32_capture import BitBltScreenCapturer

    events: list[str] = []

    class FakeGdiBackend:
        def __init__(self) -> None:
            self.dib_counter = 0
            self.next_color = (10, 20, 30, 255)  # BGRA
            self.fail_bitblt = False
            self.current_buf: Optional[np.ndarray] = None

        def get_screen_dc(self) -> int:
            events.append("GetDC")
            return 1001

        def release_screen_dc(self, hdc: int) -> None:
            events.append(f"ReleaseDC:{hdc}")

        def create_mem_dc(self, screen_dc: int) -> int:
            events.append("CreateCompatibleDC")
            return 2002

        def delete_dc(self, hdc: int) -> None:
            events.append(f"DeleteDC:{hdc}")

        def create_dib(self, mem_dc: int, width: int, height: int) -> tuple[int, int, np.ndarray]:
            self.dib_counter += 1
            events.append(f"CreateDIB:{width}x{height}#{self.dib_counter}")
            buf = np.zeros((height, width, 4), dtype=np.uint8)
            self.current_buf = buf
            return 3000 + self.dib_counter, 9000, buf

        def delete_dib(self, mem_dc: int, hbmp: int, old_obj: int) -> None:
            events.append(f"SelectObject:{old_obj}")
            events.append(f"DeleteObject:{hbmp}")

        def bitblt(self, mem_dc: int, screen_dc: int, x: int, y: int, width: int, height: int) -> bool:
            if self.fail_bitblt:
                return False
            assert self.current_buf is not None
            self.current_buf[:, :] = self.next_color
            return True

    backend = FakeGdiBackend()
    cap = BitBltScreenCapturer(_gdi_backend=backend)
    assert cap.active_backend == "bitblt"

    # 1. Первый кадр -> FRAME (BGRA (10,20,30) -> RGB (30,20,10))
    r1 = cap.grab(0, 0, 20, 10)
    assert r1.status == CaptureStatus.FRAME
    assert r1.frame is not None
    assert tuple(r1.frame[0, 0]) == (30, 20, 10)
    assert backend.dib_counter == 1

    # 2. Тот же цвет и тот же rect -> UNCHANGED
    r2 = cap.grab(0, 0, 20, 10)
    assert r2.status == CaptureStatus.UNCHANGED
    assert backend.dib_counter == 1

    # 3. Другой цвет на том же DIB-буфере -> FRAME (доказывает отсутствие алиасинга _prev_bgra)
    backend.next_color = (40, 50, 60, 255)
    r3 = cap.grab(0, 0, 20, 10)
    assert r3.status == CaptureStatus.FRAME
    assert tuple(r3.frame[0, 0]) == (60, 50, 40)
    assert backend.dib_counter == 1

    # 4. Смена размера -> пересоздание DIBSection
    r4 = cap.grab(0, 0, 30, 15)
    assert r4.status == CaptureStatus.FRAME
    assert backend.dib_counter == 2

    # 5. Сбой BitBlt -> ERROR
    backend.fail_bitblt = True
    r5 = cap.grab(0, 0, 30, 15)
    assert r5.status == CaptureStatus.ERROR
    assert r5.reason == "bitblt_failed"

    # 6. Идемпотентный close() и порядок освобождения GDI-ресурсов
    events.clear()
    cap.close()
    cap.close()
    assert events == [
        "SelectObject:9000",
        "DeleteObject:3002",
        "DeleteDC:2002",
        "ReleaseDC:1001",
    ]


def test_apply_window_chrome_returns_false_and_warns_when_wda_fails(caplog):
    from dicto.platform.win32 import Win32Platform

    plat = Win32Platform()
    fake_user32 = MagicMock()
    fake_user32.GetAncestor.return_value = 42
    fake_user32.SetWindowDisplayAffinity.return_value = 0
    plat._user32 = fake_user32

    with caplog.at_level(logging.WARNING):
        res_fail = plat.apply_window_chrome(42, exclude_from_capture=True)
    assert res_fail is False
    assert any("SetWindowDisplayAffinity" in rec.message for rec in caplog.records)

    fake_user32.SetWindowDisplayAffinity.return_value = 1
    res_ok = plat.apply_window_chrome(42, exclude_from_capture=True)
    assert res_ok is True


def test_adaptive_capturer_transient_fallback_returns_unchanged_on_static_screen():
    from dicto.platform.base import CaptureResult, CaptureStatus
    from dicto.platform.win32_capture import (
        AdaptiveScreenCapturer,
        BitBltScreenCapturer,
        DxgiScreenCapturer,
    )

    class StaticGdiBackend:
        def __init__(self) -> None:
            self.buf: Optional[np.ndarray] = None

        def get_screen_dc(self) -> int:
            return 1

        def release_screen_dc(self, hdc: int) -> None:
            pass

        def create_mem_dc(self, screen_dc: int) -> int:
            return 2

        def delete_dc(self, hdc: int) -> None:
            pass

        def create_dib(self, mem_dc: int, width: int, height: int):
            self.buf = np.zeros((height, width, 4), dtype=np.uint8)
            return 3, 4, self.buf

        def delete_dib(self, mem_dc: int, hbmp: int, old_obj: int) -> None:
            pass

        def bitblt(self, mem_dc: int, screen_dc: int, x: int, y: int, width: int, height: int) -> bool:
            assert self.buf is not None
            self.buf[:, :] = (10, 20, 30, 255)
            return True

    class StaticDxgiCam:
        width = 1920
        height = 1080

        def grab(self, region=None):
            return None  # Экран не менялся

        def release(self) -> None:
            pass

    prim = DxgiScreenCapturer(_dxcam_factory=StaticDxgiCam)
    cap = AdaptiveScreenCapturer(
        primary=prim,
        fallback_factory=lambda: BitBltScreenCapturer(_gdi_backend=StaticGdiBackend()),
    )

    # Сценарий 1: два подряд статичных вызова на новом rect (dxgi_no_frame_for_new_rect)
    r1 = cap.grab(100, 100, 40, 30, force=True)
    assert r1.status == CaptureStatus.FRAME
    r2 = cap.grab(100, 100, 40, 30, force=False)
    assert r2.status == CaptureStatus.UNCHANGED

    # Сценарий 2: два подряд статичных вызова за краем экрана / на втором мониторе (out_of_bounds)
    r3 = cap.grab(-20, 100, 40, 30, force=False)
    assert r3.status == CaptureStatus.FRAME
    assert cap.active_backend == "bitblt"
    r4 = cap.grab(-20, 100, 40, 30, force=False)
    assert r4.status == CaptureStatus.UNCHANGED
    assert cap.active_backend == "bitblt"

    cap.close()
