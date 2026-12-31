"""Тесты Windows-реализации PlatformAdapter (S2)."""

from __future__ import annotations

import sys
from unittest.mock import MagicMock, patch

import pytest

from dicto.platform import get_platform, reset_platform_cache
from dicto.platform.base import ClipboardSnapshot, SoundCue


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 tests")
def test_win32_shared_lib_filename():
    reset_platform_cache()
    platform = get_platform()
    assert platform.shared_lib_filename("tinyasr") == "tinyasr.dll"
    assert platform.shared_lib_filename("tinyasr.dll") == "tinyasr.dll"


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 tests")
def test_win32_single_instance_and_non_owning_check():
    reset_platform_cache()
    platform = get_platform()
    mutex_name = "Dicto_Test_Mutex_Unique_928374"

    assert platform.is_instance_running(mutex_name) is False
    guard = platform.acquire_single_instance(mutex_name)
    assert guard is not None
    try:
        assert platform.is_instance_running(mutex_name) is True
        second = platform.acquire_single_instance(mutex_name)
        assert second is None
    finally:
        guard.release()

    assert platform.is_instance_running(mutex_name) is False


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 tests")
def test_win32_show_alert_uses_messagebox_levels():
    reset_platform_cache()
    platform = get_platform()
    mock_mb = MagicMock()
    with patch.object(platform._user32, "MessageBoxW", mock_mb):
        platform.show_alert("Dicto", "ok", level="info")
        platform.show_alert("Dicto", "warn", level="warning")
        platform.show_alert("Dicto", "err", level="error")
    assert mock_mb.call_count == 3


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 tests")
def test_win32_clipboard_snapshot_preserves_non_text():
    reset_platform_cache()
    platform = get_platform()
    with patch.object(platform, "clipboard_has_text", return_value=False):
        snap = platform.snapshot_clipboard()
    assert snap.is_non_text is True
    with patch.object(platform, "clipboard_copy") as mock_copy:
        assert platform.restore_clipboard(snap) is True
        mock_copy.assert_not_called()

    text_snap = ClipboardSnapshot(text="hello", is_non_text=False)
    with patch.object(platform, "clipboard_copy", return_value=True) as mock_copy:
        assert platform.restore_clipboard(text_snap) is True
        mock_copy.assert_called_once_with("hello")


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 tests")
def test_win32_play_cue_does_not_raise():
    reset_platform_cache()
    platform = get_platform()
    with patch("winsound.Beep"), patch("winsound.MessageBeep"):
        for cue in SoundCue:
            platform.play_cue(cue)


def test_get_platform_non_win32_raises_not_implemented(monkeypatch):
    reset_platform_cache()
    monkeypatch.setattr(sys, "platform", "freebsd")
    try:
        with pytest.raises(NotImplementedError):
            get_platform()
    finally:
        reset_platform_cache()


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 tests")
def test_win32_focus_guard_returns_false_when_foreground_stays_other_window():
    reset_platform_cache()
    plat = get_platform()
    with patch.object(plat, "is_window_valid", return_value=True), \
         patch.object(plat, "get_foreground_window", return_value=200), \
         patch.object(plat._user32, "SetForegroundWindow", return_value=0):
        assert plat.set_foreground_window(100) is False
        assert plat.attach_thread_input_and_focus(100) is False
