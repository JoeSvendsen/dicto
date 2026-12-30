"""Панель управления Dicto Dashboard (только TinyASR и Whisper large-v3-turbo)."""

from __future__ import annotations

import tkinter as tk
from typing import Callable, Optional

from dicto.constants import APP_NAME
from dicto.ui.tray import available_engine_items


class DashboardWindow:
    """Компактное окно настроек и состояния Dicto."""

    BG_DARK = "#0a0c16"
    BG_CARD = "#121526"
    TEXT_COLOR = "#f1f5f9"
    MUTED_TEXT = "#94a3b8"
    ACCENT = "#00d2ff"

    def __init__(
        self,
        master: tk.Tk,
        *,
        get_active_engine: Callable[[], Optional[str]],
        get_calm_mode: Callable[[], bool],
        on_select_engine: Callable[[str], None],
        on_toggle_calm: Callable[[], None],
        on_open_logs: Callable[[], None],
        on_quit: Callable[[], None],
    ):
        self.master = master
        self._get_active_engine = get_active_engine
        self._get_calm_mode = get_calm_mode
        self._on_select_engine = on_select_engine
        self._on_toggle_calm = on_toggle_calm
        self._on_open_logs = on_open_logs
        self._on_quit = on_quit
        self.window: Optional[tk.Toplevel] = None

    @property
    def is_visible(self) -> bool:
        return self.window is not None and bool(self.window.winfo_exists())

    def toggle(self) -> None:
        if self.is_visible:
            self.close()
        else:
            self.show()

    def close(self) -> None:
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                pass
            self.window = None

    def show(self) -> None:
        if self.is_visible:
            return
        win = tk.Toplevel(self.master)
        win.title(f"{APP_NAME} — Панель управления")
        win.configure(bg=self.BG_DARK)
        win.geometry("420x320")
        win.protocol("WM_DELETE_WINDOW", self.close)
        self.window = win

        title = tk.Label(win, text=APP_NAME, bg=self.BG_DARK, fg=self.ACCENT, font=("Segoe UI", 16, "bold"))
        title.pack(pady=(16, 4))

        active = self._get_active_engine() or "загрузка..."
        tk.Label(win, text=f"Активный движок: {active}", bg=self.BG_DARK, fg=self.MUTED_TEXT, font=("Segoe UI", 10)).pack(pady=(0, 12))

        eng_frame = tk.Frame(win, bg=self.BG_CARD, padx=12, pady=10)
        eng_frame.pack(fill=tk.X, padx=16, pady=6)
        tk.Label(eng_frame, text="Распознавание речи (ASR)", bg=self.BG_CARD, fg=self.TEXT_COLOR, font=("Segoe UI", 10, "bold")).pack(anchor="w")

        for eng_id, label in available_engine_items():
            prefix = "● " if active == eng_id else "○ "
            btn = tk.Button(
                eng_frame,
                text=prefix + label,
                anchor="w",
                bg=self.BG_CARD,
                fg=self.TEXT_COLOR,
                relief=tk.FLAT,
                command=lambda e=eng_id: (self._on_select_engine(e), self.close()),
            )
            btn.pack(fill=tk.X, pady=2)

        hk_frame = tk.Frame(win, bg=self.BG_CARD, padx=12, pady=8)
        hk_frame.pack(fill=tk.X, padx=16, pady=6)
        tk.Label(
            hk_frame,
            text="Ctrl+Alt+D — диктовка  |  Ctrl+Alt+F — правка  |  Ctrl+Alt+T — AI",
            bg=self.BG_CARD,
            fg=self.MUTED_TEXT,
            font=("Segoe UI", 8),
        ).pack()

        actions = tk.Frame(win, bg=self.BG_DARK)
        actions.pack(fill=tk.X, padx=16, pady=12)
        calm_lbl = "Calm Mode: ВКЛ" if self._get_calm_mode() else "Calm Mode: ВЫКЛ"
        tk.Button(actions, text=calm_lbl, command=lambda: (self._on_toggle_calm(), self.close())).pack(side=tk.LEFT, padx=4)
        tk.Button(actions, text="Журнал", command=self._on_open_logs).pack(side=tk.LEFT, padx=4)
        tk.Button(actions, text="Выход", command=self._on_quit).pack(side=tk.RIGHT, padx=4)
