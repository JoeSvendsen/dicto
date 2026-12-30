"""Быстрый системный захват экрана Windows: DXGI (dxcam) с авто-откатом на GDI BitBlt."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
from typing import Any, Callable, Optional

import numpy as np

from dicto.platform.base import CaptureResult, CaptureStatus, ScreenCapturer

logger = logging.getLogger("dicto.platform.win32_capture")

SRCCOPY = 0x00CC0020
DIB_RGB_COLORS = 0
BI_RGB = 0


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", _BITMAPINFOHEADER),
        ("bmiColors", wintypes.DWORD * 3),
    ]


class _GdiWin32Backend:
    """Низкоуровневая обёртка GDI/User32 с явными 64-битными сигнатурами хэндлов."""

    def __init__(self) -> None:
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        self._bind_types()

    def _bind_types(self) -> None:
        u32 = self._user32
        g32 = self._gdi32

        u32.GetDC.argtypes = [wintypes.HWND]
        u32.GetDC.restype = wintypes.HDC
        u32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        u32.ReleaseDC.restype = ctypes.c_int

        g32.CreateCompatibleDC.argtypes = [wintypes.HDC]
        g32.CreateCompatibleDC.restype = wintypes.HDC
        g32.DeleteDC.argtypes = [wintypes.HDC]
        g32.DeleteDC.restype = wintypes.BOOL
        g32.CreateDIBSection.argtypes = [
            wintypes.HDC,
            ctypes.POINTER(_BITMAPINFO),
            wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p),
            wintypes.HANDLE,
            wintypes.DWORD,
        ]
        g32.CreateDIBSection.restype = wintypes.HBITMAP
        g32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        g32.SelectObject.restype = wintypes.HGDIOBJ
        g32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        g32.DeleteObject.restype = wintypes.BOOL
        g32.BitBlt.argtypes = [
            wintypes.HDC,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.HDC,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.DWORD,
        ]
        g32.BitBlt.restype = wintypes.BOOL

    def get_screen_dc(self) -> int:
        return int(self._user32.GetDC(None) or 0)

    def release_screen_dc(self, hdc: int) -> None:
        if hdc:
            self._user32.ReleaseDC(None, hdc)

    def create_mem_dc(self, screen_dc: int) -> int:
        return int(self._gdi32.CreateCompatibleDC(screen_dc) or 0)

    def delete_dc(self, hdc: int) -> None:
        if hdc:
            self._gdi32.DeleteDC(hdc)

    def create_dib(self, mem_dc: int, width: int, height: int) -> tuple[int, int, np.ndarray]:
        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = int(width)
        bmi.bmiHeader.biHeight = -int(height)  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB

        bits = ctypes.c_void_p()
        hbmp = int(
            self._gdi32.CreateDIBSection(
                mem_dc,
                ctypes.byref(bmi),
                DIB_RGB_COLORS,
                ctypes.byref(bits),
                None,
                0,
            )
            or 0
        )
        if not hbmp or not bits.value:
            if hbmp:
                self._gdi32.DeleteObject(hbmp)
            raise OSError("CreateDIBSection failed")

        old_obj = int(self._gdi32.SelectObject(mem_dc, hbmp) or 0)
        raw_buf = (ctypes.c_ubyte * (width * height * 4)).from_address(bits.value)
        arr_bgra = np.ctypeslib.as_array(raw_buf).reshape((height, width, 4))
        return hbmp, old_obj, arr_bgra

    def delete_dib(self, mem_dc: int, hbmp: int, old_obj: int) -> None:
        if mem_dc and old_obj:
            self._gdi32.SelectObject(mem_dc, old_obj)
        if hbmp:
            self._gdi32.DeleteObject(hbmp)

    def bitblt(self, mem_dc: int, screen_dc: int, x: int, y: int, width: int, height: int) -> bool:
        return bool(self._gdi32.BitBlt(mem_dc, 0, 0, int(width), int(height), screen_dc, int(x), int(y), SRCCOPY))


def _default_dxcam_factory() -> Any:
    """Лениво импортирует dxcam и создаёт DXGI-камеру в нативном BGRA (без зависимости от cv2)."""
    import dxcam  # type: ignore

    return dxcam.create(output_idx=0, output_color="BGRA")


def _primary_monitor_size() -> tuple[int, int]:
    try:
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        w = int(u32.GetSystemMetrics(0) or 1920)
        h = int(u32.GetSystemMetrics(1) or 1080)
        return w, h
    except Exception:
        return 1920, 1080


class DxgiScreenCapturer:
    """Захватчик экрана через DXGI Desktop Duplication (dxcam)."""

    def __init__(self, *, _dxcam_factory: Optional[Callable[[], Any]] = None) -> None:
        self._factory = _dxcam_factory or _default_dxcam_factory
        self._camera: Any = None
        self._init_error: Optional[str] = None
        self._origin_x: int = 0
        self._origin_y: int = 0
        self._out_w: int = 0
        self._out_h: int = 0
        self._last_rect: Optional[tuple[int, int, int, int]] = None
        self._closed: bool = False
        self._init_camera()

    def _init_camera(self) -> None:
        try:
            cam = self._factory()
            if cam is None:
                self._init_error = "dxcam_create_returned_none"
                return
            self._camera = cam
            default_w, default_h = _primary_monitor_size()
            self._out_w = int(getattr(cam, "width", 0) or default_w)
            self._out_h = int(getattr(cam, "height", 0) or default_h)
        except Exception as exc:
            self._init_error = f"{type(exc).__name__}: {exc}"
            self._camera = None

    @property
    def active_backend(self) -> str:
        return "dxgi" if self._camera is not None and not self._closed else "none"

    def grab(
        self,
        x: int,
        y: int,
        width: int,
        height: int,
        *,
        force: bool = False,
    ) -> CaptureResult:
        if width <= 0 or height <= 0:
            return CaptureResult(status=CaptureStatus.ERROR, reason="invalid_size", fatal=False)
        if self._closed or self._camera is None:
            return CaptureResult(
                status=CaptureStatus.ERROR,
                reason=self._init_error or "dxgi_unavailable",
                fatal=True,
            )

        lx = int(x) - self._origin_x
        ly = int(y) - self._origin_y
        rx = lx + int(width)
        ry = ly + int(height)
        if lx < 0 or ly < 0 or rx > self._out_w or ry > self._out_h:
            return CaptureResult(status=CaptureStatus.ERROR, reason="out_of_bounds", fatal=False)

        rect = (int(x), int(y), int(width), int(height))
        try:
            frame = self._camera.grab(region=(lx, ly, rx, ry))
        except Exception as exc:
            return CaptureResult(status=CaptureStatus.ERROR, reason=f"dxgi_grab_failed: {exc}", fatal=True)

        if frame is None:
            if not force and rect == self._last_rect:
                return CaptureResult(status=CaptureStatus.UNCHANGED)
            # Фиксируем rect, т.к. AdaptiveScreenCapturer снимет его через BitBlt;
            # на следующем тике при статичном экране DXGI корректно вернёт UNCHANGED.
            self._last_rect = rect
            return CaptureResult(status=CaptureStatus.ERROR, reason="dxgi_no_frame_for_new_rect", fatal=False)

        arr = np.asarray(frame)
        if arr.ndim != 3 or arr.shape[:2] != (height, width) or arr.shape[2] not in (3, 4) or arr.dtype != np.uint8:
            return CaptureResult(
                status=CaptureStatus.ERROR,
                reason=f"dxgi_invalid_frame:{arr.shape}:{arr.dtype}",
                fatal=True,
            )
        if arr.shape[2] == 4:
            # Нативный DXGI BGRA -> C-contiguous RGB без зависимости от OpenCV (cv2)
            arr = np.ascontiguousarray(arr[:, :, 2::-1])
        elif not arr.flags["C_CONTIGUOUS"]:
            arr = np.ascontiguousarray(arr)

        self._last_rect = rect
        return CaptureResult(status=CaptureStatus.FRAME, frame=arr)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        cam = self._camera
        self._camera = None
        if cam is not None:
            release = getattr(cam, "release", None)
            if callable(release):
                try:
                    release()
                except Exception as exc:
                    logger.debug("DXGI camera release failed: %s", exc)


class BitBltScreenCapturer:
    """Универсальный захватчик экрана через GDI BitBlt в предвыделенный DIBSection."""

    def __init__(self, *, _gdi_backend: Optional[Any] = None) -> None:
        self._gdi = _gdi_backend if _gdi_backend is not None else _GdiWin32Backend()
        self._screen_dc: int = 0
        self._mem_dc: int = 0
        self._hbmp: int = 0
        self._old_obj: int = 0
        self._dib_size: tuple[int, int] = (0, 0)
        self._dib_bgra: Optional[np.ndarray] = None
        self._prev_bgra: Optional[np.ndarray] = None
        self._last_rect: Optional[tuple[int, int, int, int]] = None
        self._closed: bool = False

    @property
    def active_backend(self) -> str:
        return "bitblt" if not self._closed else "none"

    def _ensure_buffers(self, width: int, height: int) -> None:
        if not self._screen_dc:
            self._screen_dc = self._gdi.get_screen_dc()
            if not self._screen_dc:
                raise OSError("GetDC(None) failed")
        if not self._mem_dc:
            self._mem_dc = self._gdi.create_mem_dc(self._screen_dc)
            if not self._mem_dc:
                raise OSError("CreateCompatibleDC failed")
        if self._dib_size != (width, height) or self._dib_bgra is None:
            if self._hbmp:
                self._gdi.delete_dib(self._mem_dc, self._hbmp, self._old_obj)
                self._hbmp = 0
                self._old_obj = 0
                self._dib_bgra = None
            hbmp, old_obj, arr_bgra = self._gdi.create_dib(self._mem_dc, width, height)
            self._hbmp = hbmp
            self._old_obj = old_obj
            self._dib_bgra = arr_bgra
            self._dib_size = (width, height)
            self._prev_bgra = None

    def grab(
        self,
        x: int,
        y: int,
        width: int,
        height: int,
        *,
        force: bool = False,
    ) -> CaptureResult:
        if self._closed or width <= 0 or height <= 0:
            return CaptureResult(status=CaptureStatus.ERROR, reason="invalid_state_or_size", fatal=False)

        rect = (int(x), int(y), int(width), int(height))
        try:
            self._ensure_buffers(int(width), int(height))
            ok = self._gdi.bitblt(self._mem_dc, self._screen_dc, int(x), int(y), int(width), int(height))
            if not ok or self._dib_bgra is None:
                return CaptureResult(status=CaptureStatus.ERROR, reason="bitblt_failed", fatal=False)

            cur = self._dib_bgra
            if (
                not force
                and rect == self._last_rect
                and self._prev_bgra is not None
                and self._prev_bgra.shape == cur.shape
                and np.array_equal(cur, self._prev_bgra)
            ):
                return CaptureResult(status=CaptureStatus.UNCHANGED)

            # Отдельный неалиасированный буфер для сравнения со следующим кадром
            if self._prev_bgra is None or self._prev_bgra.shape != cur.shape:
                self._prev_bgra = cur.copy()
            else:
                np.copyto(self._prev_bgra, cur)

            self._last_rect = rect
            rgb = np.ascontiguousarray(cur[:, :, 2::-1])
            return CaptureResult(status=CaptureStatus.FRAME, frame=rgb)
        except Exception as exc:
            logger.debug("BitBltScreenCapturer.grab failed: %s", exc)
            return CaptureResult(status=CaptureStatus.ERROR, reason=f"bitblt_exc: {exc}", fatal=False)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self._hbmp:
                self._gdi.delete_dib(self._mem_dc, self._hbmp, self._old_obj)
        except Exception as exc:
            logger.debug("BitBlt delete_dib failed: %s", exc)
        finally:
            self._hbmp = 0
            self._old_obj = 0
            self._dib_bgra = None
            self._prev_bgra = None
            self._dib_size = (0, 0)
        try:
            if self._mem_dc:
                self._gdi.delete_dc(self._mem_dc)
        except Exception as exc:
            logger.debug("BitBlt delete_dc failed: %s", exc)
        finally:
            self._mem_dc = 0
        try:
            if self._screen_dc:
                self._gdi.release_screen_dc(self._screen_dc)
        except Exception as exc:
            logger.debug("BitBlt release_screen_dc failed: %s", exc)
        finally:
            self._screen_dc = 0


class AdaptiveScreenCapturer:
    """Адаптивный захватчик: DXGI (primary) с транзиентным и фатальным откатом на BitBlt."""

    def __init__(
        self,
        *,
        primary: Optional[ScreenCapturer] = None,
        fallback_factory: Optional[Callable[[], ScreenCapturer]] = None,
    ) -> None:
        self._primary: Optional[ScreenCapturer] = primary
        self._fallback_factory = fallback_factory or BitBltScreenCapturer
        self._fallback: Optional[ScreenCapturer] = None
        self._closed: bool = False
        self._last_used_backend: str = "dxgi" if self._primary is not None else "bitblt"
        if self._primary is not None and self._primary.active_backend == "none":
            self._disable_primary("dxgi_init_unavailable")

    @property
    def active_backend(self) -> str:
        if self._closed:
            return "none"
        if self._primary is None:
            return self._fallback.active_backend if self._fallback is not None else "bitblt"
        return self._last_used_backend

    def _get_fallback(self) -> ScreenCapturer:
        if self._fallback is None:
            self._fallback = self._fallback_factory()
        return self._fallback

    def _disable_primary(self, reason: Optional[str]) -> None:
        prim = self._primary
        self._primary = None
        self._last_used_backend = "bitblt"
        if prim is not None:
            logger.warning("DXGI захват экрана недоступен (%s), переключаюсь на резервный BitBlt", reason)
            try:
                prim.close()
            except Exception as exc:
                logger.debug("Ошибка закрытия DXGI при переключении на BitBlt: %s", exc)

    def grab(
        self,
        x: int,
        y: int,
        width: int,
        height: int,
        *,
        force: bool = False,
    ) -> CaptureResult:
        if self._closed:
            return CaptureResult(status=CaptureStatus.ERROR, reason="capturer_closed", fatal=True)

        if self._primary is not None:
            res = self._primary.grab(x, y, width, height, force=force)
            if res.status != CaptureStatus.ERROR:
                self._last_used_backend = self._primary.active_backend
                return res
            if res.fatal:
                self._disable_primary(res.reason)
                return self._get_fallback().grab(x, y, width, height, force=True)
            # Транзиентный отказ (out_of_bounds / dxgi_no_frame_for_new_rect):
            # передаём исходный force, чтобы на статичном экране BitBlt возвращал UNCHANGED,
            # а при смене rect (rect != _last_rect) гарантированно снимал свежий FRAME.
            self._last_used_backend = "bitblt"
            return self._get_fallback().grab(x, y, width, height, force=force)

        self._last_used_backend = "bitblt"
        return self._get_fallback().grab(x, y, width, height, force=force)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._primary is not None:
            try:
                self._primary.close()
            except Exception:
                pass
            self._primary = None
        if self._fallback is not None:
            try:
                self._fallback.close()
            except Exception:
                pass
            self._fallback = None


def create_win32_screen_capturer() -> ScreenCapturer:
    """Создаёт AdaptiveScreenCapturer (DXGI через dxcam с авто-откатом на BitBlt)."""
    primary = DxgiScreenCapturer()
    return AdaptiveScreenCapturer(primary=primary, fallback_factory=BitBltScreenCapturer)
