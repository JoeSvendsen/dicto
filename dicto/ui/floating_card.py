"""Плавающая немодальная карточка быстрого просмотра (AI Lookup) — все вызовы ОС через PlatformAdapter."""

from __future__ import annotations

import tkinter as tk
from typing import Optional, Tuple

from dicto.platform import PlatformAdapter, get_platform


def calculate_card_coordinates(
    cursor_x: int,
    cursor_y: int,
    card_w: int,
    card_h: int,
    work_area: Tuple[int, int, int, int],
    margin: int = 16,
) -> Tuple[int, int]:
    """Расчёт экранных координат карточки с учётом виртуального экрана."""
    w_left, w_top, w_right, w_bottom = work_area
    x = cursor_x + margin
    y = cursor_y + margin

    if x + card_w > w_right - margin:
        x = cursor_x - card_w - margin
    if y + card_h > w_bottom - margin:
        y = cursor_y - card_h - margin

    x = max(w_left + margin, min(x, w_right - card_w - margin))
    y = max(w_top + margin, min(y, w_bottom - card_h - margin))
    return x, y


def apply_liquid_glass_style(window: tk.Toplevel, platform: Optional[PlatformAdapter] = None) -> None:
    """Применяет нативный стиль окна (скругления, Acrylic, topmost) через PlatformAdapter."""
    try:
        if not hasattr(window, "winfo_id"):
            return
        window.update_idletasks()
        hwnd = window.winfo_id()
        if not isinstance(hwnd, int) or hwnd <= 0:
            return
        plat = platform if platform is not None else get_platform()
        plat.apply_window_chrome(
            hwnd,
            topmost=True,
            no_activate=False,
            dark_titlebar=True,
            liquid_glass=True,
            border_color=0x48321A,
        )
    except Exception:
        pass


class FloatingCardWindow:
    """Плавающая карточка Dicto AI Lookup."""

    BG_MAIN = "#0a0c16"
    BG_CARD = "#121526"
    BORDER_COLOR = "#232846"
    TEXT_COLOR = "#f1f5f9"
    MUTED_TEXT = "#94a3b8"
    ACCENT_CYAN = "#00d2ff"
    ACCENT_GLOW = "#0a273b"
    BTN_BG = "#191d34"
    BTN_HOVER = "#242a4a"
    GREEN_SUCCESS = "#10b981"

    FONT_FAMILY = "Segoe UI Variable Text"
    FONT_FAMILY_TITLE = "Segoe UI Variable Display"

    def __init__(
        self,
        master: tk.Tk,
        config: Optional[dict] = None,
        platform: Optional[PlatformAdapter] = None,
    ):
        self.master = master
        self.config = config or {}
        self._platform = platform
        self.window: Optional[tk.Toplevel] = None
        self.current_session_id: int = -1
        self.cursor_pos: Tuple[int, int] = (0, 0)
        self.work_area: Tuple[int, int, int, int] = (0, 0, 1920, 1080)
        self.context = None
        self.current_content: str = ""
        self.result_copied: bool = False
        self.is_destroyed: bool = False

        self._copy_timer_id: Optional[str] = None
        self._dismiss_timer_id: Optional[str] = None

        self.card_w = self.config.get("card_width", 500)
        self.loader_h = self.config.get("loader_height", 96)
        self.max_h = self.config.get("card_max_height", 480)
        self.auto_dismiss_sec = self.config.get("auto_dismiss_sec", 0)

        self._btn_copy = None
        self._drag_offset_x: int = 0
        self._drag_offset_y: int = 0

    def _get_platform(self) -> Optional[PlatformAdapter]:
        if self._platform is not None:
            return self._platform
        try:
            return get_platform()
        except NotImplementedError:
            return None

    def _enable_drag(self, *widgets) -> None:
        for w in widgets:
            if not w:
                continue
            try:
                w.bind("<Button-1>", self._on_drag_start, add="+")
                w.bind("<B1-Motion>", self._on_drag_motion, add="+")
            except Exception:
                pass

    def _on_drag_start(self, event) -> None:
        if not self.window:
            return
        try:
            self._drag_offset_x = event.x_root - self.window.winfo_x()
            self._drag_offset_y = event.y_root - self.window.winfo_y()
        except Exception:
            pass

    def _on_drag_motion(self, event) -> None:
        if not self.window or not self.is_alive():
            return
        try:
            new_x = event.x_root - self._drag_offset_x
            new_y = event.y_root - self._drag_offset_y
            self.window.geometry(f"+{new_x}+{new_y}")
        except Exception:
            pass

    def is_alive(self) -> bool:
        return not self.is_destroyed and self.window is not None and bool(self.window.winfo_exists())

    def show_loading(
        self,
        session_id: int,
        cursor_x: int,
        cursor_y: int,
        work_area: Tuple[int, int, int, int],
        context=None,
    ) -> None:
        self.dismiss(restore_clipboard=False)
        self.is_destroyed = False
        self.current_session_id = session_id
        self.cursor_pos = (cursor_x, cursor_y)
        self.work_area = work_area
        self.context = context
        self.result_copied = False
        self.current_content = ""

        self.window = tk.Toplevel(self.master)
        self.window.title("Dicto AI Card")
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.attributes("-alpha", 0.95)
        self.window.configure(bg=self.BORDER_COLOR)

        x, y = calculate_card_coordinates(cursor_x, cursor_y, self.card_w, self.loader_h, work_area)
        self.window.geometry(f"{self.card_w}x{self.loader_h}+{x}+{y}")
        apply_liquid_glass_style(self.window, platform=self._get_platform())

        main_frame = tk.Frame(self.window, bg=self.BG_MAIN, padx=16, pady=12)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)

        header = tk.Frame(main_frame, bg=self.BG_MAIN, cursor="fleur")
        header.pack(fill=tk.X)

        badge = tk.Label(
            header,
            text="✦ AI АНАЛИЗ",
            bg=self.ACCENT_GLOW,
            fg=self.ACCENT_CYAN,
            font=(self.FONT_FAMILY_TITLE, 8, "bold"),
            padx=8,
            pady=3,
            cursor="fleur",
        )
        badge.pack(side=tk.LEFT)
        self._enable_drag(header, badge, main_frame)

        btn_close = tk.Label(
            header,
            text="✕",
            bg=self.BG_MAIN,
            fg=self.MUTED_TEXT,
            font=(self.FONT_FAMILY, 10),
            cursor="hand2",
        )
        btn_close.pack(side=tk.RIGHT)
        btn_close.bind("<Button-1>", lambda _e: self.dismiss(restore_clipboard=True))

        lbl_loading = tk.Label(
            main_frame,
            text="⚡ Осмысливаю и формирую ответ...",
            bg=self.BG_MAIN,
            fg=self.TEXT_COLOR,
            font=(self.FONT_FAMILY, 10),
            anchor="w",
        )
        lbl_loading.pack(fill=tk.X, pady=(12, 0))

        self.window.bind("<Escape>", lambda _e: self.dismiss(restore_clipboard=True))
        if self.auto_dismiss_sec > 0:
            self._dismiss_timer_id = self.master.after(
                int(self.auto_dismiss_sec * 1000),
                lambda: self.dismiss(restore_clipboard=True),
            )

    def re_anchor(self, new_w: int, new_h: int) -> None:
        if not self.is_alive():
            return
        x, y = calculate_card_coordinates(self.cursor_pos[0], self.cursor_pos[1], new_w, new_h, self.work_area)
        self.window.geometry(f"{new_w}x{new_h}+{x}+{y}")
        apply_liquid_glass_style(self.window, platform=self._get_platform())

    def show_content(self, session_id: int, badge_text: str, content: str) -> None:
        if session_id != self.current_session_id or not self.is_alive():
            return

        self.current_content = content
        for widget in self.window.winfo_children():
            widget.destroy()

        main_frame = tk.Frame(self.window, bg=self.BG_MAIN, padx=12, pady=10)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)

        header = tk.Frame(main_frame, bg=self.BG_MAIN, cursor="fleur")
        header.pack(side=tk.TOP, fill=tk.X, pady=(0, 6))

        badge = tk.Label(
            header,
            text=badge_text if badge_text.startswith("✦") else f"✦ {badge_text}",
            bg=self.ACCENT_GLOW,
            fg=self.ACCENT_CYAN,
            font=(self.FONT_FAMILY_TITLE, 8, "bold"),
            padx=8,
            pady=3,
            cursor="fleur",
        )
        badge.pack(side=tk.LEFT)
        self._enable_drag(header, badge, main_frame)
        self.window.attributes("-topmost", True)

        controls = tk.Frame(header, bg=self.BG_MAIN)
        controls.pack(side=tk.RIGHT)

        self._btn_copy = tk.Label(
            controls,
            text="📋",
            bg=self.BTN_BG,
            fg=self.ACCENT_CYAN,
            font=(self.FONT_FAMILY_TITLE, 9),
            padx=7,
            pady=2,
            cursor="hand2",
        )
        self._btn_copy.pack(side=tk.LEFT, padx=(0, 6))
        self._btn_copy.bind("<Button-1>", lambda _e: self.copy_to_clipboard())
        self._btn_copy.bind("<Enter>", lambda _e: self._btn_copy.config(bg=self.BTN_HOVER))
        self._btn_copy.bind("<Leave>", lambda _e: self._btn_copy.config(bg=self.BTN_BG))

        btn_close = tk.Label(
            controls,
            text="✕",
            bg=self.BG_MAIN,
            fg=self.MUTED_TEXT,
            font=(self.FONT_FAMILY, 9),
            padx=4,
            pady=2,
            cursor="hand2",
        )
        btn_close.pack(side=tk.LEFT)
        btn_close.bind("<Button-1>", lambda _e: self.dismiss(restore_clipboard=True))
        btn_close.bind("<Enter>", lambda _e: btn_close.config(fg=self.TEXT_COLOR))
        btn_close.bind("<Leave>", lambda _e: btn_close.config(fg=self.MUTED_TEXT))

        txt_frame = tk.Frame(main_frame, bg=self.BG_CARD)
        txt_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        scroll_canvas = tk.Canvas(txt_frame, width=6, bg=self.BG_CARD, highlightthickness=0, bd=0)
        scroll_canvas.pack(side=tk.RIGHT, fill=tk.Y, padx=(1, 3), pady=4)

        txt = tk.Text(
            txt_frame,
            bg=self.BG_CARD,
            fg=self.TEXT_COLOR,
            font=(self.FONT_FAMILY, 10),
            wrap=tk.WORD,
            relief=tk.FLAT,
            padx=10,
            pady=8,
            highlightthickness=0,
            selectbackground=self.ACCENT_GLOW,
            selectforeground=self.ACCENT_CYAN,
        )
        txt.insert(tk.END, content)
        txt.config(state=tk.DISABLED)
        txt.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        def _update_scrollbar(first_str: str, last_str: str) -> None:
            try:
                first = float(first_str)
                last = float(last_str)
            except (ValueError, TypeError):
                return
            scroll_canvas.delete("all")
            if first <= 0.0 and last >= 1.0:
                return
            c_h = scroll_canvas.winfo_height()
            if c_h <= 12:
                return
            thumb_top = int(first * c_h)
            thumb_bottom = int(last * c_h)
            min_pill = 24
            if thumb_bottom - thumb_top < min_pill:
                diff = min_pill - (thumb_bottom - thumb_top)
                thumb_top = max(0, thumb_top - diff // 2)
                thumb_bottom = min(c_h, thumb_top + min_pill)
                if thumb_bottom == c_h:
                    thumb_top = max(0, c_h - min_pill)
            if thumb_bottom - 2 > thumb_top + 2:
                scroll_canvas.create_line(3, thumb_top + 2, 3, thumb_bottom - 2, width=4, fill="#3b4261", capstyle=tk.ROUND, tags="thumb")

        txt.config(yscrollcommand=_update_scrollbar)
        txt.bind("<MouseWheel>", lambda e: txt.yview_scroll(int(-1 * (e.delta / 120)), "units"))
        scroll_canvas.bind("<MouseWheel>", lambda e: txt.yview_scroll(int(-1 * (e.delta / 120)), "units"))

        def _on_canvas_drag(event) -> None:
            c_h = scroll_canvas.winfo_height()
            if c_h > 0:
                txt.yview_moveto(max(0.0, min(1.0, event.y / c_h)))

        scroll_canvas.bind("<B1-Motion>", _on_canvas_drag)
        scroll_canvas.bind("<Button-1>", _on_canvas_drag)
        scroll_canvas.bind("<Enter>", lambda _e: scroll_canvas.itemconfig("thumb", fill="#60a5fa"))
        scroll_canvas.bind("<Leave>", lambda _e: scroll_canvas.itemconfig("thumb", fill="#3b4261"))

        self.window.update_idletasks()
        lines = content.count("\n") + len(content) // 48 + 1
        target_h = min(self.max_h, max(140, 80 + lines * 22))
        self.re_anchor(self.card_w, target_h)

        try:
            self.window.focus_force()
        except Exception:
            pass
        self.window.bind("<Escape>", lambda _e: self.dismiss(restore_clipboard=True))

    def show_error(self, session_id: int, error_message: str) -> None:
        self.show_content(session_id, "✦ ОШИБКА", error_message)

    def copy_to_clipboard(self) -> None:
        if not self.current_content:
            return
        plat = self._get_platform()
        if plat is not None:
            plat.clipboard_copy(self.current_content)
        self.result_copied = True
        if self._btn_copy and self.is_alive():
            try:
                self._btn_copy.config(text="✓", fg=self.GREEN_SUCCESS)
            except Exception:
                pass
        self.cancel_copy_timer()
        self._copy_timer_id = self.master.after(2000, self._reset_copy_button)

    def _reset_copy_button(self) -> None:
        self._copy_timer_id = None
        if self._btn_copy and self.is_alive():
            try:
                self._btn_copy.config(text="📋", fg=self.ACCENT_CYAN)
            except Exception:
                pass

    def cancel_copy_timer(self) -> None:
        if self._copy_timer_id:
            try:
                self.master.after_cancel(self._copy_timer_id)
            except Exception:
                pass
            self._copy_timer_id = None

    def cancel_active_timers(self) -> None:
        self.cancel_copy_timer()
        if self._dismiss_timer_id:
            try:
                self.master.after_cancel(self._dismiss_timer_id)
            except Exception:
                pass
            self._dismiss_timer_id = None

    def dismiss(self, restore_clipboard: bool = True) -> None:
        self.cancel_active_timers()
        if restore_clipboard and not self.result_copied and self.context:
            is_non_text = getattr(self.context, "original_is_non_text", False) or getattr(
                self.context, "is_non_text_clipboard", False
            )
            if not is_non_text:
                orig_clip = getattr(self.context, "original_clipboard", None)
                if orig_clip is not None:
                    plat = self._get_platform()
                    if plat is not None:
                        plat.clipboard_copy(orig_clip)

        self.is_destroyed = True
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                pass
            self.window = None
