"""macOS (Darwin) реализация адаптера PlatformAdapter для Dicto."""

from __future__ import annotations

import logging
import os
import plistlib
import shlex
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

import numpy as np

from dicto.platform.base import (
    CaptureResult,
    CaptureStatus,
    ClipboardSnapshot,
    CursorContext,
    PlatformAdapter,
    Rect,
    ScreenCapturer,
    SoundCue,
)

logger = logging.getLogger("dicto.platform.macos")

LAUNCH_AGENT_LABEL = "com.dicto.assistant"
PASTE_SETTLE_DELAY_SEC = 0.05


def _format_pynput_hotkey(hotkey: str) -> str:
    """Преобразует 'ctrl+alt+d' в формат pynput '<ctrl>+<alt>+d'."""
    mod_map = {
        "ctrl": "<ctrl>",
        "control": "<ctrl>",
        "alt": "<alt>",
        "option": "<alt>",
        "shift": "<shift>",
        "cmd": "<cmd>",
        "command": "<cmd>",
        "super": "<cmd>",
    }
    parts = [p.strip().lower() for p in hotkey.split("+") if p.strip()]
    return "+".join(mod_map.get(p, p) for p in parts)


def _escape_applescript_str(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


class MacOSSingleInstanceGuard:
    """Блокировка единственного экземпляра на macOS через POSIX file lock (fcntl.flock)."""

    def __init__(self, lock_file: Any, lock_path: Path) -> None:
        self._file: Optional[Any] = lock_file
        self._path = lock_path

    def release(self) -> None:
        f = self._file
        self._file = None
        if f is not None:
            try:
                import fcntl  # type: ignore

                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            except Exception:
                pass
            try:
                f.close()
            except Exception as exc:
                logger.debug("Не удалось закрыть lock-файл %s: %s", self._path, exc)

    def __enter__(self) -> "MacOSSingleInstanceGuard":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.release()


class MacScreenCapturer:
    """Захватчик области экрана на macOS (PIL.ImageGrab с детекцией UNCHANGED)."""

    def __init__(self) -> None:
        self._prev_rgb: Optional[np.ndarray] = None
        self._last_rect: Optional[tuple[int, int, int, int]] = None
        self._closed: bool = False

    @property
    def active_backend(self) -> str:
        return "mac_grab" if not self._closed else "none"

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
            from PIL import Image, ImageGrab

            bbox = (rect[0], rect[1], rect[0] + rect[2], rect[1] + rect[3])
            shot = ImageGrab.grab(bbox=bbox)
            if shot.size != (width, height):
                shot = shot.resize((width, height), Image.Resampling.BILINEAR)
            arr = np.ascontiguousarray(np.asarray(shot.convert("RGB"), dtype=np.uint8))

            if (
                not force
                and rect == self._last_rect
                and self._prev_rgb is not None
                and self._prev_rgb.shape == arr.shape
                and np.array_equal(arr, self._prev_rgb)
            ):
                return CaptureResult(status=CaptureStatus.UNCHANGED)

            self._prev_rgb = arr.copy()
            self._last_rect = rect
            return CaptureResult(status=CaptureStatus.FRAME, frame=arr)
        except Exception as exc:
            logger.debug("MacScreenCapturer.grab failed: %s", exc)
            return CaptureResult(status=CaptureStatus.ERROR, reason=f"mac_grab_failed: {exc}", fatal=False)

    def close(self) -> None:
        self._closed = True
        self._prev_rgb = None


class MacOSPlatform(PlatformAdapter):
    """Реализация системного слоя Dicto для macOS (Apple Silicon и Intel)."""

    def __init__(self, *, _runner: Optional[Callable[..., Any]] = None) -> None:
        self._runner = _runner or subprocess.run
        self._hotkeys: dict[str, Callable[[], None]] = {}
        self._hotkey_listener: Optional[Any] = None
        self._hotkey_lock = threading.Lock()
        self._cue_dir = Path(tempfile.gettempdir()) / "dicto-cues"

    def _run_osascript(self, script: str, *, timeout: float = 3.0) -> Optional[str]:
        try:
            proc = self._runner(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            if proc.returncode == 0:
                return (proc.stdout or "").strip()
        except Exception as exc:
            logger.debug("osascript failed: %s", exc)
        return None

    # 1. Глобальные горячие клавиши и ввод
    def _restart_hotkey_listener(self) -> None:
        if self._hotkey_listener is not None:
            try:
                self._hotkey_listener.stop()
            except Exception:
                pass
            self._hotkey_listener = None
        if not self._hotkeys:
            return
        try:
            from pynput import keyboard as pynput_kb  # type: ignore

            listener = pynput_kb.GlobalHotKeys(dict(self._hotkeys))
            listener.daemon = True
            listener.start()
            self._hotkey_listener = listener
        except Exception as exc:
            logger.warning(
                "Не удалось запустить глобальные хоткеи на macOS (проверьте pynput и разрешение Accessibility): %s",
                exc,
            )

    def register_hotkey(self, hotkey: str, callback: Callable[[], None]) -> Any:
        formatted = _format_pynput_hotkey(hotkey)
        with self._hotkey_lock:
            self._hotkeys[formatted] = callback
            self._restart_hotkey_listener()
        return formatted

    def unregister_all_hotkeys(self) -> None:
        with self._hotkey_lock:
            self._hotkeys.clear()
            self._restart_hotkey_listener()

    def send_hotkey(self, shortcut: str) -> None:
        parts = [p.strip().lower() for p in shortcut.split("+") if p.strip()]
        if not parts:
            return
        key = parts[-1]
        mods = set(parts[:-1])
        as_mods: list[str] = []
        if "cmd" in mods or "command" in mods or "super" in mods:
            as_mods.append("command down")
        if "ctrl" in mods or "control" in mods:
            as_mods.append("control down")
        if "alt" in mods or "option" in mods:
            as_mods.append("option down")
        if "shift" in mods:
            as_mods.append("shift down")

        key_esc = _escape_applescript_str(key)
        if as_mods:
            mod_clause = "{" + ", ".join(as_mods) + "}"
            script = f'tell application "System Events" to keystroke "{key_esc}" using {mod_clause}'
        else:
            script = f'tell application "System Events" to keystroke "{key_esc}"'
        self._run_osascript(script)

    def release_modifiers(self, modifiers: Sequence[str] = ("alt", "ctrl")) -> None:
        # На macOS AppleScript keystroke не требует принудительного KEYUP модификаторов
        return

    # 2. Буфер обмена, захват выделения и вставка
    def clipboard_copy(self, text: str, retries: int = 5, initial_delay: float = 0.02) -> bool:
        delay = initial_delay
        for attempt in range(retries):
            try:
                proc = self._runner(
                    ["pbcopy"],
                    input=text.encode("utf-8"),
                    capture_output=True,
                    timeout=2.0,
                    check=False,
                )
                if proc.returncode == 0:
                    return True
            except Exception as exc:
                if attempt == retries - 1:
                    logger.warning("clipboard_copy (pbcopy) не удался после %d попыток: %s", retries, exc)
                    return False
            time.sleep(delay)
            delay = min(delay * 2.0, 0.25)
        return False

    def clipboard_paste(self, retries: int = 5, initial_delay: float = 0.02) -> Optional[str]:
        delay = initial_delay
        for attempt in range(retries):
            try:
                proc = self._runner(
                    ["pbpaste"],
                    capture_output=True,
                    timeout=2.0,
                    check=False,
                )
                if proc.returncode == 0:
                    raw = proc.stdout
                    return raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
            except Exception as exc:
                if attempt == retries - 1:
                    logger.warning("clipboard_paste (pbpaste) не удался после %d попыток: %s", retries, exc)
                    return None
            time.sleep(delay)
            delay = min(delay * 2.0, 0.25)
        return None

    def clipboard_has_text(self) -> bool:
        info = self._run_osascript("clipboard info")
        if not info:
            return False
        low = info.lower()
        return ("utf8" in low) or ("unicode text" in low) or ("string" in low)

    def snapshot_clipboard(self) -> ClipboardSnapshot:
        if not self.clipboard_has_text():
            return ClipboardSnapshot(text=None, is_non_text=True)
        text = self.clipboard_paste()
        if text is None:
            return ClipboardSnapshot(text=None, is_non_text=True)
        return ClipboardSnapshot(text=text, is_non_text=False)

    def restore_clipboard(self, snapshot: ClipboardSnapshot) -> bool:
        if snapshot.is_non_text or snapshot.text is None:
            return True
        return self.clipboard_copy(snapshot.text)

    def paste_into_window(self, hwnd: Optional[int] = None) -> bool:
        if hwnd and hwnd > 0:
            if not self.attach_thread_input_and_focus(hwnd):
                logger.warning("Не удалось вернуть фокус целевому приложению pid=%s", hwnd)
                return False
            time.sleep(PASTE_SETTLE_DELAY_SEC)
        self.send_hotkey("cmd+v")
        return True

    def capture_selected_text(
        self,
        timeout_sec: float = 0.35,
        poll_interval_sec: float = 0.02,
    ) -> Optional[str]:
        if not self.clipboard_copy(""):
            return None
        time.sleep(PASTE_SETTLE_DELAY_SEC)
        self.send_hotkey("cmd+c")

        deadline = time.monotonic() + max(0.05, timeout_sec)
        while time.monotonic() < deadline:
            text = self.clipboard_paste(retries=1, initial_delay=0.01)
            if text:
                return text
            time.sleep(max(0.005, poll_interval_sec))
        return None

    # 3. Звуковые сигналы (Velvet Tap через встроенный afplay)
    def play_cue(self, cue: SoundCue) -> None:
        try:
            from dicto.audio.sounds import get_cue_wav_bytes

            self._cue_dir.mkdir(parents=True, exist_ok=True)
            wav_path = self._cue_dir / f"{cue.value}.wav"
            if not wav_path.exists() or wav_path.stat().st_size == 0:
                wav_path.write_bytes(get_cue_wav_bytes(cue))

            is_sync = cue in (SoundCue.RECORD_START, SoundCue.VOICE_EDIT_START, SoundCue.AI_LOOKUP_START)
            if is_sync:
                self._runner(["afplay", str(wav_path)], capture_output=True, timeout=2.0, check=False)
            else:
                def _play() -> None:
                    try:
                        self._runner(["afplay", str(wav_path)], capture_output=True, timeout=3.0, check=False)
                    except Exception as err:
                        logger.debug("Ошибка фонового воспроизведения %s: %s", cue, err)

                threading.Thread(target=_play, daemon=True, name=f"dicto-cue-{cue.value}").start()
        except Exception as exc:
            logger.debug("Не удалось воспроизвести сигнал %s на macOS: %s", cue, exc)

    # 4. Защита от повторного запуска и уведомления
    def _lock_file_path(self, app_id: str) -> Path:
        safe = "".join(ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in app_id)
        return Path(tempfile.gettempdir()) / f"{safe}.lock"

    def acquire_single_instance(self, app_id: str) -> Optional[MacOSSingleInstanceGuard]:
        lock_path = self._lock_file_path(app_id)
        try:
            import fcntl  # type: ignore

            f = open(lock_path, "a+")
            try:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                f.close()
                return None
            return MacOSSingleInstanceGuard(f, lock_path)
        except ImportError:
            return None
        except Exception as exc:
            logger.warning("acquire_single_instance на macOS failed: %s", exc)
            return None

    def is_instance_running(self, app_id: str) -> bool:
        guard = self.acquire_single_instance(app_id)
        if guard is None:
            return True
        guard.release()
        return False

    def show_alert(self, title: str, message: str, level: str = "info") -> None:
        t_esc = _escape_applescript_str(title)
        m_esc = _escape_applescript_str(message)
        icon = "critical" if level.lower() == "error" else "informational"
        self._run_osascript(f'display alert "{t_esc}" message "{m_esc}" as {icon}', timeout=30.0)

    # 5. Автозапуск через LaunchAgents
    def _launch_agent_path(self, app_name: str) -> Path:
        safe = "".join(ch.lower() if ch.isalnum() else "-" for ch in app_name).strip("-") or "dicto"
        return Path.home() / "Library" / "LaunchAgents" / f"com.{safe}.assistant.plist"

    def is_autostart_enabled(self, app_name: str) -> bool:
        return self._launch_agent_path(app_name).exists()

    def set_autostart(self, app_name: str, command: str, enabled: bool) -> bool:
        plist_path = self._launch_agent_path(app_name)
        try:
            if enabled:
                plist_path.parent.mkdir(parents=True, exist_ok=True)
                args = shlex.split(command) if command else []
                payload = {
                    "Label": plist_path.stem,
                    "ProgramArguments": args,
                    "RunAtLoad": True,
                }
                with open(plist_path, "wb") as f:
                    plistlib.dump(payload, f)
            else:
                if plist_path.exists():
                    plist_path.unlink()
            return True
        except Exception as exc:
            logger.error("Ошибка изменения автозапуска macOS %s: %s", app_name, exc)
            return False

    # 6. Контекстное меню Проводника (неприменимо на macOS)
    def is_context_menu_registered(self) -> bool:
        return False

    def register_context_menu(self, python_exe: Path, script_path: Path) -> int:
        return 0

    def unregister_context_menu(self) -> int:
        return 0

    # 7. Оформление и фокус окон (идентификатор = PID приложения)
    def get_foreground_window(self) -> int:
        out = self._run_osascript(
            'tell application "System Events" to get unix id of first application process whose frontmost is true'
        )
        try:
            return int(out) if out else 0
        except ValueError:
            return 0

    def get_window_title(self, hwnd: int) -> str:
        if not hwnd or hwnd <= 0:
            return ""
        script = (
            'tell application "System Events" to get name of front window of '
            f"(first application process whose unix id is {int(hwnd)})"
        )
        out = self._run_osascript(script)
        return out or ""

    def is_window_valid(self, hwnd: int) -> bool:
        if not hwnd or hwnd <= 0:
            return False
        try:
            os.kill(int(hwnd), 0)
            return True
        except Exception:
            return False

    def set_foreground_window(self, hwnd: int) -> bool:
        if not hwnd or hwnd <= 0:
            return False
        script = (
            'tell application "System Events" to set frontmost of '
            f"(first application process whose unix id is {int(hwnd)}) to true"
        )
        return self._run_osascript(script) is not None

    def attach_thread_input_and_focus(self, hwnd: int) -> bool:
        return self.set_foreground_window(hwnd)

    def get_cursor_context(self) -> CursorContext:
        x, y = 0, 0
        work = Rect(0, 0, 1440, 900)
        try:
            import Quartz  # type: ignore

            evt = Quartz.CGEventCreate(None)
            loc = Quartz.CGEventGetLocation(evt)
            x, y = int(loc.x), int(loc.y)
            bounds = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
            work = Rect(
                int(bounds.origin.x),
                int(bounds.origin.y) + 25,
                int(bounds.origin.x + bounds.size.width),
                int(bounds.origin.y + bounds.size.height) - 60,
            )
        except Exception as exc:
            logger.debug("get_cursor_context fallback on macOS: %s", exc)
        return CursorContext(x=x, y=y, work_area=work)

    def set_process_dpi_aware(self) -> None:
        # macOS Retina DPI масштабируется нативно самой системой
        return

    def create_screen_capturer(self) -> Optional[ScreenCapturer]:
        return MacScreenCapturer()

    def apply_window_chrome(
        self,
        hwnd: int,
        *,
        topmost: bool = False,
        no_activate: bool = False,
        click_through: bool = False,
        dark_titlebar: bool = False,
        liquid_glass: bool = False,
        border_color: Optional[int] = None,
        exclude_from_capture: bool = False,
    ) -> Optional[bool]:
        # На macOS Tkinter Toplevel не поддерживает нативное исключение окна из захвата экрана —
        # возвращаем False, чтобы DashboardWindow безопасно использовал статичный снимок без «зеркального тоннеля».
        if exclude_from_capture:
            return False
        return None

    # 8. Среда выполнения и нативные библиотеки
    def shared_lib_filename(self, stem: str) -> str:
        clean = stem
        if clean.lower().endswith(".dylib"):
            clean = clean[:-6]
        if clean.startswith("lib"):
            return f"{clean}.dylib"
        return f"lib{clean}.dylib"

    def register_runtime_library_dirs(self, dirs: Sequence[Path]) -> None:
        current = os.environ.get("DYLD_LIBRARY_PATH", "")
        new_entries: list[str] = []
        for d in dirs:
            if not d:
                continue
            d_str = str(d)
            if os.path.isdir(d_str) and d_str not in current:
                new_entries.append(d_str)
        if new_entries:
            os.environ["DYLD_LIBRARY_PATH"] = os.pathsep.join(
                new_entries + ([current] if current else [])
            )

    def get_app_data_dir(self, app_dir: Path) -> Path:
        env_override = os.environ.get("DICTO_DATA_DIR", "").strip()
        if env_override:
            return Path(env_override).expanduser().resolve()
        return Path(app_dir).resolve()

    def open_path(self, path: Path) -> None:
        subprocess.Popen(["open", str(path)], close_fds=True)

    def spawn_detached(self, args: Sequence[str], cwd: Optional[Path] = None) -> None:
        subprocess.Popen(
            list(args),
            cwd=str(cwd) if cwd is not None else None,
            start_new_session=True,
            close_fds=True,
        )
