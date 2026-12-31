"""Окно настройки моделей ИИ (Локальные, DeepSeek, GLM, Qwen, Kimi, MiniMax, OpenRouter, OpenAI, Gemini, Claude, Custom)."""

from __future__ import annotations

import copy
import threading
import tkinter as tk
from tkinter import ttk
from typing import Any, Callable, Optional

from dicto.i18n import t
from dicto.postprocess.cloud import (
    CLOUD_PROVIDER_ORDER,
    CLOUD_PROVIDERS,
    create_cloud_backend,
    get_provider_spec,
)

LOCAL_MODELS: tuple[tuple[str, str, str], ...] = (
    ("qwen2.5-1.5b", "Qwen 2.5-1.5B (GGUF)", "models/qwen2.5-1.5b-instruct-q4_k_m.gguf"),
    ("qwen2.5-0.5b", "Qwen 2.5-0.5B (GGUF, легкая)", "models/qwen2.5-0.5b-instruct-q4_k_m.gguf"),
)


class LLMSettingsDialog:
    """Неблокирующее окно выбора режима ИИ и настройки API-ключей облачных провайдеров."""

    BG = "#0d1224"
    CARD_BG = "#141b34"
    ENTRY_BG = "#0a0f1f"
    BORDER = "#2a3554"
    TEXT = "#f8fafc"
    TEXT2 = "#cbd5e1"
    MUTED = "#94a3b8"
    ACCENT = "#38bdf8"
    GREEN = "#34d399"
    RED = "#f87171"
    AMBER = "#fbbf24"

    def __init__(
        self,
        master: tk.Tk,
        *,
        post_processor_config: dict[str, Any],
        on_apply: Callable[[dict[str, Any], Callable[[bool, str], None]], None],
        lang: str = "ru",
    ) -> None:
        self.master = master
        self._lang = lang
        self._on_apply = on_apply
        self._pp_cfg = copy.deepcopy(post_processor_config or {})

        cloud_cfg = self._pp_cfg.setdefault("cloud", {})
        raw_providers = cloud_cfg.get("providers") if isinstance(cloud_cfg.get("providers"), dict) else {}
        self._providers_draft: dict[str, dict[str, str]] = {}
        for pid in CLOUD_PROVIDER_ORDER:
            spec = CLOUD_PROVIDERS[pid]
            saved = raw_providers.get(pid) if isinstance(raw_providers.get(pid), dict) else {}
            self._providers_draft[pid] = {
                "api_key": str(saved.get("api_key", "")),
                "model": str(saved.get("model", "") or spec.default_model),
                "base_url": str(saved.get("base_url", "") or spec.default_base_url),
            }

        self.window: Optional[tk.Toplevel] = None
        self._current_provider: str = str(cloud_cfg.get("provider", "deepseek")).strip().lower()
        if self._current_provider not in CLOUD_PROVIDERS:
            self._current_provider = "deepseek"

        self._mode_var: Optional[tk.StringVar] = None
        self._local_model_var: Optional[tk.StringVar] = None
        self._provider_display_var: Optional[tk.StringVar] = None
        self._model_var: Optional[tk.StringVar] = None
        self._base_url_var: Optional[tk.StringVar] = None
        self._api_key_var: Optional[tk.StringVar] = None
        self._show_key: bool = False
        self._busy: bool = False

        self._provider_name_to_id: dict[str, str] = {CLOUD_PROVIDERS[pid].name: pid for pid in CLOUD_PROVIDER_ORDER}
        self._model_combo: Optional[ttk.Combobox] = None
        self._key_entry: Optional[tk.Entry] = None
        self._toggle_key_btn: Optional[tk.Button] = None
        self._key_hint_lbl: Optional[tk.Label] = None
        self._status_lbl: Optional[tk.Label] = None
        self._test_btn: Optional[tk.Button] = None
        self._save_btn: Optional[tk.Button] = None
        self._local_frame: Optional[tk.Frame] = None
        self._cloud_frame: Optional[tk.Frame] = None

    @property
    def is_visible(self) -> bool:
        if self.window is None:
            return False
        try:
            return bool(self.window.winfo_exists())
        except Exception:
            return False

    def close(self) -> None:
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                pass
            self.window = None

    def show(self) -> None:
        if self.is_visible and self.window is not None:
            try:
                self.window.lift()
                self.window.focus_force()
            except Exception:
                pass
            return

        lang = self._lang
        win = tk.Toplevel(self.master)
        win.title(t("llm_settings_title", lang))
        win.configure(bg=self.BG)
        win.resizable(False, False)
        win.attributes("-topmost", True)
        win.protocol("WM_DELETE_WINDOW", self.close)
        self.window = win

        style = ttk.Style(win)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "Dicto.TCombobox",
            fieldbackground=self.ENTRY_BG,
            background=self.CARD_BG,
            foreground=self.TEXT,
            bordercolor=self.BORDER,
            arrowcolor=self.ACCENT,
        )

        container = tk.Frame(win, bg=self.BG, padx=18, pady=16)
        container.pack(fill="both", expand=True)

        tk.Label(
            container,
            text=t("llm_settings_title", lang),
            bg=self.BG,
            fg=self.TEXT,
            font=("Segoe UI", 12, "bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 10))

        # --- Выбор режима ---
        mode_card = tk.Frame(container, bg=self.CARD_BG, padx=12, pady=10, highlightbackground=self.BORDER, highlightthickness=1)
        mode_card.pack(fill="x", pady=(0, 10))

        tk.Label(
            mode_card,
            text=t("llm_mode_label", lang),
            bg=self.CARD_BG,
            fg=self.MUTED,
            font=("Segoe UI", 8, "bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 6))

        init_mode = str(self._pp_cfg.get("mode", "rules_only")).strip().lower()
        if init_mode not in ("rules_only", "slm", "cloud"):
            init_mode = "rules_only"
        self._mode_var = tk.StringVar(value=init_mode)

        modes_row = tk.Frame(mode_card, bg=self.CARD_BG)
        modes_row.pack(fill="x")
        for m_val, m_key in (
            ("rules_only", "llm_mode_rules"),
            ("slm", "llm_mode_local"),
            ("cloud", "llm_mode_cloud"),
        ):
            rb = tk.Radiobutton(
                modes_row,
                text=t(m_key, lang),
                variable=self._mode_var,
                value=m_val,
                command=self._on_mode_changed,
                bg=self.CARD_BG,
                fg=self.TEXT,
                selectcolor=self.ENTRY_BG,
                activebackground=self.CARD_BG,
                activeforeground=self.ACCENT,
                font=("Segoe UI", 9),
                anchor="w",
            )
            rb.pack(fill="x", pady=1)

        # --- Секция локальной модели ---
        local_frame = tk.Frame(container, bg=self.CARD_BG, padx=12, pady=10, highlightbackground=self.BORDER, highlightthickness=1)
        self._local_frame = local_frame
        tk.Label(
            local_frame,
            text=t("llm_local_model_label", lang),
            bg=self.CARD_BG,
            fg=self.MUTED,
            font=("Segoe UI", 8, "bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 6))

        cur_local = str(self._pp_cfg.get("model", "qwen2.5-1.5b")).strip().lower()
        if cur_local not in {m[0] for m in LOCAL_MODELS}:
            cur_local = "qwen2.5-1.5b"
        self._local_model_var = tk.StringVar(value=cur_local)
        for m_id, m_label, _m_path in LOCAL_MODELS:
            tk.Radiobutton(
                local_frame,
                text=m_label,
                variable=self._local_model_var,
                value=m_id,
                bg=self.CARD_BG,
                fg=self.TEXT,
                selectcolor=self.ENTRY_BG,
                activebackground=self.CARD_BG,
                activeforeground=self.ACCENT,
                font=("Segoe UI", 9),
                anchor="w",
            ).pack(fill="x", pady=1)

        # --- Секция облачных провайдеров ---
        cloud_frame = tk.Frame(container, bg=self.CARD_BG, padx=12, pady=10, highlightbackground=self.BORDER, highlightthickness=1)
        self._cloud_frame = cloud_frame

        # Провайдер
        tk.Label(cloud_frame, text=t("llm_provider_label", lang), bg=self.CARD_BG, fg=self.MUTED, font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x")
        self._provider_display_var = tk.StringVar(value=CLOUD_PROVIDERS[self._current_provider].name)
        provider_combo = ttk.Combobox(
            cloud_frame,
            textvariable=self._provider_display_var,
            values=[CLOUD_PROVIDERS[pid].name for pid in CLOUD_PROVIDER_ORDER],
            state="readonly",
            style="Dicto.TCombobox",
            font=("Segoe UI", 9),
            width=44,
        )
        provider_combo.pack(fill="x", pady=(3, 8))
        provider_combo.bind("<<ComboboxSelected>>", self._on_provider_selected)

        # Модель (редактируемый combobox)
        tk.Label(cloud_frame, text=t("llm_model_label", lang), bg=self.CARD_BG, fg=self.MUTED, font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x")
        self._model_var = tk.StringVar()
        self._model_combo = ttk.Combobox(
            cloud_frame,
            textvariable=self._model_var,
            state="normal",
            style="Dicto.TCombobox",
            font=("Segoe UI", 9),
            width=44,
        )
        self._model_combo.pack(fill="x", pady=(3, 8))

        # Base URL
        tk.Label(cloud_frame, text=t("llm_base_url_label", lang), bg=self.CARD_BG, fg=self.MUTED, font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x")
        self._base_url_var = tk.StringVar()
        tk.Entry(
            cloud_frame,
            textvariable=self._base_url_var,
            bg=self.ENTRY_BG,
            fg=self.TEXT,
            insertbackground=self.ACCENT,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=self.BORDER,
            highlightcolor=self.ACCENT,
            font=("Consolas", 9),
        ).pack(fill="x", ipady=4, pady=(3, 8))

        # API Key + кнопка Показать/Скрыть
        tk.Label(cloud_frame, text=t("llm_api_key_label", lang), bg=self.CARD_BG, fg=self.MUTED, font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x")
        key_row = tk.Frame(cloud_frame, bg=self.CARD_BG)
        key_row.pack(fill="x", pady=(3, 2))
        self._api_key_var = tk.StringVar()
        self._key_entry = tk.Entry(
            key_row,
            textvariable=self._api_key_var,
            show="*",
            bg=self.ENTRY_BG,
            fg=self.TEXT,
            insertbackground=self.ACCENT,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=self.BORDER,
            highlightcolor=self.ACCENT,
            font=("Consolas", 9),
        )
        self._key_entry.pack(side="left", fill="x", expand=True, ipady=4)
        self._toggle_key_btn = tk.Button(
            key_row,
            text=t("llm_show_key", lang),
            command=self._toggle_key_visibility,
            bg="#1e293b",
            fg=self.TEXT2,
            activebackground="#334155",
            activeforeground=self.TEXT,
            relief=tk.FLAT,
            font=("Segoe UI", 8),
            padx=8,
            cursor="hand2",
        )
        self._toggle_key_btn.pack(side="right", padx=(6, 0), ipady=2)

        self._key_hint_lbl = tk.Label(
            cloud_frame,
            text="",
            bg=self.CARD_BG,
            fg=self.MUTED,
            font=("Segoe UI", 7),
            anchor="w",
        )
        self._key_hint_lbl.pack(fill="x", pady=(0, 6))

        self._test_btn = tk.Button(
            cloud_frame,
            text=t("llm_btn_test", lang),
            command=self._on_test_clicked,
            bg="#16304c",
            fg=self.ACCENT,
            activebackground="#1d4066",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            font=("Segoe UI", 9, "bold"),
            padx=12,
            pady=5,
            cursor="hand2",
        )
        self._test_btn.pack(anchor="w", pady=(2, 0))

        # --- Строка статуса ---
        self._status_lbl = tk.Label(
            container,
            text="",
            bg=self.BG,
            fg=self.TEXT2,
            font=("Segoe UI", 8),
            anchor="w",
            wraplength=420,
            justify="left",
        )
        self._status_lbl.pack(fill="x", pady=(8, 8))

        # --- Кнопки действий ---
        btns = tk.Frame(container, bg=self.BG)
        btns.pack(fill="x")
        tk.Button(
            btns,
            text=t("llm_btn_cancel", lang),
            command=self.close,
            bg="#1e293b",
            fg=self.TEXT2,
            activebackground="#334155",
            activeforeground=self.TEXT,
            relief=tk.FLAT,
            font=("Segoe UI", 9),
            padx=14,
            pady=6,
            cursor="hand2",
        ).pack(side="right", padx=(8, 0))

        self._save_btn = tk.Button(
            btns,
            text=t("llm_btn_save", lang),
            command=self._on_save_clicked,
            bg="#0ea5e9",
            fg="#06121f",
            activebackground="#38bdf8",
            activeforeground="#06121f",
            relief=tk.FLAT,
            font=("Segoe UI", 9, "bold"),
            padx=16,
            pady=6,
            cursor="hand2",
        )
        self._save_btn.pack(side="right")

        self._load_provider_into_fields(self._current_provider)
        self._on_mode_changed()

        # Центрирование окна на экране
        win.update_idletasks()
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        ww = max(460, win.winfo_reqwidth())
        wh = win.winfo_reqheight()
        wx = max(0, (sw - ww) // 2)
        wy = max(0, (sh - wh) // 2)
        win.geometry(f"{ww}x{wh}+{wx}+{wy}")
        win.bind("<Escape>", lambda _e: self.close())
        win.focus_force()

    def _stash_current_provider_fields(self) -> None:
        if self._model_var is None or self._base_url_var is None or self._api_key_var is None:
            return
        self._providers_draft[self._current_provider] = {
            "api_key": self._api_key_var.get().strip(),
            "model": self._model_var.get().strip(),
            "base_url": self._base_url_var.get().strip(),
        }

    def _load_provider_into_fields(self, provider_id: str) -> None:
        spec = get_provider_spec(provider_id)
        draft = self._providers_draft.get(provider_id, {})
        if self._model_combo is not None:
            self._model_combo["values"] = list(spec.suggested_models)
        if self._model_var is not None:
            self._model_var.set(draft.get("model") or spec.default_model)
        if self._base_url_var is not None:
            self._base_url_var.set(draft.get("base_url") or spec.default_base_url)
        if self._api_key_var is not None:
            self._api_key_var.set(draft.get("api_key", ""))
        if self._key_hint_lbl is not None:
            hint = "" if spec.requires_api_key else t("llm_key_optional_hint", self._lang)
            self._key_hint_lbl.configure(text=hint)

    def _on_provider_selected(self, _event=None) -> None:
        if self._provider_display_var is None:
            return
        self._stash_current_provider_fields()
        chosen_name = self._provider_display_var.get()
        pid = self._provider_name_to_id.get(chosen_name, "custom")
        self._current_provider = pid
        self._load_provider_into_fields(pid)
        self._set_status("", self.TEXT2)

    def _on_mode_changed(self) -> None:
        mode = self._mode_var.get() if self._mode_var is not None else "rules_only"
        if self._local_frame is not None:
            self._local_frame.pack_forget()
        if self._cloud_frame is not None:
            self._cloud_frame.pack_forget()

        if mode == "slm" and self._local_frame is not None and self._status_lbl is not None:
            self._local_frame.pack(fill="x", before=self._status_lbl, pady=(0, 6))
        elif mode == "cloud" and self._cloud_frame is not None and self._status_lbl is not None:
            self._cloud_frame.pack(fill="x", before=self._status_lbl, pady=(0, 6))

        if self.window is not None:
            try:
                self.window.update_idletasks()
                ww = max(460, self.window.winfo_reqwidth())
                wh = self.window.winfo_reqheight()
                self.window.geometry(f"{ww}x{wh}")
            except Exception:
                pass

    def _toggle_key_visibility(self) -> None:
        self._show_key = not self._show_key
        if self._key_entry is not None:
            self._key_entry.configure(show="" if self._show_key else "*")
        if self._toggle_key_btn is not None:
            self._toggle_key_btn.configure(
                text=t("llm_hide_key", self._lang) if self._show_key else t("llm_show_key", self._lang)
            )

    def _set_status(self, message: str, color: str) -> None:
        if self._status_lbl is not None:
            try:
                self._status_lbl.configure(text=message, fg=color)
            except Exception:
                pass

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = tk.DISABLED if busy else tk.NORMAL
        for btn in (self._test_btn, self._save_btn):
            if btn is not None:
                try:
                    btn.configure(state=state)
                except Exception:
                    pass

    def _on_test_clicked(self) -> None:
        if self._busy:
            return
        self._stash_current_provider_fields()
        draft = self._providers_draft[self._current_provider]
        pid = self._current_provider
        self._set_busy(True)
        self._set_status(t("llm_testing", self._lang), self.AMBER)

        def _worker() -> None:
            backend = create_cloud_backend(
                pid,
                api_key=draft["api_key"],
                model=draft["model"],
                base_url=draft["base_url"],
            )
            ok, msg = backend.test_connection(timeout_sec=10.0)

            def _finish() -> None:
                if not self.is_visible:
                    return
                self._set_busy(False)
                self._set_status(msg, self.GREEN if ok else self.RED)

            try:
                self.master.after(0, _finish)
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True, name="dicto-cloud-test").start()

    def build_post_processor_patch(self) -> dict[str, Any]:
        """Собирает обновлённую секцию post_processor из текущего состояния формы."""
        self._stash_current_provider_fields()
        mode = self._mode_var.get() if self._mode_var is not None else "rules_only"
        pp = copy.deepcopy(self._pp_cfg)
        pp["mode"] = mode
        pp["enabled"] = mode in ("slm", "cloud")

        if self._local_model_var is not None:
            chosen_local = self._local_model_var.get()
            pp["model"] = chosen_local
            for m_id, _lbl, m_path in LOCAL_MODELS:
                if m_id == chosen_local:
                    pp["model_path"] = m_path
                    break

        cloud_cfg = pp.setdefault("cloud", {})
        cloud_cfg["provider"] = self._current_provider
        cloud_cfg["providers"] = copy.deepcopy(self._providers_draft)
        return pp

    def _on_save_clicked(self) -> None:
        if self._busy:
            return
        patch = self.build_post_processor_patch()
        self._set_busy(True)
        self._set_status(t("llm_saving", self._lang), self.AMBER)

        def _on_done(ok: bool, msg: str) -> None:
            def _ui_finish() -> None:
                if not self.is_visible:
                    return
                self._set_busy(False)
                if ok:
                    self.close()
                else:
                    self._set_status(msg, self.RED)

            try:
                self.master.after(0, _ui_finish)
            except Exception:
                pass

        self._on_apply(patch, _on_done)
