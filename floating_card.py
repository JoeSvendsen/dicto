"""
floating_card.py
Плавающая немодальная карточка быстрого просмотра (AI Lookup & Floating Popup).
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


class FloatingCardWindow:
    """Плавающая темная карточка вывода результатов анализа текста."""

    BG_MAIN = "#0b0c16"
    BG_CARD = "#121324"
    BORDER_COLOR = "#1f2238"
    TEXT_COLOR = "#e2e8f0"
    MUTED_TEXT = "#94a3b8"
    ACCENT_CYAN = "#00d2ff"
    BTN_BG = "#1a1d30"
    BTN_HOVER = "#262b47"
    GREEN_SUCCESS = "#10b981"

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

        self.card_w = self.config.get("card_width", 460)
        self.loader_h = self.config.get("loader_height", 96)
        self.max_h = self.config.get("card_max_height", 420)
        self.auto_dismiss_sec = self.config.get("auto_dismiss_sec", 45)

        self._btn_copy = None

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
        """Мгновенное отображение лоадера карточки (< 100 мс)."""
        self.dismiss(restore_clipboard=False)  # Сброс предыдущего окна если было
        self.is_destroyed = False
        self.current_session_id = session_id
        self.cursor_pos = (cursor_x, cursor_y)
        self.work_area = work_area
        self.context = context
        self.result_copied = False
        self.current_content = ""

        self.window = tk.Toplevel(self.master)
        self.window.title("WhisperAI Lookup")
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.configure(bg=self.BORDER_COLOR)

        x, y = calculate_card_coordinates(cursor_x, cursor_y, self.card_w, self.loader_h, work_area)
        self.window.geometry(f"{self.card_w}x{self.loader_h}+{x}+{y}")

        # Внутренний контейнер с паддингом для имитации 1px границы
        main_frame = tk.Frame(self.window, bg=self.BG_MAIN, padx=14, pady=12)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)

        # Header
        header = tk.Frame(main_frame, bg=self.BG_MAIN)
        header.pack(fill=tk.X)

        badge = tk.Label(
            header,
            text="AI LOOKUP",
            bg="#0e2a38",
            fg=self.ACCENT_CYAN,
            font=("Segoe UI", 8, "bold"),
            padx=6,
            pady=2
        )
        badge.pack(side=tk.LEFT)

        btn_close = tk.Label(
            header,
            text="✕",
            bg=self.BG_MAIN,
            fg=self.MUTED_TEXT,
            font=("Segoe UI", 9),
            cursor="hand2"
        )
        btn_close.pack(side=tk.RIGHT)
        btn_close.bind("<Button-1>", lambda e: self.dismiss(restore_clipboard=True))

        lbl_loading = tk.Label(
            main_frame,
            text="⚡ Анализирую контекст...",
            bg=self.BG_MAIN,
            fg=self.TEXT_COLOR,
            font=("Segoe UI", 10),
            anchor="w"
        )
        lbl_loading.pack(fill=tk.X, pady=(10, 0))

        # Биндинги
        self.window.bind("<Escape>", lambda e: self.dismiss(restore_clipboard=True))

        # Автоматическое скрытие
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

    def show_content(self, session_id: int, badge_text: str, content: str):
        """Отображение готового результата SLM с проверкой session_id (D-01) и re_anchor (D-03)."""
        if session_id != self.current_session_id or not self.is_alive():
            return

        self.current_content = content

        for widget in self.window.winfo_children():
            widget.destroy()

        main_frame = tk.Frame(self.window, bg=self.BG_MAIN, padx=14, pady=12)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)

        # Header
        header = tk.Frame(main_frame, bg=self.BG_MAIN)
        header.pack(fill=tk.X, pady=(0, 8))

        badge = tk.Label(
            header,
            text=badge_text,
            bg="#0e2a38",
            fg=self.ACCENT_CYAN,
            font=("Segoe UI", 8, "bold"),
            padx=6,
            pady=2
        )
        badge.pack(side=tk.LEFT)

        btn_close = tk.Label(
            header,
            text="✕",
            bg=self.BG_MAIN,
            fg=self.MUTED_TEXT,
            font=("Segoe UI", 10),
            cursor="hand2"
        )
        btn_close.pack(side=tk.RIGHT)
        btn_close.bind("<Button-1>", lambda e: self.dismiss(restore_clipboard=True))

        # Текстовое тело с поддержкой скролла
        txt_frame = tk.Frame(main_frame, bg=self.BG_CARD)
        txt_frame.pack(fill=tk.BOTH, expand=True)

        txt = tk.Text(
            txt_frame,
            bg=self.BG_CARD,
            fg=self.TEXT_COLOR,
            font=("Segoe UI", 10),
            wrap=tk.WORD,
            relief=tk.FLAT,
            padx=8,
            pady=8,
            highlightthickness=0
        )
        txt.insert(tk.END, content)
        txt.config(state=tk.DISABLED)
        txt.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Footer с кнопкой копирования
        footer = tk.Frame(main_frame, bg=self.BG_MAIN)
        footer.pack(fill=tk.X, pady=(10, 0))

        self._btn_copy = tk.Label(
            footer,
            text="📋 Копировать",
            bg=self.BTN_BG,
            fg=self.ACCENT_CYAN,
            font=("Segoe UI", 9, "bold"),
            padx=12,
            pady=6,
            cursor="hand2"
        )
        self._btn_copy.pack(side=tk.RIGHT)
        self._btn_copy.bind("<Button-1>", lambda e: self.copy_to_clipboard())

        # Расчет высоты и динамическое якорение (D-03)
        self.window.update_idletasks()
        lines = content.count("\n") + len(content) // 45 + 1
        target_h = min(self.max_h, max(140, 100 + lines * 20))
        self.re_anchor(self.card_w, target_h)

    def show_error(self, session_id: int, error_message: str):
        """Отображение ошибки при сбое инференса или таймауте."""
        self.show_content(session_id, "[ОШИБКА]", error_message)

    def copy_to_clipboard(self):
        """Копирование контента с after_cancel таймером сброса надписи (D-04, D-07)."""
        if not self.current_content:
            return
        pyperclip.copy(self.current_content)
        self.result_copied = True

        if self._btn_copy and self.is_alive():
            try:
                self._btn_copy.config(text="✓ Скопировано!", fg=self.GREEN_SUCCESS)
            except Exception:
                pass

        self.cancel_copy_timer()
        self._copy_timer_id = self.master.after(2000, self._reset_copy_button)

    def _reset_copy_button(self):
        self._copy_timer_id = None
        if self._btn_copy and self.is_alive():
            try:
                self._btn_copy.config(text="📋 Копировать", fg=self.ACCENT_CYAN)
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
