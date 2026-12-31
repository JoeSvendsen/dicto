"""Кроссплатформенные юнит-тесты адаптера MacOSPlatform (гоняются на любой ОС через DI/моки)."""

from __future__ import annotations

import plistlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

from dicto.platform import CaptureStatus, SoundCue, get_platform, reset_platform_cache
from dicto.platform.macos import MacOSPlatform, MacScreenCapturer, _format_pynput_hotkey


def test_format_pynput_hotkey():
    assert _format_pynput_hotkey("ctrl+alt+d") == "<ctrl>+<alt>+d"
    assert _format_pynput_hotkey("Cmd+Shift+V") == "<cmd>+<shift>+v"


def test_macos_platform_shared_lib_filename():
    plat = MacOSPlatform()
    assert plat.shared_lib_filename("tinyasr") == "libtinyasr.dylib"
    assert plat.shared_lib_filename("libtinyasr.dylib") == "libtinyasr.dylib"
    assert plat.apply_window_chrome(123, exclude_from_capture=True) is False
    assert plat.apply_window_chrome(123, topmost=True) is None


def test_macos_clipboard_paste_and_focus_via_runner():
    calls: list[list[str]] = []
    clipboard_store = {"text": "old clipboard"}

    def fake_runner(cmd, **kwargs):
        calls.append(list(cmd))
        exe = cmd[0]
        if exe == "pbcopy":
            clipboard_store["text"] = kwargs["input"].decode("utf-8")
            return SimpleNamespace(returncode=0, stdout=b"")
        if exe == "pbpaste":
            return SimpleNamespace(returncode=0, stdout=clipboard_store["text"].encode("utf-8"))
        if exe == "osascript":
            script = cmd[2]
            if script == "clipboard info":
                return SimpleNamespace(returncode=0, stdout="«class utf8», 13")
            if "unix id of first application process" in script:
                return SimpleNamespace(returncode=0, stdout="4321")
            if "name of front window" in script:
                return SimpleNamespace(returncode=0, stdout="Notes — Dicto")
            if "set frontmost" in script or "keystroke" in script:
                return SimpleNamespace(returncode=0, stdout="")
        return SimpleNamespace(returncode=0, stdout="")

    plat = MacOSPlatform(_runner=fake_runner)

    snap = plat.snapshot_clipboard()
    assert snap.is_non_text is False
    assert snap.text == "old clipboard"

    assert plat.get_foreground_window() == 4321
    assert plat.get_window_title(4321) == "Notes — Dicto"

    assert plat.clipboard_copy("Привет, Mac!") is True
    assert plat.clipboard_paste() == "Привет, Mac!"

    with patch("dicto.platform.macos.time.sleep", return_value=None):
        assert plat.paste_into_window(4321) is True

    # Убеждаемся, что отправлен именно Cmd+V (command down)
    keystroke_cmds = [c[2] for c in calls if c[0] == "osascript" and "keystroke" in c[2]]
    assert any('"v" using {command down}' in s for s in keystroke_cmds)

    assert plat.restore_clipboard(snap) is True
    assert clipboard_store["text"] == "old clipboard"


def test_macos_play_cue_invokes_afplay_with_wav(tmp_path: Path):
    played: list[list[str]] = []

    def fake_runner(cmd, **kwargs):
        played.append(list(cmd))
        return SimpleNamespace(returncode=0, stdout=b"")

    plat = MacOSPlatform(_runner=fake_runner)
    plat._cue_dir = tmp_path / "cues"
    plat.play_cue(SoundCue.RECORD_START)

    assert len(played) == 1
    assert played[0][0] == "afplay"
    wav_file = Path(played[0][1])
    assert wav_file.exists() and wav_file.stat().st_size > 1000


def test_macos_autostart_launch_agent_plist(tmp_path: Path):
    plat = MacOSPlatform()
    plist_file = tmp_path / "com.dicto.assistant.plist"
    with patch.object(plat, "_launch_agent_path", return_value=plist_file):
        assert plat.is_autostart_enabled("Dicto") is False
        assert plat.set_autostart("Dicto", "/usr/bin/python3 -m dicto", True) is True
        assert plat.is_autostart_enabled("Dicto") is True
        data = plistlib.loads(plist_file.read_bytes())
        assert data["ProgramArguments"] == ["/usr/bin/python3", "-m", "dicto"]
        assert data["RunAtLoad"] is True

        assert plat.set_autostart("Dicto", "", False) is True
        assert plat.is_autostart_enabled("Dicto") is False


def test_mac_screen_capturer_detects_unchanged_frame():
    img1 = Image.fromarray(np.full((20, 30, 3), 90, dtype=np.uint8), mode="RGB")
    img2 = Image.fromarray(np.full((20, 30, 3), 180, dtype=np.uint8), mode="RGB")

    cap = MacScreenCapturer()
    with patch("PIL.ImageGrab.grab", side_effect=[img1, img1, img2]):
        r1 = cap.grab(0, 0, 30, 20)
        assert r1.status == CaptureStatus.FRAME
        r2 = cap.grab(0, 0, 30, 20)
        assert r2.status == CaptureStatus.UNCHANGED
        r3 = cap.grab(0, 0, 30, 20)
        assert r3.status == CaptureStatus.FRAME
    cap.close()
    assert cap.active_backend == "none"


def test_platform_factory_selects_macos_on_darwin():
    reset_platform_cache()
    try:
        with patch("dicto.platform.sys.platform", "darwin"):
            plat = get_platform()
            assert isinstance(plat, MacOSPlatform)
    finally:
        reset_platform_cache()
