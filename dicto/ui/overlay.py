"""Полупрозрачная капсула индикатора записи Dicto (чистый UTF-8, без Win32-импортов)."""

from __future__ import annotations

import math
import threading
import time
from typing import Callable, Optional

from dicto.platform import PlatformAdapter


class RecordingOverlay:
    """Минималистичный плавающий эквалайзер внизу активного монитора."""

    CAPSULE_WIDTH = 220
    CAPSULE_HEIGHT = 48
    TRANS_COLOR = (1, 1, 1)

    def __init__(
        self,
        *,
        is_recording: Callable[[], bool],
        get_audio_level: Callable[[], float],
        get_calm_mode: Callable[[], bool],
        platform: Optional[PlatformAdapter] = None,
        on_toggle_dashboard: Optional[Callable[[], None]] = None,
    ):
        self._is_recording = is_recording
        self._get_audio_level = get_audio_level
        self._get_calm_mode = get_calm_mode
        self._platform = platform
        self._on_toggle_dashboard = on_toggle_dashboard

        self.root = None
        self._orb_win = None
        self.canvas = None
        self.bars: list[tuple[int, int, float]] = []
        self._theme_color = "#00ff66"
        self._visible = False
        self._stop_event = threading.Event()
        self._dashboard_toggle = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True, name="dicto-ui-thread")
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self.root is not None:
            try:
                self.root.after(0, self.root.quit)
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout=2.0)

    def request_dashboard_toggle(self) -> None:
        self._dashboard_toggle.set()

    def set_theme_color(self, color_hex: str) -> None:
        self._theme_color = color_hex
        if self.root is not None and self.canvas is not None and self.bars:
            def _apply() -> None:
                for line_id, _, _ in self.bars:
                    try:
                        self.canvas.itemconfig(line_id, fill=color_hex)
                    except Exception:
                        pass

            try:
                self.root.after(0, _apply)
            except Exception:
                pass

    def _run(self) -> None:
        import tkinter as tk

        self.root = tk.Tk()
        self.root.withdraw()

        orb_win = tk.Toplevel(self.root)
        orb_win.title("DictoOverlay")
        orb_win.overrideredirect(True)
        orb_win.attributes("-topmost", True)

        trans = "#{:02x}{:02x}{:02x}".format(*self.TRANS_COLOR)
        orb_win.configure(bg=trans)
        try:
            orb_win.attributes("-transparentcolor", trans)
        except Exception:
            pass
        orb_win.attributes("-alpha", 0.85)

        if self._platform is not None:
            wa = self._platform.get_cursor_context().work_area
            x = wa.left + (wa.width - self.CAPSULE_WIDTH) // 2
            y = wa.top + wa.height - self.CAPSULE_HEIGHT - 80
        else:
            x, y = 850, 950

        orb_win.geometry(f"{self.CAPSULE_WIDTH}x{self.CAPSULE_HEIGHT}+{x}+{y}")

        self.canvas = tk.Canvas(
            orb_win,
            width=self.CAPSULE_WIDTH,
            height=self.CAPSULE_HEIGHT,
            bg=trans,
            highlightthickness=0,
        )
        self.canvas.pack()
        self.canvas.create_line(24, 24, self.CAPSULE_WIDTH - 24, 24, width=50, capstyle="round", fill="#202020")
        self.canvas.create_line(24, 24, self.CAPSULE_WIDTH - 24, 24, width=48, capstyle="round", fill="#0b0b0b")

        factors = [0.2, 0.4, 0.6, 0.8, 1.0, 1.1, 1.0, 0.8, 0.6, 0.4, 0.2]
        spacing = 10
        start_x = (self.CAPSULE_WIDTH // 2) - ((len(factors) - 1) * spacing) // 2
        self.bars = []
        for i, factor in enumerate(factors):
            bx = start_x + i * spacing
            line_id = self.canvas.create_line(bx, 21, bx, 27, width=4, capstyle="round", fill=self._theme_color)
            self.bars.append((line_id, bx, factor))

        orb_win.update_idletasks()
        if self._platform is not None:
            try:
                self._platform.apply_window_chrome(
                    orb_win.winfo_id(),
                    topmost=True,
                    no_activate=True,
                    click_through=True,
                )
            except Exception:
                pass

        orb_win.withdraw()
        self._orb_win = orb_win
        self._poll()
        self.root.mainloop()

    def _poll(self) -> None:
        if self._stop_event.is_set():
            return

        rec = bool(self._is_recording())
        if rec and not self._visible:
            if self._orb_win is not None:
                self._orb_win.deiconify()
            self._visible = True
            self._animate()
        elif not rec and self._visible:
            if self._orb_win is not None:
                self._orb_win.withdraw()
            self._visible = False

        if self._dashboard_toggle.is_set():
            self._dashboard_toggle.clear()
            if self._on_toggle_dashboard is not None:
                self._on_toggle_dashboard()

        if self.root is not None:
            self.root.after(100, self._poll)

    def _animate(self) -> None:
        if not self._visible or self._stop_event.is_set() or self.canvas is None:
            return
        t = time.time()
        calm = bool(self._get_calm_mode())
        lvl = float(self._get_audio_level())
        for line_id, x, factor in self.bars:
            if calm:
                variation = 0.1 * math.sin(t * 3.0 + x * 0.05)
                level = lvl * 0.5
            else:
                variation = 0.25 * math.sin(t * 8.0 + x * 0.1) + 0.08 * math.sin(t * 17.0 - x * 0.2)
                level = lvl
            val = level * factor * (0.8 + variation)
            if level < 0.02:
                val = 0.03 + 0.03 * math.sin(t * 4.0 + x * 0.2)
            val = max(0.0, min(1.0, val))
            h = 4 + val * 24
            self.canvas.coords(line_id, x, 24 - h / 2, x, 24 + h / 2)
        if self.root is not None:
            self.root.after(25, self._animate)
