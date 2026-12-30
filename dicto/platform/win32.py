"""Windows (Win32) реализация адаптера PlatformAdapter."""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
import threading
import time
import winreg
import winsound
from ctypes import wintypes
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

import keyboard
import pyperclip

from dicto.platform import win32_capture, win32_context_menu
from dicto.platform.base import (
    ClipboardSnapshot,
    CursorContext,
    PlatformAdapter,
    Rect,
    ScreenCapturer,
    SoundCue,
)

logger = logging.getLogger("dicto.platform.win32")

ERROR_ALREADY_EXISTS = 183
SYNCHRONIZE = 0x00100000
MB_OK = 0x00000000
MB_ICONINFORMATION = 0x00000040
MB_ICONWARNING = 0x00000030
MB_ICONERROR = 0x00000010
MB_TOPMOST = 0x00040000
CF_UNICODETEXT = 13

SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
HWND_TOPMOST = -1

VK_CONTROL = 0x11
VK_MENU = 0x12
KEYEVENTF_KEYUP = 0x0002

AUTOSTART_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
PASTE_SETTLE_DELAY_SEC = 0.05

try:
    import win32clipboard  # type: ignore
except ImportError:
    win32clipboard = None

try:
    import win32gui  # type: ignore
except ImportError:
    win32gui = None

try:
    import win32process  # type: ignore
except ImportError:
    win32process = None


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_ulong),
        ("rcMonitor", _RECT),
        ("rcWork", _RECT),
        ("dwFlags", ctypes.c_ulong),
    ]


def _bind_win32_types(kernel32: Any, user32: Any) -> None:
    """Объявляет 64-битные сигнатуры Win32 HANDLE/HWND/HMONITOR."""
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.OpenMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD

    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.AttachThreadInput.restype = wintypes.BOOL
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
    if hasattr(user32, "SetWindowDisplayAffinity"):
        user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
    user32.MonitorFromPoint.argtypes = [_POINT, wintypes.DWORD]
    user32.MonitorFromPoint.restype = wintypes.HANDLE
    user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MONITORINFO)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL


class Win32SingleInstanceGuard:
    """Владеющий guard на базе именованного Win32 Mutex."""

    def __init__(self, handle: int, kernel32: Any = None):
        self._handle: Optional[int] = handle
        self._kernel32 = kernel32

    def release(self) -> None:
        if self._handle:
            try:
                k32 = self._kernel32 if self._kernel32 is not None else ctypes.WinDLL("kernel32", use_last_error=True)
                k32.CloseHandle(self._handle)
            except Exception as exc:
                logger.warning("Не удалось освободить mutex handle: %s", exc)
            finally:
                self._handle = None

    def __enter__(self) -> "Win32SingleInstanceGuard":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.release()


class Win32Platform(PlatformAdapter):
    """Полная реализация системного слоя для Windows 10/11."""

    def __init__(self) -> None:
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        _bind_win32_types(self._kernel32, self._user32)
        self._dll_dir_handles: list[Any] = []

    # 1. Горячие клавиши и ввод
    def register_hotkey(self, hotkey: str, callback: Callable[[], None]) -> Any:
        return keyboard.add_hotkey(hotkey, callback)

    def unregister_all_hotkeys(self) -> None:
        try:
            keyboard.unhook_all_hotkeys()
        except Exception as exc:
            logger.warning("Ошибка снятия горячих клавиш: %s", exc)

    def send_hotkey(self, shortcut: str) -> None:
        keyboard.send(shortcut)

    def release_modifiers(self, modifiers: Sequence[str] = ("alt", "ctrl")) -> None:
        for mod in modifiers:
            try:
                keyboard.release(mod)
            except Exception as exc:
                logger.debug("Не удалось отпустить модификатор %s: %s", mod, exc)
        # Дополнительный низкоуровневый KEYUP для Alt/Ctrl
        vk_map = {"alt": VK_MENU, "ctrl": VK_CONTROL}
        for mod in modifiers:
            vk = vk_map.get(mod.lower())
            if vk is not None:
                try:
                    self._user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
                except Exception as exc:
                    logger.debug("keybd_event KEYUP %s failed: %s", mod, exc)

    # 2. Буфер обмена, захват выделения и вставка
    def clipboard_copy(self, text: str, retries: int = 5, initial_delay: float = 0.02) -> bool:
        delay = initial_delay
        for attempt in range(retries):
            try:
                pyperclip.copy(text)
                return True
            except Exception as exc:
                if attempt == retries - 1:
                    logger.warning("clipboard_copy не удался после %d попыток: %s", retries, exc)
                    return False
                time.sleep(delay)
                delay = min(delay * 2.0, 0.25)
        return False

    def clipboard_paste(self, retries: int = 5, initial_delay: float = 0.02) -> Optional[str]:
        delay = initial_delay
        for attempt in range(retries):
            try:
                return pyperclip.paste()
            except Exception as exc:
                if attempt == retries - 1:
                    logger.warning("clipboard_paste не удался после %d попыток: %s", retries, exc)
                    return None
                time.sleep(delay)
                delay = min(delay * 2.0, 0.25)
        return None

    def clipboard_has_text(self) -> bool:
        if win32clipboard is not None:
            try:
                win32clipboard.OpenClipboard()
                try:
                    return bool(win32clipboard.IsClipboardFormatAvailable(CF_UNICODETEXT))
                finally:
                    win32clipboard.CloseClipboard()
            except Exception as exc:
                logger.debug("win32clipboard check failed: %s", exc)
        # Fallback через user32
        try:
            if self._user32.OpenClipboard(0):
                try:
                    return bool(self._user32.IsClipboardFormatAvailable(CF_UNICODETEXT))
                finally:
                    self._user32.CloseClipboard()
        except Exception as exc:
            logger.debug("user32 clipboard check failed: %s", exc)
        # Безопасное предположение: считаем, что формат может быть не-текстовым
        return False

    def snapshot_clipboard(self) -> ClipboardSnapshot:
        has_text = self.clipboard_has_text()
        if not has_text:
            return ClipboardSnapshot(text=None, is_non_text=True)
        text = self.clipboard_paste()
        if text is None:
            return ClipboardSnapshot(text=None, is_non_text=True)
        return ClipboardSnapshot(text=text, is_non_text=False)

    def restore_clipboard(self, snapshot: ClipboardSnapshot) -> bool:
        if snapshot.is_non_text:
            return True
        if snapshot.text is None:
            return True
        return self.clipboard_copy(snapshot.text)

    def paste_into_window(self, hwnd: Optional[int] = None) -> bool:
        if hwnd and hwnd > 0:
            if not self.attach_thread_input_and_focus(hwnd):
                logger.warning("Не удалось вернуть фокус целевому окну hwnd=%s", hwnd)
                return False
            time.sleep(PASTE_SETTLE_DELAY_SEC)
        self.release_modifiers(("alt",))
        time.sleep(0.015)
        self.send_hotkey("ctrl+v")
        return True

    def capture_selected_text(
        self,
        timeout_sec: float = 0.35,
        poll_interval_sec: float = 0.02,
    ) -> Optional[str]:
        self.release_modifiers(("alt",))
        if not self.clipboard_copy(""):
            return None
        time.sleep(PASTE_SETTLE_DELAY_SEC)
        self.send_hotkey("ctrl+c")

        deadline = time.monotonic() + max(0.05, timeout_sec)
        while time.monotonic() < deadline:
            text = self.clipboard_paste(retries=1, initial_delay=0.01)
            if text:
                return text
            time.sleep(max(0.005, poll_interval_sec))
        return None

    # 3. Звуковые сигналы (мягкий профиль Velvet Tap из памяти, без системного писка)
    def play_cue(self, cue: SoundCue) -> None:
        try:
            from dicto.audio.sounds import get_cue_wav_bytes

            wav_bytes = get_cue_wav_bytes(cue)
            flags = winsound.SND_MEMORY | winsound.SND_NODEFAULT
            # Стартовые звуки воспроизводим синхронно (~100 мс), чтобы они не попали в микрофон;
            # остальные — в отдельном потоке, т.к. Windows запрещает SND_MEMORY | SND_ASYNC.
            is_sync = cue in (SoundCue.RECORD_START, SoundCue.VOICE_EDIT_START, SoundCue.AI_LOOKUP_START)
            if is_sync:
                winsound.PlaySound(wav_bytes, flags)
            else:
                def _play() -> None:
                    try:
                        winsound.PlaySound(wav_bytes, flags)
                    except Exception as err:
                        logger.debug("Ошибка фонового воспроизведения %s: %s", cue, err)

                threading.Thread(target=_play, daemon=True, name=f"dicto-cue-{cue.value}").start()
        except Exception as exc:
            logger.debug("Не удалось воспроизвести сигнал %s: %s", cue, exc)

    # 4. Защита от повторного запуска и уведомления
    def acquire_single_instance(self, app_id: str) -> Optional[Win32SingleInstanceGuard]:
        ctypes.set_last_error(0)
        handle = self._kernel32.CreateMutexW(None, True, app_id)
        last_err = ctypes.get_last_error()
        if not handle:
            logger.error("CreateMutexW вернул NULL для %s (err=%s)", app_id, last_err)
            return None
        if last_err == ERROR_ALREADY_EXISTS:
            self._kernel32.CloseHandle(handle)
            return None
        return Win32SingleInstanceGuard(handle, kernel32=self._kernel32)

    def is_instance_running(self, app_id: str) -> bool:
        h_mutex = self._kernel32.OpenMutexW(SYNCHRONIZE, False, app_id)
        if h_mutex:
            try:
                self._kernel32.CloseHandle(h_mutex)
            except Exception as exc:
                logger.debug("CloseHandle(OpenMutexW) failed: %s", exc)
            return True
        return False

    def show_alert(self, title: str, message: str, level: str = "info") -> None:
        icon_map = {
            "info": MB_ICONINFORMATION,
            "warning": MB_ICONWARNING,
            "error": MB_ICONERROR,
        }
        icon = icon_map.get(level.lower(), MB_ICONINFORMATION)
        try:
            self._user32.MessageBoxW(0, message, title, MB_OK | icon | MB_TOPMOST)
        except Exception as exc:
            logger.error("show_alert fallback [%s] %s: %s (%s)", level, title, message, exc)

    # 5. Автозапуск
    def is_autostart_enabled(self, app_name: str) -> bool:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, winreg.KEY_READ) as key:
                val, _ = winreg.QueryValueEx(key, app_name)
                return bool(val)
        except FileNotFoundError:
            return False
        except Exception as exc:
            logger.warning("Ошибка чтения автозапуска %s: %s", app_name, exc)
            return False

    def set_autostart(self, app_name: str, command: str, enabled: bool) -> bool:
        try:
            if enabled:
                with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, command)
            else:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
                    try:
                        winreg.DeleteValue(key, app_name)
                    except FileNotFoundError:
                        pass
            return True
        except Exception as exc:
            logger.error("Ошибка изменения автозапуска %s: %s", app_name, exc)
            return False

    # 6. Контекстное меню проводника
    def is_context_menu_registered(self) -> bool:
        return win32_context_menu.is_registered()

    def register_context_menu(self, python_exe: Path, script_path: Path) -> int:
        return win32_context_menu.register_menu(python_exe=python_exe, script_path=script_path)

    def unregister_context_menu(self) -> int:
        return win32_context_menu.unregister_menu()

    # 7. Оформление и фокус окон
    def get_foreground_window(self) -> int:
        try:
            if win32gui is not None:
                return int(win32gui.GetForegroundWindow() or 0)
            return int(self._user32.GetForegroundWindow() or 0)
        except Exception as exc:
            logger.debug("get_foreground_window failed: %s", exc)
            return 0

    def get_window_title(self, hwnd: int) -> str:
        if not hwnd or hwnd <= 0:
            return ""
        try:
            if win32gui is not None:
                return str(win32gui.GetWindowText(hwnd) or "").strip()
            buf = ctypes.create_unicode_buffer(256)
            length = self._user32.GetWindowTextW(hwnd, buf, len(buf))
            return buf.value[:length].strip() if length > 0 else ""
        except Exception as exc:
            logger.debug("get_window_title(%s) failed: %s", hwnd, exc)
            return ""

    def is_window_valid(self, hwnd: int) -> bool:
        if not hwnd or hwnd <= 0:
            return False
        try:
            if win32gui is not None:
                return bool(win32gui.IsWindow(hwnd))
            return bool(self._user32.IsWindow(hwnd))
        except Exception:
            return False

    def set_foreground_window(self, hwnd: int) -> bool:
        if not self.is_window_valid(hwnd):
            return False
        try:
            if win32gui is not None:
                if win32gui.IsIconic(hwnd):
                    win32gui.ShowWindow(hwnd, 9)  # SW_RESTORE
                win32gui.SetForegroundWindow(hwnd)
            else:
                ok = bool(self._user32.SetForegroundWindow(hwnd))
                if not ok:
                    return False
            return self.get_foreground_window() == hwnd
        except Exception as exc:
            logger.debug("set_foreground_window(%s) failed: %s", hwnd, exc)
            return False

    def attach_thread_input_and_focus(self, hwnd: int) -> bool:
        if not self.is_window_valid(hwnd):
            return False
        fg = self.get_foreground_window()
        if fg == hwnd:
            return True
        if win32process is not None and fg:
            attached = False
            fg_tid = 0
            cur_tid = 0
            try:
                fg_tid, _ = win32process.GetWindowThreadProcessId(fg)
                cur_tid = self._kernel32.GetCurrentThreadId()
                if fg_tid and cur_tid and fg_tid != cur_tid:
                    attached = bool(self._user32.AttachThreadInput(fg_tid, cur_tid, True))
                self.set_foreground_window(hwnd)
            except Exception as exc:
                logger.debug("attach_thread_input_and_focus failed: %s", exc)
            finally:
                if attached:
                    try:
                        self._user32.AttachThreadInput(fg_tid, cur_tid, False)
                    except Exception:
                        pass
            return self.get_foreground_window() == hwnd
        return self.set_foreground_window(hwnd)

    def get_cursor_context(self) -> CursorContext:
        x, y = 0, 0
        work = Rect(0, 0, 1920, 1080)
        try:
            pt = _POINT()
            if hasattr(self._user32, "GetCursorPos") and self._user32.GetCursorPos(ctypes.byref(pt)):
                x, y = int(pt.x), int(pt.y)
            if hasattr(self._user32, "MonitorFromPoint"):
                h_mon = self._user32.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
                mi = _MONITORINFO()
                mi.cbSize = ctypes.sizeof(_MONITORINFO)
                if h_mon and self._user32.GetMonitorInfoW(h_mon, ctypes.byref(mi)):
                    rc = mi.rcWork
                    work = Rect(int(rc.left), int(rc.top), int(rc.right), int(rc.bottom))
                    return CursorContext(x=x, y=y, work_area=work)
            sw = int(self._user32.GetSystemMetrics(0) or 1920)
            sh = int(self._user32.GetSystemMetrics(1) or 1080)
            work = Rect(0, 0, sw, sh)
        except Exception as exc:
            logger.debug("get_cursor_context fallback: %s", exc)
        return CursorContext(x=x, y=y, work_area=work)

    def set_process_dpi_aware(self) -> None:
        try:
            self._user32.SetProcessDPIAware()
        except Exception as exc:
            logger.debug("SetProcessDPIAware skipped: %s", exc)

    def create_screen_capturer(self) -> Optional[ScreenCapturer]:
        return win32_capture.create_win32_screen_capturer()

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
        if not hwnd or hwnd <= 0:
            return False if exclude_from_capture else None
        exclude_ok: Optional[bool] = True if exclude_from_capture else None
        try:
            root_hwnd = self._user32.GetAncestor(hwnd, 2) or hwnd  # GA_ROOT
            if exclude_from_capture:
                if hasattr(self._user32, "SetWindowDisplayAffinity"):
                    # WDA_EXCLUDEFROMCAPTURE (0x11): окно видно пользователю, но прозрачно для захвата экрана
                    ok = bool(self._user32.SetWindowDisplayAffinity(root_hwnd, 0x00000011))
                    if not ok:
                        err = ctypes.get_last_error()
                        logger.warning(
                            "SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE) вернул False (err=%s)",
                            err,
                        )
                        exclude_ok = False
                else:
                    logger.warning("SetWindowDisplayAffinity недоступен в user32")
                    exclude_ok = False
            if liquid_glass or dark_titlebar or border_color is not None:
                dwmapi = getattr(ctypes.windll, "dwmapi", None)
                if dwmapi is not None:
                    if liquid_glass:
                        corner = ctypes.c_int(2)  # DWMWCP_ROUND
                        dwmapi.DwmSetWindowAttribute(root_hwnd, 33, ctypes.byref(corner), ctypes.sizeof(corner))
                        backdrop = ctypes.c_int(3)  # DWMSBT_TRANSIENTWINDOW (Acrylic)
                        dwmapi.DwmSetWindowAttribute(root_hwnd, 38, ctypes.byref(backdrop), ctypes.sizeof(backdrop))
                    if dark_titlebar:
                        dark = ctypes.c_int(1)
                        dwmapi.DwmSetWindowAttribute(root_hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
                    if border_color is not None:
                        bc = ctypes.c_int(border_color)
                        dwmapi.DwmSetWindowAttribute(root_hwnd, 34, ctypes.byref(bc), ctypes.sizeof(bc))

            if click_through or no_activate:
                gwl_exstyle = -20
                ws_ex_transparent = 0x00000020
                ws_ex_layered = 0x00080000
                ws_ex_noactivate = 0x08000000
                style = self._user32.GetWindowLongW(root_hwnd, gwl_exstyle)
                if click_through:
                    style |= ws_ex_transparent | ws_ex_layered
                if no_activate:
                    style |= ws_ex_noactivate
                self._user32.SetWindowLongW(root_hwnd, gwl_exstyle, style)

            if topmost:
                flags = SWP_NOMOVE | SWP_NOSIZE | (SWP_NOACTIVATE if no_activate else 0)
                self._user32.SetWindowPos(root_hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
        except Exception as exc:
            logger.debug("apply_window_chrome failed: %s", exc)
            if exclude_from_capture:
                return False
        return exclude_ok

    # 8. Среда выполнения и нативные библиотеки
    def shared_lib_filename(self, stem: str) -> str:
        clean = stem[:-4] if stem.lower().endswith(".dll") else stem
        return f"{clean}.dll"

    def register_runtime_library_dirs(self, dirs: Sequence[Path]) -> None:
        current_path = os.environ.get("PATH", "")
        new_entries: list[str] = []
        for d in dirs:
            if not d:
                continue
            d_str = str(d)
            if os.path.isdir(d_str):
                if hasattr(os, "add_dll_directory"):
                    try:
                        self._dll_dir_handles.append(os.add_dll_directory(d_str))
                    except OSError as exc:
                        logger.debug("add_dll_directory(%s) failed: %s", d_str, exc)
                if d_str not in current_path:
                    new_entries.append(d_str)
        if new_entries:
            os.environ["PATH"] = os.pathsep.join(new_entries + ([current_path] if current_path else []))

    def get_app_data_dir(self, app_dir: Path) -> Path:
        env_override = os.environ.get("DICTO_DATA_DIR", "").strip()
        if env_override:
            return Path(env_override).expanduser().resolve()
        return Path(app_dir).resolve()

    def open_path(self, path: Path) -> None:
        os.startfile(str(path))

    def spawn_detached(self, args: Sequence[str], cwd: Optional[Path] = None) -> None:
        flags = 0x00000200 | 0x00000008 | 0x08000000  # GROUP | DETACHED | NO_WINDOW
        subprocess.Popen(
            list(args),
            cwd=str(cwd) if cwd is not None else None,
            creationflags=flags,
            close_fds=True,
        )
