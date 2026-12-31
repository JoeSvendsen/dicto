"""Тестовые двойники для Dicto (FakePlatform, DummyPostProcessorBackend)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from dicto.platform.base import (
    ClipboardSnapshot,
    CursorContext,
    PlatformAdapter,
    Rect,
    SoundCue,
)


class _FakeSingleInstanceGuard:
    def __init__(self, platform: "FakePlatform", app_id: str):
        self._platform = platform
        self._app_id = app_id
        self.released = False

    def release(self) -> None:
        if not self.released:
            self.released = True
            self._platform.active_mutexes.discard(self._app_id)

    def __enter__(self) -> "_FakeSingleInstanceGuard":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.release()


class FakePlatform(PlatformAdapter):
    """Кроссплатформенный двойник PlatformAdapter для unit-тестов."""

    def __init__(self) -> None:
        self.hotkeys: Dict[str, Callable[[], None]] = {}
        self.sent_hotkeys: List[str] = []
        self.released_modifiers: List[tuple[str, ...]] = []
        self.clipboard_text: Optional[str] = ""
        self.clipboard_is_non_text: bool = False
        self.cues: List[SoundCue] = []
        self.alerts: List[tuple[str, str, str]] = []
        self.active_mutexes: set[str] = set()
        self.autostart: Dict[str, str] = {}
        self.context_menu_registered = False
        self.foreground_hwnd = 100
        self.valid_hwnds: set[int] = {100}
        self.focus_calls: List[int] = []
        self.paste_calls: List[Optional[int]] = []
        self.selected_text_to_return: Optional[str] = None
        self.cursor_context = CursorContext(x=100, y=100, work_area=Rect(0, 0, 1920, 1080))
        self.opened_paths: List[Path] = []
        self.spawned: List[tuple[List[str], Optional[Path]]] = []
        self.runtime_lib_dirs: List[Path] = []
        self.dpi_aware_called = False
        self.chrome_calls: List[dict[str, Any]] = []
        self.unregistered_all = False

    def register_hotkey(self, hotkey: str, callback: Callable[[], None]) -> Any:
        self.hotkeys[hotkey] = callback
        return hotkey

    def unregister_all_hotkeys(self) -> None:
        self.hotkeys.clear()
        self.unregistered_all = True

    def send_hotkey(self, shortcut: str) -> None:
        self.sent_hotkeys.append(shortcut)

    def release_modifiers(self, modifiers: Sequence[str] = ("alt", "ctrl")) -> None:
        self.released_modifiers.append(tuple(modifiers))

    def clipboard_copy(self, text: str, retries: int = 5, initial_delay: float = 0.02) -> bool:
        self.clipboard_text = text
        self.clipboard_is_non_text = False
        return True

    def clipboard_paste(self, retries: int = 5, initial_delay: float = 0.02) -> Optional[str]:
        if self.clipboard_is_non_text:
            return None
        return self.clipboard_text

    def clipboard_has_text(self) -> bool:
        return not self.clipboard_is_non_text and self.clipboard_text is not None

    def snapshot_clipboard(self) -> ClipboardSnapshot:
        if self.clipboard_is_non_text:
            return ClipboardSnapshot(text=None, is_non_text=True)
        return ClipboardSnapshot(text=self.clipboard_text, is_non_text=False)

    def restore_clipboard(self, snapshot: ClipboardSnapshot) -> bool:
        if snapshot.is_non_text:
            return True
        self.clipboard_text = snapshot.text
        self.clipboard_is_non_text = False
        return True

    def paste_into_window(self, hwnd: Optional[int] = None) -> bool:
        self.paste_calls.append(hwnd)
        if hwnd is not None and not self.is_window_valid(hwnd):
            return False
        self.send_hotkey("ctrl+v")
        return True

    def capture_selected_text(
        self,
        timeout_sec: float = 0.35,
        poll_interval_sec: float = 0.02,
    ) -> Optional[str]:
        self.release_modifiers(("alt",))
        self.send_hotkey("ctrl+c")
        if self.selected_text_to_return is not None:
            self.clipboard_text = self.selected_text_to_return
            self.clipboard_is_non_text = False
        return self.selected_text_to_return

    def play_cue(self, cue: SoundCue) -> None:
        self.cues.append(cue)

    def acquire_single_instance(self, app_id: str) -> Optional[_FakeSingleInstanceGuard]:
        if app_id in self.active_mutexes:
            return None
        self.active_mutexes.add(app_id)
        return _FakeSingleInstanceGuard(self, app_id)

    def is_instance_running(self, app_id: str) -> bool:
        return app_id in self.active_mutexes

    def show_alert(self, title: str, message: str, level: str = "info") -> None:
        self.alerts.append((title, message, level))

    def is_autostart_enabled(self, app_name: str) -> bool:
        return app_name in self.autostart

    def set_autostart(self, app_name: str, command: str, enabled: bool) -> bool:
        if enabled:
            self.autostart[app_name] = command
        else:
            self.autostart.pop(app_name, None)
        return True

    def is_context_menu_registered(self) -> bool:
        return self.context_menu_registered

    def register_context_menu(self, python_exe: Path, script_path: Path) -> int:
        self.context_menu_registered = True
        return 12

    def unregister_context_menu(self) -> int:
        self.context_menu_registered = False
        return 12

    def get_foreground_window(self) -> int:
        return self.foreground_hwnd

    def set_foreground_window(self, hwnd: int) -> bool:
        if not self.is_window_valid(hwnd):
            return False
        self.foreground_hwnd = hwnd
        self.focus_calls.append(hwnd)
        return True

    def attach_thread_input_and_focus(self, hwnd: int) -> bool:
        return self.set_foreground_window(hwnd)

    def is_window_valid(self, hwnd: int) -> bool:
        return hwnd in self.valid_hwnds

    def get_cursor_context(self) -> CursorContext:
        return self.cursor_context

    def set_process_dpi_aware(self) -> None:
        self.dpi_aware_called = True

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
    ) -> None:
        self.chrome_calls.append(
            {
                "hwnd": hwnd,
                "topmost": topmost,
                "no_activate": no_activate,
                "click_through": click_through,
                "dark_titlebar": dark_titlebar,
                "liquid_glass": liquid_glass,
                "border_color": border_color,
            }
        )

    def shared_lib_filename(self, stem: str) -> str:
        clean = stem[:-4] if stem.lower().endswith(".dll") else stem
        return f"{clean}.dll"

    def register_runtime_library_dirs(self, dirs: Sequence[Path]) -> None:
        self.runtime_lib_dirs.extend(dirs)

    def get_app_data_dir(self, app_dir: Path) -> Path:
        return Path(app_dir)

    def open_path(self, path: Path) -> None:
        self.opened_paths.append(Path(path))

    def spawn_detached(self, args: Sequence[str], cwd: Optional[Path] = None) -> None:
        self.spawned.append((list(args), cwd))


class DummyPostProcessorBackend:
    """Тестовый мок-бэкенд LLM для TDD-проверок постобработчика."""

    def __init__(self, responses: Optional[Dict[str, str]] = None, finish_reason: str = "stop"):
        self.responses = responses or {}
        self._loaded = False
        self.generate_calls = 0
        self.last_finish_reason: Optional[str] = finish_reason
        self.last_max_tokens: Optional[int] = None
        self.last_load_kwargs: Dict[str, Any] = {}

    def load(
        self,
        model_path: Optional[str] = None,
        n_ctx: int = 4096,
        n_gpu_layers: int = -1,
        **kwargs: Any,
    ) -> bool:
        self.last_load_kwargs = {
            "model_path": model_path,
            "n_ctx": n_ctx,
            "n_gpu_layers": n_gpu_layers,
            **kwargs,
        }
        self._loaded = True
        return True

    def generate(self, prompt: str, max_tokens: int = 2048, temperature: float = 0.1) -> str:
        self.generate_calls += 1
        self.last_max_tokens = max_tokens
        match_ve = re.search(r"<instruction>\s*(.*?)\s*</instruction>", prompt, re.DOTALL)
        if match_ve:
            inst = match_ve.group(1).strip()
            if inst in self.responses:
                return self.responses[inst]
        match = re.search(r'(?:Input|Исходная речь):\s*"(.*?)"', prompt, re.DOTALL)
        if match:
            user_text = match.group(1).strip()
            if user_text in self.responses:
                return self.responses[user_text]
        for k, v in self.responses.items():
            if f'Input: "{k}"' in prompt or f'Исходная речь: "{k}"' in prompt:
                return v
        return "Тестовый очищенный текст"

    def unload(self) -> None:
        self._loaded = False

    @property
    def is_loaded(self) -> bool:
        return self._loaded
