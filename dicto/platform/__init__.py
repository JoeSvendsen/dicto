"""Фабрика платформенного адаптера Dicto."""

from __future__ import annotations

import sys
from typing import Optional

from dicto.platform.base import (
    CaptureResult,
    CaptureStatus,
    ClipboardSnapshot,
    CursorContext,
    PlatformAdapter,
    Point,
    Rect,
    ScreenCapturer,
    SingleInstanceGuard,
    SoundCue,
)

_cached_platform: Optional[PlatformAdapter] = None


def get_platform() -> PlatformAdapter:
    """Возвращает адаптер для текущей ОС. Сейчас реализована только Windows."""
    global _cached_platform
    if _cached_platform is not None:
        return _cached_platform
    if sys.platform == "win32":
        from dicto.platform.win32 import Win32Platform

        _cached_platform = Win32Platform()
        return _cached_platform
    if sys.platform == "darwin":
        from dicto.platform.macos import MacOSPlatform

        _cached_platform = MacOSPlatform()
        return _cached_platform
    raise NotImplementedError(
        f"Платформа '{sys.platform}' пока не поддерживается. "
        "Реализуйте dicto.platform.base.PlatformAdapter для этой ОС."
    )


def reset_platform_cache() -> None:
    """Сбрасывает кэш платформенного адаптера (для тестов)."""
    global _cached_platform
    _cached_platform = None


__all__ = [
    "CaptureResult",
    "CaptureStatus",
    "ClipboardSnapshot",
    "CursorContext",
    "PlatformAdapter",
    "Point",
    "Rect",
    "ScreenCapturer",
    "SingleInstanceGuard",
    "SoundCue",
    "get_platform",
    "reset_platform_cache",
]
