"""
floating_card.py
Плавающая немодальная карточка быстрого просмотра (AI Lookup & Floating Popup).
Стиль 2026: Liquid Frosted Glass (Жидкое матовое стекло) и нативные скругленные углы Windows 11.
Архитектурные гарантии:
- D-01: Discard Guard по токену session_id и проверка is_alive();
- D-02: Поддержка виртуального экрана Win32 rcWork и отрицательных координат;
- D-03: Двухфазное позиционирование re_anchor при расширении лоадера в контент;
- D-04: Гарантированное восстановление original_clipboard при dismiss без копирования;
- D-07: Неблокирующее управление таймерами через master.after_cancel.
"""

import tkinter as tk
from tkinter import ttk
import pyperclip
from typing import Optional, Tuple
import ctypes
import os


def calculate_card_coordinates(
    cursor_x: int,
    cursor_y: int,
    card_w: int,
    card_h: int,
    work_area: Tuple[int, int, int, int],  # (left, top, right, bottom)
    margin: int = 16
) -> Tuple[int, int]:
    """
    Математический расчет экранных координат карточки с учетом виртуального экрана
    Windows (поддержка отрицательных координат и вычета панели задач rcWork).
    """
    w_left, w_top, w_right, w_bottom = work_area

    # Начальная попытка: справа снизу от курсора
    x = cursor_x + margin
    y = cursor_y + margin

    # Зеркалирование влево при вылете за правый край рабочей области
    if x + card_w > w_right - margin:
        x = cursor_x - card_w - margin

    # Зеркалирование вверх при вылете за нижний край рабочей области
    if y + card_h > w_bottom - margin:
        y = cursor_y - card_h - margin

    # Жесткий clamp в границах видимой рабочей области монитора
    x = max(w_left + margin, min(x, w_right - card_w - margin))
    y = max(w_top + margin, min(y, w_bottom - card_h - margin))

    return x, y


def apply_liquid_glass_style(window: tk.Toplevel):
    """
    Применяет нативный Windows 11 Liquid Acrylic Backdrop и скругленные углы DWM (2026 UI).
    """
    try:
        if not hasattr(ctypes, "windll") or not hasattr(ctypes.windll, "dwmapi"):
            return
        if not hasattr(window, "winfo_id"):
            return

        try:
            window.update_idletasks()
            hwnd = window.winfo_id()
        except Exception:
            return

        if not isinstance(hwnd, int) or hwnd <= 0:
            return

        root_hwnd = ctypes.windll.user32.GetAncestor(hwnd, 2)  # GA_ROOT
        if not root_hwnd:
            root_hwnd = hwnd

        # 1. Windows 11 DWM скругление углов (DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2)
        DWMWA_WINDOW_CORNER_PREFERENCE = 33
        DWMWCP_ROUND = ctypes.c_int(2)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            root_hwnd, DWMWA_WINDOW_CORNER_PREFERENCE,
            ctypes.byref(DWMWCP_ROUND), ctypes.sizeof(DWMWCP_ROUND)
        )

        # 2. Настоящее жидкое матовое стекло / Acrylic Blur (DWMWA_SYSTEMBACKDROP_TYPE = 38, DWMSBT_TRANSIENTWINDOW = 3)
        DWMWA_SYSTEMBACKDROP_TYPE = 38
        DWMSBT_TRANSIENTWINDOW = ctypes.c_int(3)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            root_hwnd, DWMWA_SYSTEMBACKDROP_TYPE,
            ctypes.byref(DWMSBT_TRANSIENTWINDOW), ctypes.sizeof(DWMSBT_TRANSIENTWINDOW)
        )

        # 3. Темный режим DWM (DWMWA_USE_IMMERSIVE_DARK_MODE = 20)
        DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        dark_val = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            root_hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE,
            ctypes.byref(dark_val), ctypes.sizeof(dark_val)
        )

        # 4. Тонкая акцентная граница DWM (DWMWA_BORDER_COLOR = 34, BGR 0x48321a)
        DWMWA_BORDER_COLOR = 34
        border_col = ctypes.c_int(0x48321a)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            root_hwnd, DWMWA_BORDER_COLOR,
            ctypes.byref(border_col), ctypes.sizeof(border_col)
        )

        # 5. Принудительное закрепление поверх всех окон (HWND_TOPMOST)
        HWND_TOPMOST = -1
        SWP_NOSIZE = 0x0001
        SWP_NOMOVE = 0x0002
        SWP_NOACTIVATE = 0x0010
        ctypes.windll.user32.SetWindowPos(
            root_hwnd, HWND_TOPMOST, 0, 0, 0, 0,
            SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
        )
    except Exception:
        pass


class FloatingCardWindow:
    """Плавающая карточка в стиле Liquid Frosted Glass (матовое стекло со скруглением)."""

    # Палитра Liquid Frosted Glass 2026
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

    def __init__(self, master: tk.Tk, config: Optional[dict] = None):
        self.master = master
        self.config = config or {}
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
        # По умолчанию 0 = НЕ закрывать автоматически, пользователь закрывает по Esc или кнопке
        self.auto_dismiss_sec = self.config.get("auto_dismiss_sec", 0)

        self._btn_copy = None
        self._drag_offset_x: int = 0
        self._drag_offset_y: int = 0

    def _enable_drag(self, *widgets):
        """Включение перетаскивания окна (Drag & Drop) за указанные виджеты."""
        for w in widgets:
            if not w:
                continue
            try:
                w.bind("<Button-1>", self._on_drag_start, add="+")
                w.bind("<B1-Motion>", self._on_drag_motion, add="+")
            except Exception:
                pass

    def _on_drag_start(self, event):
        if not self.window:
            return
        try:
            self._drag_offset_x = event.x_root - self.window.winfo_x()
            self._drag_offset_y = event.y_root - self.window.winfo_y()
        except Exception:
            pass

    def _on_drag_motion(self, event):
        if not self.window or not self.is_alive():
            return
        try:
            new_x = event.x_root - getattr(self, "_drag_offset_x", 0)
            new_y = event.y_root - getattr(self, "_drag_offset_y", 0)
            self.window.geometry(f"+{new_x}+{new_y}")
        except Exception:
            pass

    def is_alive(self) -> bool:
        """Возвращает True только если окно физически существует в Tk и не уничтожено (D-01)."""
        return not self.is_destroyed and self.window is not None and bool(self.window.winfo_exists())

    def show_loading(
        self,
        session_id: int,
        cursor_x: int,
        cursor_y: int,
        work_area: Tuple[int, int, int, int],
        context=None
    ):
        """Мгновенное отображение лоадера карточки (< 100 мс) с DWM скруглением."""
        self.dismiss(restore_clipboard=False)
        self.is_destroyed = False
        self.current_session_id = session_id
        self.cursor_pos = (cursor_x, cursor_y)
        self.work_area = work_area
        self.context = context
        self.result_copied = False
        self.current_content = ""

        self.window = tk.Toplevel(self.master)
        self.window.title("WhisperAI Liquid Card")
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.attributes("-alpha", 0.95)  # Полупрозрачность матового стекла
        self.window.configure(bg=self.BORDER_COLOR)

        x, y = calculate_card_coordinates(cursor_x, cursor_y, self.card_w, self.loader_h, work_area)
        self.window.geometry(f"{self.card_w}x{self.loader_h}+{x}+{y}")

        apply_liquid_glass_style(self.window)

        main_frame = tk.Frame(self.window, bg=self.BG_MAIN, padx=16, pady=12)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)

        # Header
        header = tk.Frame(main_frame, bg=self.BG_MAIN)
        header.pack(fill=tk.X)

        badge = tk.Label(
            header,
            text="✦ AI АНАЛИЗ",
            bg=self.ACCENT_GLOW,
            fg=self.ACCENT_CYAN,
            font=(self.FONT_FAMILY_TITLE, 8, "bold"),
            padx=8,
            pady=3,
            cursor="size_all"
        )
        badge.pack(side=tk.LEFT)
        header.config(cursor="size_all")
        self._enable_drag(header, badge, main_frame)

        btn_close = tk.Label(
            header,
            text="✕",
            bg=self.BG_MAIN,
            fg=self.MUTED_TEXT,
            font=(self.FONT_FAMILY, 10),
            cursor="hand2"
        )
        btn_close.pack(side=tk.RIGHT)
        btn_close.bind("<Button-1>", lambda e: self.dismiss(restore_clipboard=True))

        lbl_loading = tk.Label(
            main_frame,
            text="⚡ Осмысливаю и формирую ответ...",
            bg=self.BG_MAIN,
            fg=self.TEXT_COLOR,
            font=(self.FONT_FAMILY, 10),
            anchor="w"
        )
        lbl_loading.pack(fill=tk.X, pady=(12, 0))

        self.window.bind("<Escape>", lambda e: self.dismiss(restore_clipboard=True))

        if self.auto_dismiss_sec > 0:
            self._dismiss_timer_id = self.master.after(
                int(self.auto_dismiss_sec * 1000),
                lambda: self.dismiss(restore_clipboard=True)
            )

    def re_anchor(self, new_w: int, new_h: int):
        """Двухфазный пересчет экранных координат окна при динамическом росте высоты (D-03)."""
        if not self.is_alive():
            return
        x, y = calculate_card_coordinates(self.cursor_pos[0], self.cursor_pos[1], new_w, new_h, self.work_area)
        self.window.geometry(f"{new_w}x{new_h}+{x}+{y}")
        apply_liquid_glass_style(self.window)

    def show_content(self, session_id: int, badge_text: str, content: str):
        """Отображение готового ответа с гарантированно видимым футером и кнопкой копирования."""
        if session_id != self.current_session_id or not self.is_alive():
            return

        self.current_content = content

        for widget in self.window.winfo_children():
            widget.destroy()

        main_frame = tk.Frame(self.window, bg=self.BG_MAIN, padx=12, pady=10)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)

        # 1. Header: шильдик слева, кнопки "Копировать" и "Закрыть" справа
        header = tk.Frame(main_frame, bg=self.BG_MAIN)
        header.pack(side=tk.TOP, fill=tk.X, pady=(0, 6))

        badge = tk.Label(
            header,
            text=badge_text if badge_text.startswith("✦") else f"✦ {badge_text}",
            bg=self.ACCENT_GLOW,
            fg=self.ACCENT_CYAN,
            font=(self.FONT_FAMILY_TITLE, 8, "bold"),
            padx=8,
            pady=3,
            cursor="size_all"
        )
        badge.pack(side=tk.LEFT)
        header.config(cursor="size_all")
        self._enable_drag(header, badge, main_frame)
        self.window.attributes("-topmost", True)

        controls = tk.Frame(header, bg=self.BG_MAIN)
        controls.pack(side=tk.RIGHT)

        # Кнопка копирования без текста: компактная иконка в шапке
        self._btn_copy = tk.Label(
            controls,
            text="📋",
            bg=self.BTN_BG,
            fg=self.ACCENT_CYAN,
            font=(self.FONT_FAMILY_TITLE, 9),
            padx=7,
            pady=2,
            cursor="hand2"
        )
        self._btn_copy.pack(side=tk.LEFT, padx=(0, 6))
        self._btn_copy.bind("<Button-1>", lambda e: self.copy_to_clipboard())
        self._btn_copy.bind("<Enter>", lambda e: self._btn_copy.config(bg=self.BTN_HOVER))
        self._btn_copy.bind("<Leave>", lambda e: self._btn_copy.config(bg=self.BTN_BG))

        btn_close = tk.Label(
            controls,
            text="✕",
            bg=self.BG_MAIN,
            fg=self.MUTED_TEXT,
            font=(self.FONT_FAMILY, 9),
            padx=4,
            pady=2,
            cursor="hand2"
        )
        btn_close.pack(side=tk.LEFT)
        btn_close.bind("<Button-1>", lambda e: self.dismiss(restore_clipboard=True))
        btn_close.bind("<Enter>", lambda e: btn_close.config(fg=self.TEXT_COLOR))
        btn_close.bind("<Leave>", lambda e: btn_close.config(fg=self.MUTED_TEXT))

        # 2. Текстовое тело в капсуле с ультратонким кастомным скролл-индикатором
        txt_frame = tk.Frame(main_frame, bg=self.BG_CARD)
        txt_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        scroll_canvas = tk.Canvas(
            txt_frame,
            width=6,
            bg=self.BG_CARD,
            highlightthickness=0,
            bd=0
        )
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
            selectforeground=self.ACCENT_CYAN
        )
        txt.insert(tk.END, content)
        txt.config(state=tk.DISABLED)
        txt.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Кастомный скролл: полупрозрачная тонкая таблетка со скругленными концами
        def _update_scrollbar(first_str, last_str):
            try:
                first = float(first_str)
                last = float(last_str)
            except (ValueError, TypeError):
                return

            scroll_canvas.delete("all")
            # Если текст целиком помещается в окно - скролл скрыт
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

            x = 3
            y1 = thumb_top + 2
            y2 = thumb_bottom - 2
            if y2 > y1:
                scroll_canvas.create_line(
                    x, y1, x, y2,
                    width=4,
                    fill="#3b4261",
                    capstyle=tk.ROUND,
                    tags="thumb"
                )

        txt.config(yscrollcommand=_update_scrollbar)

        # Колесико мыши для скроллинга
        def _on_mousewheel(event):
            try:
                txt.yview_scroll(int(-1 * (event.delta / 120)), "units")
            except Exception:
                pass

        txt.bind("<MouseWheel>", _on_mousewheel)
        scroll_canvas.bind("<MouseWheel>", _on_mousewheel)

        # Перетаскивание пальцем / курсором по тонкой полоске скролла
        def _on_canvas_drag(event):
            c_h = scroll_canvas.winfo_height()
            if c_h > 0:
                fraction = max(0.0, min(1.0, event.y / c_h))
                txt.yview_moveto(fraction)

        scroll_canvas.bind("<B1-Motion>", _on_canvas_drag)
        scroll_canvas.bind("<Button-1>", _on_canvas_drag)
        scroll_canvas.bind("<Enter>", lambda e: scroll_canvas.itemconfig("thumb", fill="#60a5fa"))
        scroll_canvas.bind("<Leave>", lambda e: scroll_canvas.itemconfig("thumb", fill="#3b4261"))

        # Динамический расчет высоты под контент (без лишнего футера)
        self.window.update_idletasks()
        lines = content.count("\n") + len(content) // 48 + 1
        target_h = min(self.max_h, max(140, 80 + lines * 22))
        self.re_anchor(self.card_w, target_h)

        # Фокус на окно для мгновенного закрытия по Escape
        try:
            self.window.focus_force()
        except Exception:
            pass
        self.window.bind("<Escape>", lambda e: self.dismiss(restore_clipboard=True))

    def show_error(self, session_id: int, error_message: str):
        """Отображение ошибки при сбое инференса или таймауте."""
        self.show_content(session_id, "✦ ОШИБКА", error_message)

    def copy_to_clipboard(self):
        """Копирование контента с after_cancel таймером сброса надписи (D-04, D-07)."""
        if not self.current_content:
            return
        pyperclip.copy(self.current_content)
        self.result_copied = True

        if self._btn_copy and self.is_alive():
            try:
                self._btn_copy.config(text="✓", fg=self.GREEN_SUCCESS)
            except Exception:
                pass

        self.cancel_copy_timer()
        self._copy_timer_id = self.master.after(2000, self._reset_copy_button)

    def _reset_copy_button(self):
        self._copy_timer_id = None
        if self._btn_copy and self.is_alive():
            try:
                self._btn_copy.config(text="📋", fg=self.ACCENT_CYAN)
            except Exception:
                pass

    def cancel_copy_timer(self):
        if self._copy_timer_id:
            try:
                self.master.after_cancel(self._copy_timer_id)
            except Exception:
                pass
            self._copy_timer_id = None

    def cancel_active_timers(self):
        """Безопасная отмена всех таймеров after_cancel (D-07)."""
        self.cancel_copy_timer()
        if self._dismiss_timer_id:
            try:
                self.master.after_cancel(self._dismiss_timer_id)
            except Exception:
                pass
            self._dismiss_timer_id = None

    def dismiss(self, restore_clipboard: bool = True):
        """Закрытие карточки с отменой таймеров и возвратом буфера при необходимости (D-04, D-07)."""
        self.cancel_active_timers()

        if restore_clipboard and not self.result_copied and self.context:
            if not getattr(self.context, "is_non_text_clipboard", False):
                orig_clip = getattr(self.context, "original_clipboard", None)
                if orig_clip is not None:
                    try:
                        pyperclip.copy(orig_clip)
                    except Exception:
                        pass

        self.is_destroyed = True
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                pass
            self.window = None
