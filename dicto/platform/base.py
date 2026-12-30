"""Абстрактный контракт платформенного слоя Dicto."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Optional, Protocol, Sequence


class SoundCue(str, Enum):
    """Унифицированные звуковые сигналы приложения."""

    RECORD_START = "record_start"
    RECORD_STOP = "record_stop"
    VOICE_EDIT_START = "voice_edit_start"
    AI_LOOKUP_START = "ai_lookup_start"
    READY = "ready"
    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True)
class Point:
    x: int
    y: int


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)


@dataclass(frozen=True)
class CursorContext:
    x: int
    y: int
    work_area: Rect


@dataclass(frozen=True)
class ClipboardSnapshot:
    """Снимок содержимого буфера обмена для безопасного восстановления."""

    text: Optional[str]
    is_non_text: bool = False


class CaptureStatus(str, Enum):
    """Исход захвата области экрана."""

    FRAME = "frame"
    UNCHANGED = "unchanged"
    ERROR = "error"


@dataclass(frozen=True)
class CaptureResult:
    """Результат одной попытки захвата экрана без подмены ошибок заглушкой."""

    status: CaptureStatus
    frame: Optional[Any] = None  # C-contiguous np.ndarray (H, W, 3) uint8 RGB при status == FRAME
    reason: Optional[str] = None
    fatal: bool = False


class ScreenCapturer(Protocol):
    """Платформенный захватчик области экрана с переиспользованием ресурсов."""

    @property
    def active_backend(self) -> str: ...

    def grab(
        self,
        x: int,
        y: int,
        width: int,
        height: int,
        *,
        force: bool = False,
    ) -> CaptureResult: ...

    def close(self) -> None: ...


class SingleInstanceGuard(Protocol):
    """Контекстный менеджер владения блокировкой единственного экземпляра."""

    def release(self) -> None: ...

    def __enter__(self) -> "SingleInstanceGuard": ...

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None: ...


class PlatformAdapter(ABC):
    """Единый интерфейс всех взаимодействий Dicto с операционной системой."""

    # 1. Глобальные горячие клавиши и ввод
    @abstractmethod
    def register_hotkey(self, hotkey: str, callback: Callable[[], None]) -> Any: ...

    @abstractmethod
    def unregister_all_hotkeys(self) -> None: ...

    @abstractmethod
    def send_hotkey(self, shortcut: str) -> None: ...

    @abstractmethod
    def release_modifiers(self, modifiers: Sequence[str] = ("alt", "ctrl")) -> None: ...

    # 2. Буфер обмена и вставка / захват выделения
    @abstractmethod
    def clipboard_copy(self, text: str, retries: int = 5, initial_delay: float = 0.02) -> bool: ...

    @abstractmethod
    def clipboard_paste(self, retries: int = 5, initial_delay: float = 0.02) -> Optional[str]: ...

    @abstractmethod
    def clipboard_has_text(self) -> bool: ...

    @abstractmethod
    def snapshot_clipboard(self) -> ClipboardSnapshot: ...

    @abstractmethod
    def restore_clipboard(self, snapshot: ClipboardSnapshot) -> bool: ...

    @abstractmethod
    def paste_into_window(self, hwnd: Optional[int] = None) -> bool: ...

    @abstractmethod
    def capture_selected_text(
        self,
        timeout_sec: float = 0.35,
        poll_interval_sec: float = 0.02,
    ) -> Optional[str]: ...

    # 3. Звуковые сигналы
    @abstractmethod
    def play_cue(self, cue: SoundCue) -> None: ...

    # 4. Защита от повторного запуска и уведомления
    @abstractmethod
    def acquire_single_instance(self, app_id: str) -> Optional[SingleInstanceGuard]: ...

    @abstractmethod
    def is_instance_running(self, app_id: str) -> bool: ...

    @abstractmethod
    def show_alert(self, title: str, message: str, level: str = "info") -> None: ...

    # 5. Автозапуск
    @abstractmethod
    def is_autostart_enabled(self, app_name: str) -> bool: ...

    @abstractmethod
    def set_autostart(self, app_name: str, command: str, enabled: bool) -> bool: ...

    # 6. Контекстное меню проводника
    @abstractmethod
    def is_context_menu_registered(self) -> bool: ...

    @abstractmethod
    def register_context_menu(self, python_exe: Path, script_path: Path) -> int: ...

    @abstractmethod
    def unregister_context_menu(self) -> int: ...

    # 7. Оформление и фокус окон
    @abstractmethod
    def get_foreground_window(self) -> int: ...

    def get_window_title(self, hwnd: int) -> str:
        """Возвращает заголовок окна по идентификатору (по умолчанию пустая строка)."""
        return ""

    @abstractmethod
    def set_foreground_window(self, hwnd: int) -> bool: ...

    @abstractmethod
    def attach_thread_input_and_focus(self, hwnd: int) -> bool: ...

    @abstractmethod
    def is_window_valid(self, hwnd: int) -> bool: ...

    @abstractmethod
    def get_cursor_context(self) -> CursorContext: ...

    @abstractmethod
    def set_process_dpi_aware(self) -> None: ...

    def create_screen_capturer(self) -> Optional[ScreenCapturer]:
        """Создаёт платформенный захватчик экрана для живого стекла (по умолчанию None)."""
        return None

    @abstractmethod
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
    ) -> Optional[bool]: ...

    # 8. Среда выполнения и нативные библиотеки
    @abstractmethod
    def shared_lib_filename(self, stem: str) -> str: ...

    @abstractmethod
    def register_runtime_library_dirs(self, dirs: Sequence[Path]) -> None: ...

    @abstractmethod
    def get_app_data_dir(self, app_dir: Path) -> Path: ...

    @abstractmethod
    def open_path(self, path: Path) -> None: ...

    @abstractmethod
    def spawn_detached(self, args: Sequence[str], cwd: Optional[Path] = None) -> None: ...
