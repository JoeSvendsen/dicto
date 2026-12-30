"""Полноценный Liquid Glass Dashboard Dicto AI v2.0 над системным треем."""

from __future__ import annotations

from datetime import datetime
import time
import tkinter as tk
from typing import Any, Callable, Optional

from dicto.constants import APP_NAME
from dicto.platform import PlatformAdapter, Rect


def compute_dashboard_geometry(
    win_w: int,
    win_h: int,
    screen_w: int,
    screen_h: int,
    work_area: Optional[Rect] = None,
) -> tuple[int, int, int]:
    """Вычисляет (x, y_end, y_start) для размещения панели в правом нижнем углу над треем."""
    if work_area is not None:
        x = max(0, work_area.right - win_w - 18)
        y_end = max(0, work_area.bottom - win_h - 12)
    else:
        x = max(0, screen_w - win_w - 18)
        y_end = max(0, screen_h - win_h - 52)
    y_start = y_end + 20
    return x, y_end, y_start


def _build_engine_ui_state(
    active_engine: Optional[str],
    is_switching: bool,
) -> dict[str, Any]:
    """Формирует цвета, текст статуса и параметры кнопки переключения ASR."""
    green = "#10b981"
    green_bg = "#10281b"
    green_hover = "#183e29"
    cyan = "#00d2ff"
    cyan_bg = "#0a273b"
    cyan_hover = "#123b57"
    amber = "#f59e0b"
    text_muted = "#94a3b8"
    btn_bg = "#15172b"

    if is_switching:
        return {
            "dot_color": amber,
            "status_text": "Переключение движка...",
            "asr_text": "⏳ Переключение...",
            "asr_fg": amber,
            "asr_bg": btn_bg,
            "asr_hover": btn_bg,
            "asr_target": None,
        }
    if active_engine == "tinyasr":
        return {
            "dot_color": green,
            "status_text": "Готов • TinyASR (CPU, быстрый)",
            "asr_text": "● TinyASR (⇄ Whisper)",
            "asr_fg": green,
            "asr_bg": green_bg,
            "asr_hover": green_hover,
            "asr_target": "whisper",
        }
    if active_engine == "whisper":
        return {
            "dot_color": cyan,
            "status_text": "Готов • Whisper large-v3-turbo",
            "asr_text": "● Whisper (⇄ TinyASR)",
            "asr_fg": cyan,
            "asr_bg": cyan_bg,
            "asr_hover": cyan_hover,
            "asr_target": "tinyasr",
        }
    return {
        "dot_color": text_muted,
        "status_text": "Загрузка модели...",
        "asr_text": "○ Загрузка...",
        "asr_fg": text_muted,
        "asr_bg": btn_bg,
        "asr_hover": btn_bg,
        "asr_target": None,
    }


class DashboardWindow:
    """Панель управления Dicto AI в стиле Liquid Glass в правом нижнем углу экрана."""

    BG = "#0b0c16"
    CARD = "#121424"
    BORDER = "#252846"
    ACCENT = "#00d2ff"
    GREEN = "#10b981"
    AMBER = "#f59e0b"
    PURPLE = "#a855f7"
    PURPLE_BG = "#261b40"
    PURPLE_HOVER = "#3a2562"
    CYAN_BG = "#0a273b"
    GREEN_BG = "#10281b"
    TEXT = "#f8fafc"
    TEXT2 = "#94a3b8"
    TEXT3 = "#64748b"
    DIVIDER = "#181a2e"
    BTN = "#15172b"
    BTN_HOVER = "#242746"
    CALM_ON_BG = "#10281b"
    CALM_ON_HOVER = "#183e29"
    LOG_ROW_HOVER = "#13152c"
    COPIED_BG = "#133824"
    WIDTH = 410
    TARGET_ALPHA = 0.95
    ANIM_STEPS = 8
    ANIM_INTERVAL_MS = 18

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
        platform: Optional[PlatformAdapter] = None,
        get_stats: Optional[Callable[[], tuple[int, int, float]]] = None,
        get_recent_logs: Optional[Callable[[], list[dict[str, Any]]]] = None,
        get_slm_info: Optional[Callable[[], dict[str, Any]]] = None,
        is_switching_engine: Optional[Callable[[], bool]] = None,
        on_toggle_slm: Optional[Callable[[], None]] = None,
        on_restart: Optional[Callable[[], None]] = None,
        get_vocabulary_count: Optional[Callable[[], int]] = None,
        on_add_vocabulary_term: Optional[Callable[[str], int]] = None,
    ):
        self.master = master
        self._get_active_engine = get_active_engine
        self._get_calm_mode = get_calm_mode
        self._on_select_engine = on_select_engine
        self._on_toggle_calm = on_toggle_calm
        self._on_open_logs = on_open_logs
        self._on_quit = on_quit
        self._platform = platform
        self._get_stats = get_stats
        self._get_recent_logs = get_recent_logs
        self._get_slm_info = get_slm_info
        self._is_switching_engine = is_switching_engine
        self._on_toggle_slm = on_toggle_slm
        self._on_restart = on_restart
        self._get_vocabulary_count = get_vocabulary_count
        self._on_add_vocabulary_term = on_add_vocabulary_term
        self.window: Optional[tk.Toplevel] = None
        self._anim_after_id: Optional[str] = None
        self._allow_blur_close: bool = False
        self._closed_at: float = 0.0

    @property
    def is_visible(self) -> bool:
        if self.window is None:
            return False
        try:
            return bool(self.window.winfo_exists())
        except Exception:
            return False

    def toggle(self) -> None:
        if self.is_visible:
            self.close()
        else:
            # Защита от мгновенного повторного открытия при клике на иконку трея,
            # когда панель только что закрылась по потере фокуса (FocusOut)
            if (time.monotonic() - self._closed_at) < 0.25:
                return
            self.show()

    def close(self) -> None:
        self._allow_blur_close = False
        if self._anim_after_id is not None:
            try:
                self.master.after_cancel(self._anim_after_id)
            except Exception:
                pass
            self._anim_after_id = None
        if self.window is not None:
            self._closed_at = time.monotonic()
            try:
                self.window.destroy()
            except Exception:
                pass
            self.window = None

    def _copy_text(self, text: str) -> None:
        if not text:
            return
        if self._platform is not None:
            self._platform.clipboard_copy(text)
            return
        try:
            self.master.clipboard_clear()
            self.master.clipboard_append(text)
        except Exception:
            pass

    def _reopen(self) -> None:
        self.close()
        self.show()

    def _animate_in(
        self,
        win: tk.Toplevel,
        x: int,
        w: int,
        h: int,
        y_end: int,
        y_start: int,
        step: int,
    ) -> None:
        if self.window is not win:
            return
        if step > self.ANIM_STEPS:
            self._anim_after_id = None
            return

        t = step / self.ANIM_STEPS
        ease = 1.0 - (1.0 - t) ** 3
        y = int(y_start + (y_end - y_start) * ease)
        alpha = min(self.TARGET_ALPHA, ease * 1.3)

        try:
            win.geometry(f"{w}x{h}+{x}+{y}")
            win.attributes("-alpha", alpha)
        except Exception:
            self._anim_after_id = None
            return

        if step < self.ANIM_STEPS:
            self._anim_after_id = self.master.after(
                self.ANIM_INTERVAL_MS,
                self._animate_in,
                win,
                x,
                w,
                h,
                y_end,
                y_start,
                step + 1,
            )
        else:
            self._anim_after_id = None

    def show(self) -> None:
        if self.is_visible:
            return

        win = tk.Toplevel(self.master)
        win.title(f"{APP_NAME} AI Dashboard")
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.attributes("-alpha", 0.0)
        win.configure(bg=self.BORDER)
        win.protocol("WM_DELETE_WINDOW", self.close)
        self.window = win

        drag_state = {"x": 0, "y": 0}

        def on_drag_start(event) -> None:
            drag_state["x"] = event.x_root - win.winfo_x()
            drag_state["y"] = event.y_root - win.winfo_y()

        def on_drag_motion(event) -> None:
            win.geometry(f"+{event.x_root - drag_state['x']}+{event.y_root - drag_state['y']}")

        # Внешний контейнер с рамкой 1px
        inner = tk.Frame(win, bg=self.BG)
        inner.pack(fill="both", expand=True, padx=1, pady=1)

        # Верхняя акцентная полоска
        accent_stripe = tk.Frame(inner, bg=self.ACCENT, height=2, cursor="fleur")
        accent_stripe.pack(fill="x")
        accent_stripe.bind("<Button-1>", on_drag_start)
        accent_stripe.bind("<B1-Motion>", on_drag_motion)

        main = tk.Frame(inner, bg=self.BG)
        main.pack(fill="both", expand=True, padx=18, pady=(14, 16))

        spacer = tk.Frame(main, bg=self.BG, height=0, width=self.WIDTH - 36)
        spacer.pack(fill="x")
        spacer.pack_propagate(False)

        # -- Шапка --
        hdr = tk.Frame(main, bg=self.BG, cursor="fleur")
        hdr.pack(fill="x", pady=(0, 4))
        hdr.bind("<Button-1>", on_drag_start)
        hdr.bind("<B1-Motion>", on_drag_motion)

        title_box = tk.Frame(hdr, bg=self.BG, cursor="fleur")
        title_box.pack(side="left")
        title_box.bind("<Button-1>", on_drag_start)
        title_box.bind("<B1-Motion>", on_drag_motion)

        lbl_title = tk.Label(
            title_box,
            text=APP_NAME,
            font=("Segoe UI", 14, "bold"),
            fg=self.TEXT,
            bg=self.BG,
            cursor="fleur",
        )
        lbl_title.pack(side="left")
        lbl_title.bind("<Button-1>", on_drag_start)
        lbl_title.bind("<B1-Motion>", on_drag_motion)

        badge_ai = tk.Label(
            title_box,
            text="✦ AI v2.0",
            font=("Segoe UI", 8, "bold"),
            fg=self.ACCENT,
            bg=self.CYAN_BG,
            padx=6,
            pady=1,
        )
        badge_ai.pack(side="left", padx=(8, 0))

        close_btn = tk.Label(
            hdr,
            text="\u2715",
            font=("Segoe UI", 11),
            fg=self.TEXT3,
            bg=self.BG,
            cursor="hand2",
            padx=6,
            pady=2,
        )
        close_btn.pack(side="right")
        close_btn.bind("<Button-1>", lambda _e: self.close())
        close_btn.bind("<Enter>", lambda _e: close_btn.configure(fg=self.ACCENT))
        close_btn.bind("<Leave>", lambda _e: close_btn.configure(fg=self.TEXT3))

        # -- Статус движка --
        active = self._get_active_engine()
        switching = bool(self._is_switching_engine()) if self._is_switching_engine else False
        eng_ui = _build_engine_ui_state(active, switching)

        status_f = tk.Frame(main, bg=self.BG)
        status_f.pack(fill="x", pady=(2, 8))

        dot_cv = tk.Canvas(status_f, width=10, height=10, bg=self.BG, highlightthickness=0)
        dot_cv.pack(side="left", padx=(0, 7), pady=3)
        dot_cv.create_oval(1, 1, 9, 9, fill=eng_ui["dot_color"], outline=eng_ui["dot_color"])

        tk.Label(
            status_f,
            text=eng_ui["status_text"],
            font=("Segoe UI", 9, "bold"),
            fg=self.TEXT2,
            bg=self.BG,
        ).pack(side="left")

        # -- Режимы и хоткеи --
        modes_box = tk.Frame(main, bg=self.CARD, padx=10, pady=8)
        modes_box.pack(fill="x", pady=(4, 10))

        def make_mode_row(key_txt: str, name_txt: str, desc_txt: str, fg_chip: str, bg_chip: str) -> None:
            r = tk.Frame(modes_box, bg=self.CARD)
            r.pack(fill="x", pady=2)
            tk.Label(
                r,
                text=key_txt,
                font=("Consolas", 8, "bold"),
                fg=fg_chip,
                bg=bg_chip,
                padx=6,
                pady=1,
                width=11,
                anchor="center",
            ).pack(side="left")
            tk.Label(
                r,
                text=name_txt,
                font=("Segoe UI", 8, "bold"),
                fg=self.TEXT,
                bg=self.CARD,
            ).pack(side="left", padx=(8, 4))
            tk.Label(
                r,
                text=f"• {desc_txt}",
                font=("Segoe UI", 8),
                fg=self.TEXT3,
                bg=self.CARD,
            ).pack(side="left")

        make_mode_row("Ctrl+Alt+D", "Диктовка", "вставка речи на месте", self.GREEN, self.GREEN_BG)
        make_mode_row("Ctrl+Alt+F", "Voice Edit", "исправление текста", self.PURPLE, self.PURPLE_BG)
        make_mode_row("Ctrl+Alt+T", "AI Lookup", "перевод у курсора", self.ACCENT, self.CYAN_BG)

        # -- Статистика за сегодня --
        dict_count, edit_count, total_sec = (
            self._get_stats() if self._get_stats is not None else (0, 0, 0.0)
        )
        minutes = total_sec / 60.0

        stats_strip = tk.Frame(main, bg=self.BG)
        stats_strip.pack(fill="x", pady=(0, 10))

        tk.Label(stats_strip, text="СЕГОДНЯ:", font=("Segoe UI", 7, "bold"), fg=self.TEXT3, bg=self.BG).pack(
            side="left", padx=(0, 6)
        )
        tk.Label(stats_strip, text=f"● {dict_count}", font=("Segoe UI", 8, "bold"), fg=self.GREEN, bg=self.BG).pack(
            side="left"
        )
        tk.Label(stats_strip, text="диктов.", font=("Segoe UI", 7), fg=self.TEXT2, bg=self.BG).pack(
            side="left", padx=(2, 8)
        )
        tk.Label(stats_strip, text=f"● {edit_count}", font=("Segoe UI", 8, "bold"), fg=self.PURPLE, bg=self.BG).pack(
            side="left"
        )
        tk.Label(stats_strip, text="AI действий", font=("Segoe UI", 7), fg=self.TEXT2, bg=self.BG).pack(
            side="left", padx=(2, 8)
        )
        tk.Label(stats_strip, text=f"● {minutes:.1f} мин", font=("Segoe UI", 8, "bold"), fg=self.AMBER, bg=self.BG).pack(
            side="left"
        )
        tk.Label(stats_strip, text="сэкономлено", font=("Segoe UI", 7), fg=self.TEXT2, bg=self.BG).pack(
            side="left", padx=(2, 0)
        )

        tk.Frame(main, bg=self.DIVIDER, height=1).pack(fill="x", pady=(0, 8))

        # -- История (12 последних записей) --
        logs = self._get_recent_logs() if self._get_recent_logs is not None else []

        history_hdr = tk.Frame(main, bg=self.BG)
        history_hdr.pack(fill="x", pady=(0, 6))
        tk.Label(history_hdr, text="ИСТОРИЯ", font=("Segoe UI", 8, "bold"), fg=self.TEXT3, bg=self.BG).pack(
            side="left"
        )
        tk.Label(
            history_hdr,
            text="кликните для копирования",
            font=("Segoe UI", 7),
            fg=self.TEXT3,
            bg=self.BG,
        ).pack(side="right")

        if logs:
            today_str = datetime.now().strftime("%Y-%m-%d")
            for entry in reversed(logs):
                row = tk.Frame(main, bg=self.BG, cursor="hand2")
                row.pack(fill="x", pady=1)

                is_today = entry.get("date") == today_str
                time_s = str(entry.get("time", ""))
                date_s = str(entry.get("date", ""))
                time_display = time_s[:5] if is_today else f"{date_s[5:]} {time_s[:5]}"
                time_width = 5 if is_today else 10

                tk.Label(
                    row,
                    text=time_display,
                    font=("Consolas", 8),
                    fg=self.TEXT3,
                    bg=self.BG,
                    width=time_width,
                    anchor="w",
                ).pack(side="left")

                entry_type = entry.get("type")
                if entry_type == "lookup":
                    tk.Label(
                        row,
                        text="✦ Lookup",
                        font=("Segoe UI", 7, "bold"),
                        fg=self.ACCENT,
                        bg=self.CYAN_BG,
                        padx=4,
                        pady=0,
                    ).pack(side="left", padx=(4, 6))
                    prompt_txt = entry.get("prompt", "")
                    res_txt = entry.get("text", "")
                    preview = f"{prompt_txt} \u2192 {res_txt}" if prompt_txt else res_txt
                elif entry_type == "edit":
                    tk.Label(
                        row,
                        text="✦ Edit",
                        font=("Segoe UI", 7, "bold"),
                        fg=self.PURPLE,
                        bg=self.PURPLE_BG,
                        padx=4,
                        pady=0,
                    ).pack(side="left", padx=(4, 6))
                    prompt_txt = entry.get("prompt", "")
                    res_txt = entry.get("text", "")
                    preview = f"\u00ab{prompt_txt}\u00bb \u2192 {res_txt}" if prompt_txt else res_txt
                else:
                    dur_val = float(entry.get("duration", 0) or 0)
                    if dur_val > 0:
                        tk.Label(
                            row,
                            text=f"{dur_val:.0f}s",
                            font=("Consolas", 8),
                            fg="#f97316",
                            bg=self.BG,
                            width=3,
                            anchor="e",
                        ).pack(side="left", padx=(3, 6))
                    else:
                        tk.Frame(row, bg=self.BG, width=28).pack(side="left")
                    preview = str(entry.get("text", ""))

                max_chars = 38 if is_today else 32
                if len(preview) > max_chars:
                    preview = preview[:max_chars] + "\u2026"

                tk.Label(row, text=preview, font=("Segoe UI", 8), fg=self.TEXT2, bg=self.BG, anchor="w").pack(
                    side="left", fill="x"
                )

                full_text = str(entry.get("text", ""))
                all_widgets = [row] + list(row.winfo_children())

                def _on_copy(_e, txt=full_text, ws=all_widgets) -> None:
                    self._copy_text(txt)
                    for w in ws:
                        try:
                            w.configure(bg=self.COPIED_BG)
                        except Exception:
                            pass
                    row_ref = ws[0]

                    def _restore_bg(widgets=ws) -> None:
                        for w in widgets:
                            try:
                                if w.winfo_exists():
                                    w.configure(bg=self.BG)
                            except Exception:
                                pass

                    try:
                        row_ref.after(350, _restore_bg)
                    except Exception:
                        pass

                for w in all_widgets:
                    w.bind("<Button-1>", _on_copy)
                    w.bind(
                        "<Enter>",
                        lambda _e, ws=all_widgets: [x.configure(bg=self.LOG_ROW_HOVER) for x in ws if x.winfo_exists()],
                    )
                    w.bind(
                        "<Leave>",
                        lambda _e, ws=all_widgets: [x.configure(bg=self.BG) for x in ws if x.winfo_exists()],
                    )
        else:
            tk.Label(main, text="Записей пока нет", font=("Segoe UI", 8), fg=self.TEXT3, bg=self.BG).pack(
                anchor="w", pady=(0, 4)
            )

        tk.Frame(main, bg=self.DIVIDER, height=1).pack(fill="x", pady=(10, 8))

        # -- Блок ДВИЖКИ (STT & SLM) --
        eng_header = tk.Frame(main, bg=self.BG)
        eng_header.pack(fill="x", pady=(0, 4))
        tk.Label(eng_header, text="ДВИЖКИ (STT & SLM)", font=("Segoe UI", 8, "bold"), fg=self.TEXT3, bg=self.BG).pack(
            side="left"
        )

        eng_btns = tk.Frame(main, bg=self.BG)
        eng_btns.pack(fill="x", pady=(0, 10))

        btn_asr = tk.Label(
            eng_btns,
            text=eng_ui["asr_text"],
            font=("Segoe UI", 8, "bold"),
            fg=eng_ui["asr_fg"],
            bg=eng_ui["asr_bg"],
            padx=6,
            pady=5,
            cursor="hand2" if eng_ui["asr_target"] else "arrow",
        )
        btn_asr.pack(side="left", expand=True, fill="x", padx=(0, 3))
        if eng_ui["asr_target"]:
            target = eng_ui["asr_target"]
            btn_asr.bind("<Button-1>", lambda _e, tgt=target: (self._on_select_engine(tgt), self.close()))
            btn_asr.bind("<Enter>", lambda _e, b=btn_asr, h=eng_ui["asr_hover"]: b.configure(bg=h))
            btn_asr.bind("<Leave>", lambda _e, b=btn_asr, c=eng_ui["asr_bg"]: b.configure(bg=c))

        slm_info = self._get_slm_info() if self._get_slm_info is not None else {"enabled": False, "model": "rules_only"}
        slm_enabled = bool(slm_info.get("enabled", False))
        slm_model = str(slm_info.get("model", "qwen2.5-1.5b")).lower()
        if slm_enabled:
            is_15b = "1.5b" in slm_model
            slm_text = "● Qwen 2.5-1.5B (⇄ 0.5B)" if is_15b else "● Qwen 2.5-0.5B (⇄ 1.5B)"
            slm_fg = self.PURPLE
            slm_bg = self.PURPLE_BG
            slm_hover = self.PURPLE_HOVER
            can_toggle_slm = self._on_toggle_slm is not None
        else:
            slm_text = "○ SLM отключена (rules_only)"
            slm_fg = self.TEXT3
            slm_bg = self.BTN
            slm_hover = self.BTN
            can_toggle_slm = False

        btn_slm = tk.Label(
            eng_btns,
            text=slm_text,
            font=("Segoe UI", 8, "bold"),
            fg=slm_fg,
            bg=slm_bg,
            padx=6,
            pady=5,
            cursor="hand2" if can_toggle_slm else "arrow",
        )
        btn_slm.pack(side="left", expand=True, fill="x", padx=(3, 0))
        if can_toggle_slm and self._on_toggle_slm is not None:
            btn_slm.bind("<Button-1>", lambda _e: self._on_toggle_slm())
            btn_slm.bind("<Enter>", lambda _e, b=btn_slm, h=slm_hover: b.configure(bg=h))
            btn_slm.bind("<Leave>", lambda _e, b=btn_slm, c=slm_bg: b.configure(bg=c))

        # -- Быстрое пополнение личного словаря (без перезапуска) --
        if self._on_add_vocabulary_term is not None:
            vocab_hdr = tk.Frame(main, bg=self.BG)
            vocab_hdr.pack(fill="x", pady=(0, 4))
            vocab_cnt = int(self._get_vocabulary_count()) if self._get_vocabulary_count is not None else 0
            lbl_vocab_title = tk.Label(
                vocab_hdr,
                text=f"ЛИЧНЫЙ СЛОВАРЬ ({vocab_cnt})",
                font=("Segoe UI", 8, "bold"),
                fg=self.TEXT3,
                bg=self.BG,
            )
            lbl_vocab_title.pack(side="left")
            lbl_vocab_status = tk.Label(
                vocab_hdr,
                text="термины через запятую",
                font=("Segoe UI", 7),
                fg=self.TEXT3,
                bg=self.BG,
            )
            lbl_vocab_status.pack(side="right")

            vocab_row = tk.Frame(main, bg=self.BG)
            vocab_row.pack(fill="x", pady=(0, 10))

            vocab_entry = tk.Entry(
                vocab_row,
                font=("Segoe UI", 9),
                bg=self.CARD,
                fg=self.TEXT,
                insertbackground=self.ACCENT,
                relief=tk.FLAT,
                highlightthickness=1,
                highlightbackground=self.BORDER,
                highlightcolor=self.ACCENT,
            )
            vocab_entry.pack(side="left", expand=True, fill="x", ipady=4, padx=(0, 6))

            def _submit_vocab(_e=None) -> None:
                raw = vocab_entry.get().strip()
                if not raw or self._on_add_vocabulary_term is None:
                    return
                added = self._on_add_vocabulary_term(raw)
                vocab_entry.delete(0, tk.END)
                new_cnt = int(self._get_vocabulary_count()) if self._get_vocabulary_count is not None else vocab_cnt
                lbl_vocab_title.configure(text=f"ЛИЧНЫЙ СЛОВАРЬ ({new_cnt})")
                if added > 0:
                    lbl_vocab_status.configure(text=f"✓ Добавлено: {added}", fg=self.GREEN)
                else:
                    lbl_vocab_status.configure(text="Уже есть в словаре", fg=self.AMBER)
                try:
                    win.after(
                        1500,
                        lambda: lbl_vocab_status.configure(text="термины через запятую", fg=self.TEXT3)
                        if lbl_vocab_status.winfo_exists()
                        else None,
                    )
                except Exception:
                    pass

            vocab_entry.bind("<Return>", _submit_vocab)
            btn_add_vocab = tk.Label(
                vocab_row,
                text="+ В словарь",
                font=("Segoe UI Semibold", 8),
                fg=self.ACCENT,
                bg=self.CYAN_BG,
                padx=10,
                pady=5,
                cursor="hand2",
            )
            btn_add_vocab.pack(side="right")
            btn_add_vocab.bind("<Button-1>", _submit_vocab)
            btn_add_vocab.bind("<Enter>", lambda _e: btn_add_vocab.configure(bg="#123b57"))
            btn_add_vocab.bind("<Leave>", lambda _e: btn_add_vocab.configure(bg=self.CYAN_BG))

        # -- Нижние кнопки действий --
        btns = tk.Frame(main, bg=self.BG)
        btns.pack(fill="x")

        def make_action_btn(
            text: str,
            command: Callable[[], None],
            bg_c: str = self.BTN,
            hover_c: str = self.BTN_HOVER,
            fg_c: str = self.TEXT,
        ) -> tk.Label:
            btn = tk.Label(
                btns,
                text=text,
                font=("Segoe UI Semibold", 8),
                fg=fg_c,
                bg=bg_c,
                padx=8,
                pady=6,
                cursor="hand2",
            )
            btn.pack(side="left", expand=True, fill="x", padx=2)
            btn.bind("<Button-1>", lambda _e: command())
            btn.bind("<Enter>", lambda _e: btn.configure(bg=hover_c))
            btn.bind("<Leave>", lambda _e: btn.configure(bg=bg_c))
            return btn

        def toggle_calm_and_refresh() -> None:
            self._on_toggle_calm()
            self._reopen()

        if self._get_calm_mode():
            make_action_btn("✓ Calm", toggle_calm_and_refresh, self.CALM_ON_BG, self.CALM_ON_HOVER)
        else:
            make_action_btn("Calm Mode", toggle_calm_and_refresh)

        make_action_btn("Логи", self._on_open_logs)
        if self._on_restart is not None:
            make_action_btn("⟳ Перезапуск", self._on_restart)
        make_action_btn("✕ Выход", self._on_quit)

        # -- Liquid Glass chrome + позиционирование над треем --
        win.update_idletasks()
        if self._platform is not None:
            try:
                self._platform.apply_window_chrome(
                    win.winfo_id(),
                    topmost=True,
                    liquid_glass=True,
                    dark_titlebar=True,
                )
            except Exception:
                pass

        win_w = max(self.WIDTH, win.winfo_reqwidth())
        win_h = win.winfo_reqheight()
        screen_w = self.master.winfo_screenwidth()
        screen_h = self.master.winfo_screenheight()
        work_area = None
        if self._platform is not None:
            try:
                work_area = self._platform.get_cursor_context().work_area
            except Exception:
                work_area = None

        x, y_end, y_start = compute_dashboard_geometry(
            win_w=win_w,
            win_h=win_h,
            screen_w=screen_w,
            screen_h=screen_h,
            work_area=work_area,
        )
        win.geometry(f"{win_w}x{win_h}+{x}+{y_start}")
        self._animate_in(win, x, win_w, win_h, y_end, y_start, 0)

        # Автозакрытие по клику вне панели (FocusOut) и по Escape
        self._allow_blur_close = False

        def _arm_blur_close() -> None:
            if self.window is not win:
                return
            try:
                if win.winfo_exists():
                    win.focus_force()
                    self._allow_blur_close = True
            except Exception:
                pass

        def _check_focus_lost() -> None:
            if not self._allow_blur_close or self.window is not win:
                return
            try:
                if not win.winfo_exists():
                    return
                focused = win.focus_get()
                if focused is None or focused.winfo_toplevel() != win:
                    self.close()
            except Exception:
                pass

        win.bind("<Escape>", lambda _e: self.close())
        win.bind("<FocusOut>", lambda _e: win.after(60, _check_focus_lost))
        win.after(220, _arm_blur_close)
