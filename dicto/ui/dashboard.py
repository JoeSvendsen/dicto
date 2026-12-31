"""Полноценный оптический Liquid Glass Dashboard Dicto AI v2.0 с локализацией EN / RU / ES."""

from __future__ import annotations

from datetime import datetime
import logging
import threading
import time
import tkinter as tk
from typing import Any, Callable, Optional

from PIL import Image, ImageTk

from dicto.constants import APP_NAME
from dicto.i18n import SUPPORTED_UI_LANGUAGES, t
from dicto.platform import CaptureStatus, PlatformAdapter, Rect, ScreenCapturer
from dicto.ui.liquid_glass import (
    GlassSessionRenderer,
    build_cards_overlay,
    capture_screen_region,
    render_liquid_glass_panel,
)

logger = logging.getLogger("dicto.ui.dashboard")

ACTIVE_INTERVAL_SEC = 1.0 / 60.0
BITBLT_IDLE_MAX_INTERVAL_SEC = 0.25
UI_POLL_INTERVAL_MS = 16
FIRST_FRAME_TIMEOUT_SEC = 0.10
WORKER_JOIN_TIMEOUT_SEC = 0.05


class _LiveGlassWorker(threading.Thread):
    """Фоновый поток захвата экрана и рендера Liquid Glass (без обращений к Tk API)."""

    def __init__(
        self,
        *,
        capturer_factory: Callable[[], Optional[ScreenCapturer]],
        active_interval_s: float = ACTIVE_INTERVAL_SEC,
        max_idle_interval_s: float = BITBLT_IDLE_MAX_INTERVAL_SEC,
    ) -> None:
        super().__init__(name="dicto-live-glass", daemon=True)
        self._capturer_factory = capturer_factory
        self._active_interval_s = max(0.004, float(active_interval_s))
        self._max_idle_interval_s = max(self._active_interval_s, float(max_idle_interval_s))

        self._lock = threading.Lock()
        self._wake_event = threading.Event()
        self._stop_event = threading.Event()

        self._target: Optional[tuple[int, int, int, int]] = None
        self._session_gen: int = 0
        self._renderer: Optional[Any] = None
        self._rect_seq: int = 0
        self._force_pending_seq: Optional[int] = None
        self._mailbox: Optional[tuple[int, Image.Image]] = None
        self._session_ready: threading.Event = threading.Event()
        self._backoff_s: float = self._active_interval_s
        self.unavailable: bool = False

    @property
    def current_backoff_s(self) -> float:
        with self._lock:
            return self._backoff_s

    def configure_session(
        self,
        session_gen: int,
        renderer: Any,
        x: int,
        y: int,
        w: int,
        h: int,
        *,
        force: bool = True,
    ) -> threading.Event:
        """Атомарно переключает воркер на новую сессию окна (сброс mailbox, новый ready Event)."""
        ready = threading.Event()
        with self._lock:
            self._session_gen = int(session_gen)
            self._renderer = renderer
            self._target = (int(x), int(y), int(w), int(h))
            self._mailbox = None
            self._rect_seq += 1
            self._force_pending_seq = self._rect_seq if force else None
            self._backoff_s = self._active_interval_s
            self._session_ready = ready
            if self.unavailable or self._stop_event.is_set():
                ready.set()
        self._wake_event.set()
        return ready

    def update_rect(self, x: int, y: int, w: int, h: int, *, force: bool = True) -> None:
        """Обновляет координаты области захвата (например, при перетаскивании) и будит воркер."""
        with self._lock:
            self._target = (int(x), int(y), int(w), int(h))
            self._rect_seq += 1
            if force:
                self._force_pending_seq = self._rect_seq
            self._backoff_s = self._active_interval_s
        self._wake_event.set()

    def pop_frame(self) -> Optional[tuple[int, Image.Image]]:
        """Забирает последний готовый кадр (session_gen, Image) из одноместного mailbox."""
        with self._lock:
            item = self._mailbox
            self._mailbox = None
            return item

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            self._session_ready.set()
        self._wake_event.set()

    def run(self) -> None:
        capturer: Optional[ScreenCapturer] = None
        try:
            try:
                capturer = self._capturer_factory()
            except Exception as exc:
                logger.warning("Не удалось создать захватчик экрана: %s", exc)
                capturer = None

            if capturer is None:
                with self._lock:
                    self.unavailable = True
                    self._session_ready.set()
                return

            while not self._stop_event.is_set():
                tick_start = time.monotonic()
                with self._lock:
                    # Очищаем wake_event до чтения состояния, чтобы не потерять параллельное пробуждение
                    self._wake_event.clear()
                    target = self._target
                    renderer = self._renderer
                    session_gen = self._session_gen
                    seq = self._rect_seq
                    force = self._force_pending_seq == seq
                    if force:
                        self._force_pending_seq = None
                    ready_evt = self._session_ready
                    interval_s = self._backoff_s

                if target is None or renderer is None:
                    self._wake_event.wait(timeout=self._max_idle_interval_s)
                    continue

                x, y, w, h = target
                try:
                    res = capturer.grab(x, y, w, h, force=force)
                except Exception as exc:
                    logger.debug("Ошибка захвата кадра в _LiveGlassWorker: %s", exc)
                    res = None

                if self._stop_event.is_set():
                    break

                backend = getattr(capturer, "active_backend", "bitblt")
                if res is not None and res.status == CaptureStatus.FRAME and res.frame is not None:
                    try:
                        img = renderer.render_frame(res.frame)
                    except Exception as exc:
                        logger.debug("Ошибка рендера кадра в _LiveGlassWorker: %s", exc)
                        img = None
                    if img is not None:
                        with self._lock:
                            if session_gen == self._session_gen:
                                self._mailbox = (session_gen, img)
                            self._backoff_s = self._active_interval_s
                        ready_evt.set()
                        next_interval_s = self._active_interval_s
                    else:
                        next_interval_s = interval_s
                elif res is not None and res.status == CaptureStatus.UNCHANGED:
                    # 0 пересчётов и 0 обновлений mailbox
                    if backend == "bitblt":
                        next_interval_s = min(interval_s * 2.0, self._max_idle_interval_s)
                    else:
                        next_interval_s = self._active_interval_s
                    with self._lock:
                        if self._rect_seq == seq:
                            self._backoff_s = next_interval_s
                else:
                    # ERROR: 0 пересчётов, не подменяем градиентом
                    next_interval_s = min(interval_s * 2.0, self._max_idle_interval_s)
                    with self._lock:
                        if self._rect_seq == seq:
                            self._backoff_s = next_interval_s

                with self._lock:
                    has_newer_rect = self._rect_seq != seq
                    # При новом rect сохраняем минимальный pacing (~60 Гц) для коалесцирования drag,
                    # но не ждём длинный idle backoff.
                    wait_target = self._active_interval_s if has_newer_rect else self._backoff_s

                if not self._stop_event.is_set():
                    elapsed = time.monotonic() - tick_start
                    sleep_s = max(0.0, wait_target - elapsed)
                    if sleep_s > 0.0:
                        if has_newer_rect:
                            self._stop_event.wait(timeout=sleep_s)
                        else:
                            self._wake_event.wait(timeout=sleep_s)
        finally:
            if capturer is not None:
                try:
                    capturer.close()
                except Exception as exc:
                    logger.debug("Ошибка закрытия захватчика экрана: %s", exc)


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
    lang: str = "en",
) -> dict[str, Any]:
    """Формирует цвета, текст статуса и параметры кнопки переключения ASR."""
    green = "#34d399"
    cyan = "#38bdf8"
    amber = "#fbbf24"
    muted = "#94a3b8"

    if is_switching:
        return {
            "dot_color": amber,
            "status_text": t("status_switching", lang),
            "asr_text": t("asr_switching", lang),
            "asr_fg": amber,
            "asr_rgba": (35, 30, 18, 130),
            "asr_outline": (251, 191, 36, 90),
            "asr_target": None,
        }
    if active_engine == "tinyasr":
        return {
            "dot_color": green,
            "status_text": t("status_ready_tinyasr", lang),
            "asr_text": "● TinyASR (⇄ Whisper)",
            "asr_fg": green,
            "asr_rgba": (16, 48, 34, 145),
            "asr_outline": (52, 211, 153, 110),
            "asr_target": "whisper",
        }
    if active_engine == "whisper":
        return {
            "dot_color": cyan,
            "status_text": t("status_ready_whisper", lang),
            "asr_text": "● Whisper (⇄ TinyASR)",
            "asr_fg": cyan,
            "asr_rgba": (12, 42, 66, 145),
            "asr_outline": (56, 189, 248, 110),
            "asr_target": "tinyasr",
        }
    return {
        "dot_color": muted,
        "status_text": t("status_loading", lang),
        "asr_text": t("asr_loading", lang),
        "asr_fg": muted,
        "asr_rgba": (24, 28, 48, 130),
        "asr_outline": (148, 163, 184, 70),
        "asr_target": None,
    }


class DashboardWindow:
    """Оптическая Liquid Glass панель управления Dicto AI с преломлением фона и i18n."""

    WIDTH = 420
    PAD_X = 18
    RADIUS = 20
    KEY_COLOR_RGB = (1, 1, 1)
    KEY_COLOR_HEX = "#010101"

    ACCENT = "#38bdf8"
    GREEN = "#34d399"
    AMBER = "#fbbf24"
    PURPLE = "#c084fc"
    TEXT = "#f8fafc"
    TEXT2 = "#cbd5e1"
    TEXT3 = "#94a3b8"
    ENTRY_BG = "#101628"
    ENTRY_BORDER = "#334155"

    ANIM_STEPS = 7
    ANIM_INTERVAL_MS = 16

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
        on_open_llm_settings: Optional[Callable[[], None]] = None,
        on_restart: Optional[Callable[[], None]] = None,
        get_vocabulary_count: Optional[Callable[[], int]] = None,
        on_add_vocabulary_term: Optional[Callable[[str], int]] = None,
        get_ui_language: Optional[Callable[[], str]] = None,
        on_select_ui_language: Optional[Callable[[str], None]] = None,
        get_live_glass: Optional[Callable[[], bool]] = None,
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
        self._on_open_llm_settings = on_open_llm_settings
        self._on_restart = on_restart
        self._get_vocabulary_count = get_vocabulary_count
        self._on_add_vocabulary_term = on_add_vocabulary_term
        self._get_ui_language = get_ui_language
        self._on_select_ui_language = on_select_ui_language
        self._get_live_glass = get_live_glass

        self.window: Optional[tk.Toplevel] = None
        self._anim_after_id: Optional[str] = None
        self._live_after_id: Optional[str] = None
        self._allow_blur_close: bool = False
        self._closed_at: float = 0.0
        self._bg_photo: Optional[ImageTk.PhotoImage] = None
        self._bg_item_id: Optional[int] = None
        self._canvas: Optional[tk.Canvas] = None
        self._card_specs: list[tuple[tuple[int, int, int, int], int, tuple[int, int, int, int], tuple[int, int, int, int]]] = []
        self._cards_overlay: Optional[tuple[Any, Any]] = None
        self._glass_renderer: Optional[GlassSessionRenderer] = None
        self._last_shot_sig: Optional[bytes] = None
        self._win_w: int = self.WIDTH
        self._win_h: int = 560
        self._session_gen: int = 0
        self._session_live_glass: bool = False
        self._worker: Optional[_LiveGlassWorker] = None
        self._worker_dead_warned: bool = False

    @property
    def is_visible(self) -> bool:
        if self.window is None:
            return False
        try:
            return bool(self.window.winfo_exists())
        except Exception:
            return False

    def _lang(self) -> str:
        if self._get_ui_language is not None:
            val = self._get_ui_language()
            if val in SUPPORTED_UI_LANGUAGES:
                return val
        return "en"

    def toggle(self) -> None:
        if self.is_visible:
            self.close()
        else:
            if (time.monotonic() - self._closed_at) < 0.25:
                return
            self.show()

    def _stop_worker(self) -> None:
        worker = self._worker
        self._worker = None
        if worker is not None:
            worker.stop()
            try:
                worker.join(timeout=WORKER_JOIN_TIMEOUT_SEC)
            except Exception:
                pass

    def close(self, *, keep_worker: bool = False) -> None:
        self._allow_blur_close = False
        self._session_gen += 1
        for attr in ("_anim_after_id", "_live_after_id"):
            aid = getattr(self, attr, None)
            if aid is not None:
                try:
                    self.master.after_cancel(aid)
                except Exception:
                    pass
                setattr(self, attr, None)
        if not keep_worker:
            self._stop_worker()
            self._session_live_glass = False
        if self.window is not None:
            self._closed_at = time.monotonic()
            try:
                self.window.destroy()
            except Exception:
                pass
            self.window = None
        self._canvas = None
        self._bg_photo = None
        self._bg_item_id = None
        self._last_shot_sig = None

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
        self.close(keep_worker=self._session_live_glass)
        self._closed_at = 0.0
        self.show()

    def _is_live_glass_enabled(self) -> bool:
        if self._get_live_glass is not None:
            return bool(self._get_live_glass())
        return True

    def _get_dpi_scale(self) -> float:
        """Возвращает коэффициент HiDPI масштабирования окна (1.0 при 96 DPI, 2.0 при 192 DPI / 4K)."""
        try:
            tk_scaling = float(self.master.tk.call("tk", "scaling"))
            if tk_scaling > 0.0:
                return max(1.0, min(2.5, tk_scaling / (96.0 / 72.0)))
        except Exception:
            pass
        return 1.0

    def _build_session_renderer(self, w: int, h: int, *, dpi_scale: float = 1.0) -> GlassSessionRenderer:
        return GlassSessionRenderer(
            w,
            h,
            radius=max(1, int(round(self.RADIUS * dpi_scale))),
            blur_radius=15.0 * dpi_scale,
            rim_width=26.0 * dpi_scale,
            refraction_px=14.0 * dpi_scale,
            chroma_px=2.5 * dpi_scale,
            tint_rgb=(12, 16, 30),
            tint_alpha=0.55,
            outer_bg_rgb=self.KEY_COLOR_RGB,
            cards_overlay=self._cards_overlay,
        )

    def _render_backdrop_for_rect(
        self,
        x: int,
        y: int,
        w: int,
        h: int,
        *,
        skip_if_unchanged: bool = False,
    ) -> Optional[ImageTk.PhotoImage]:
        shot = capture_screen_region(x, y, w, h)
        if skip_if_unchanged and shot is not None:
            sig = shot.resize((32, 32)).tobytes()
            if sig == self._last_shot_sig:
                return None
            self._last_shot_sig = sig
        elif shot is not None:
            self._last_shot_sig = shot.resize((32, 32)).tobytes()

        if self._glass_renderer is not None and (self._glass_renderer.width, self._glass_renderer.height) == (w, h):
            img = self._glass_renderer.render_image(shot)
        else:
            img = render_liquid_glass_panel(
                shot,
                w,
                h,
                radius=self.RADIUS,
                blur_radius=15.0,
                rim_width=26.0,
                refraction_px=14.0,
                chroma_px=2.5,
                tint_rgb=(12, 16, 30),
                tint_alpha=0.55,
                outer_bg_rgb=self.KEY_COLOR_RGB,
                cards_overlay=self._cards_overlay,
            )
        return ImageTk.PhotoImage(img)

    def _apply_pending_worker_frame(self, win: tk.Toplevel) -> bool:
        worker = self._worker
        if worker is None or self.window is not win or self._bg_photo is None:
            return False
        item = worker.pop_frame()
        if item is None:
            return False
        gen, img = item
        if gen != self._session_gen or img.size != (self._win_w, self._win_h):
            return False
        self._bg_photo.paste(img)
        return True

    def _live_glass_tick(self, win: tk.Toplevel) -> None:
        if self.window is not win or not self._session_live_glass:
            self._live_after_id = None
            return
        try:
            if not win.winfo_exists():
                self._live_after_id = None
                return
            worker = self._worker
            if worker is None or not worker.is_alive():
                if self._session_live_glass and not self._worker_dead_warned:
                    self._worker_dead_warned = True
                    logger.warning("Фоновый поток живого стекла остановлен — завершаю цикл обновления UI")
                self._live_after_id = None
                return
            self._apply_pending_worker_frame(win)
            self._live_after_id = self.master.after(UI_POLL_INTERVAL_MS, self._live_glass_tick, win)
        except Exception:
            self._live_after_id = None

    def _refresh_backdrop_at_current_pos(self) -> None:
        win = self.window
        cv = self._canvas
        if win is None or cv is None or self._bg_item_id is None:
            return
        try:
            if not win.winfo_exists():
                return
            nx, ny = win.winfo_x(), win.winfo_y()
            if self._session_live_glass and self._worker is not None and self._worker.is_alive():
                self._worker.update_rect(nx, ny, self._win_w, self._win_h, force=True)
                return
            prev_blur = self._allow_blur_close
            self._allow_blur_close = False
            win.withdraw()
            win.update_idletasks()
            photo = self._render_backdrop_for_rect(nx, ny, self._win_w, self._win_h, skip_if_unchanged=False)
            if photo is not None:
                self._bg_photo = photo
                cv.itemconfigure(self._bg_item_id, image=photo)
            win.deiconify()
            win.focus_force()
            self._allow_blur_close = prev_blur
        except Exception:
            pass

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

        t_norm = step / self.ANIM_STEPS
        ease = 1.0 - (1.0 - t_norm) ** 3
        y = int(y_start + (y_end - y_start) * ease)
        alpha = min(1.0, ease * 1.25)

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
            if self._session_live_glass and self._worker is not None and self._worker.is_alive():
                self._apply_pending_worker_frame(win)
                self._live_after_id = self.master.after(UI_POLL_INTERVAL_MS, self._live_glass_tick, win)

    def show(self) -> None:
        if self.is_visible:
            return

        lang = self._lang()
        logs = (self._get_recent_logs() if self._get_recent_logs is not None else [])[-10:]
        has_vocab = self._on_add_vocabulary_term is not None
        has_restart = self._on_restart is not None

        # Масштабируем всю геометрию Canvas синхронно с DPI-масштабом шрифтов Tkinter
        # (на 96 DPI s=1.0 -> 420px; на 4K 200% DPI s=2.0 -> 840px, шрифты не наезжают друг на друга).
        s = self._get_dpi_scale()

        def px(val: float) -> int:
            return int(round(val * s))

        # Расчёт высоты панели заранее (чтобы точно захватить фон под финальной позицией)
        w = px(self.WIDTH)
        pad = px(self.PAD_X)
        inner_w = w - pad * 2
        row_h = px(22)
        history_block_h = max(px(24), len(logs) * row_h) if logs else px(24)

        y_cursor = px(18)
        y_header = y_cursor
        y_cursor += px(30)
        y_status = y_cursor
        y_cursor += px(24)
        modes_box = (pad, y_cursor, w - pad, y_cursor + px(74))
        y_cursor += px(84)
        y_stats = y_cursor
        y_cursor += px(22)
        y_div1 = y_cursor
        y_cursor += px(10)
        y_hist_hdr = y_cursor
        y_cursor += px(20)
        y_hist_start = y_cursor
        y_cursor += history_block_h + px(10)
        y_div2 = y_cursor
        y_cursor += px(10)
        y_eng_hdr = y_cursor
        y_cursor += px(18)
        y_eng_btns = y_cursor
        eng_btn_h = px(28)
        y_cursor += eng_btn_h + px(12)

        y_vocab_hdr = y_cursor
        y_vocab_row = y_cursor + px(18)
        if has_vocab:
            y_cursor += px(58)

        y_actions = y_cursor
        act_btn_h = px(28)
        h = y_actions + act_btn_h + px(18)

        self._win_w = w
        self._win_h = h

        # Вычисляем финальные координаты над треем ДО захвата фона
        screen_w = self.master.winfo_screenwidth()
        screen_h = self.master.winfo_screenheight()
        work_area = None
        if self._platform is not None:
            try:
                work_area = self._platform.get_cursor_context().work_area
            except Exception:
                work_area = None
        x, y_end, y_start = compute_dashboard_geometry(w, h, screen_w, screen_h, work_area=work_area)

        # Собираем спецификации полупрозрачных стеклянных карточек и кнопок
        active = self._get_active_engine()
        switching = bool(self._is_switching_engine()) if self._is_switching_engine else False
        eng_ui = _build_engine_ui_state(active, switching, lang=lang)

        slm_info = self._get_slm_info() if self._get_slm_info is not None else {"enabled": False, "mode": "rules_only", "model": "rules_only"}
        slm_mode = str(slm_info.get("mode", "slm" if slm_info.get("enabled") else "rules_only")).lower()
        slm_enabled = bool(slm_info.get("enabled", False))
        slm_model = str(slm_info.get("model", "qwen2.5-1.5b"))
        if slm_mode == "cloud" and slm_enabled:
            prov_label = str(slm_info.get("provider_name") or slm_info.get("provider") or "Cloud").split("(")[0].strip()
            short_model = slm_model.split("/")[-1]
            raw_lbl = f"☁ {prov_label} • {short_model}"
            slm_text = raw_lbl if len(raw_lbl) <= 24 else (raw_lbl[:23] + "…")
            slm_fg = self.ACCENT
            slm_rgba = (12, 42, 66, 145)
            slm_outline = (56, 189, 248, 110)
            can_click_slm = self._on_open_llm_settings is not None or self._on_toggle_slm is not None
        elif slm_enabled:
            is_15b = "1.5b" in slm_model.lower()
            slm_text = "● Qwen 2.5-1.5B" if is_15b else "● Qwen 2.5-0.5B"
            if self._on_open_llm_settings is None:
                slm_text = "● Qwen 2.5-1.5B (⇄ 0.5B)" if is_15b else "● Qwen 2.5-0.5B (⇄ 1.5B)"
            slm_fg = self.PURPLE
            slm_rgba = (44, 24, 72, 145)
            slm_outline = (192, 132, 252, 105)
            can_click_slm = self._on_open_llm_settings is not None or self._on_toggle_slm is not None
        else:
            slm_text = t("slm_disabled", lang)
            slm_fg = self.TEXT3
            slm_rgba = (22, 26, 44, 125)
            slm_outline = (148, 163, 184, 55)
            can_click_slm = self._on_open_llm_settings is not None

        gap_eng = px(8)
        half_w = (inner_w - gap_eng) // 2
        asr_box = (pad, y_eng_btns, pad + half_w, y_eng_btns + eng_btn_h)
        slm_box = (pad + half_w + gap_eng, y_eng_btns, w - pad, y_eng_btns + eng_btn_h)

        # Нижние кнопки действий
        action_specs: list[tuple[str, Callable[[], None], tuple[int, int, int, int], tuple[int, int, int, int]]] = []
        calm_on = bool(self._get_calm_mode())

        def toggle_calm_and_refresh() -> None:
            self._on_toggle_calm()
            self._reopen()

        if calm_on:
            action_specs.append((t("btn_calm_on", lang), toggle_calm_and_refresh, (16, 52, 36, 150), (52, 211, 153, 105)))
        else:
            action_specs.append((t("btn_calm_off", lang), toggle_calm_and_refresh, (22, 28, 48, 135), (255, 255, 255, 42)))
        action_specs.append((t("btn_logs", lang), self._on_open_logs, (22, 28, 48, 135), (255, 255, 255, 42)))
        if has_restart and self._on_restart is not None:
            action_specs.append((t("btn_restart", lang), self._on_restart, (22, 28, 48, 135), (255, 255, 255, 42)))
        action_specs.append((t("btn_quit", lang), self._on_quit, (48, 20, 28, 140), (248, 113, 113, 85)))

        n_act = len(action_specs)
        gap_act = px(6)
        act_w = (inner_w - gap_act * (n_act - 1)) // n_act
        action_boxes: list[tuple[int, int, int, int]] = []
        for idx in range(n_act):
            bx1 = pad + idx * (act_w + gap_act)
            bx2 = (w - pad) if idx == n_act - 1 else (bx1 + act_w)
            action_boxes.append((bx1, y_actions, bx2, y_actions + act_btn_h))

        # Карточка кнопки "+ В словарь"
        vocab_btn_w = px(88)
        vocab_btn_box = (w - pad - vocab_btn_w, y_vocab_row, w - pad, y_vocab_row + px(26))

        # Сохраняем все стеклянные подложки для рендерера
        self._card_specs = [
            (modes_box, px(11), (10, 15, 30, 112), (255, 255, 255, 38)),
            (asr_box, px(8), eng_ui["asr_rgba"], eng_ui["asr_outline"]),
            (slm_box, px(8), slm_rgba, slm_outline),
        ]
        if has_vocab:
            self._card_specs.append((vocab_btn_box, px(8), (12, 44, 68, 150), (56, 189, 248, 115)))
        for idx, b in enumerate(action_boxes):
            self._card_specs.append((b, px(8), action_specs[idx][2], action_specs[idx][3]))

        # Предрендерим все стеклянные подложки в один RGBA-слой и запекаем рендерер на сессию
        self._cards_overlay = build_cards_overlay(w, h, self._card_specs)
        self._glass_renderer = self._build_session_renderer(w, h, dpi_scale=s)
        self._last_shot_sig = None
        self._session_gen += 1
        self._worker_dead_warned = False

        want_live = self._is_live_glass_enabled() and self._platform is not None
        self._session_live_glass = False
        has_real_frame = False
        photo: Optional[ImageTk.PhotoImage] = None

        if want_live and self._platform is not None:
            worker = self._worker
            if worker is None or not worker.is_alive() or worker.unavailable:
                self._stop_worker()
                worker = _LiveGlassWorker(capturer_factory=self._platform.create_screen_capturer)
                self._worker = worker
                worker.start()

            ready_evt = worker.configure_session(
                self._session_gen,
                self._glass_renderer,
                x,
                y_end,
                w,
                h,
                force=True,
            )
            ready_evt.wait(timeout=FIRST_FRAME_TIMEOUT_SEC)

            if worker.unavailable or not worker.is_alive():
                self._stop_worker()
                photo = self._render_backdrop_for_rect(x, y_end, w, h, skip_if_unchanged=False)
                has_real_frame = True
            else:
                self._session_live_glass = True
                first_item = worker.pop_frame()
                if first_item is not None and first_item[0] == self._session_gen and first_item[1].size == (w, h):
                    photo = ImageTk.PhotoImage(first_item[1])
                    has_real_frame = True
                else:
                    # Холодный старт системного захвата: мягкая подложка до готовности 1-го кадра
                    photo = ImageTk.PhotoImage(self._glass_renderer.render_image(None))
        else:
            self._stop_worker()
            photo = self._render_backdrop_for_rect(x, y_end, w, h, skip_if_unchanged=False)
            has_real_frame = True

        self._bg_photo = photo

        win = tk.Toplevel(self.master)
        win.title(f"{APP_NAME} AI Dashboard")
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.attributes("-alpha", 0.0)
        win.configure(bg=self.KEY_COLOR_HEX)
        try:
            win.attributes("-transparentcolor", self.KEY_COLOR_HEX)
        except Exception:
            pass
        win.protocol("WM_DELETE_WINDOW", self.close)
        self.window = win

        cv = tk.Canvas(win, width=w, height=h, bg=self.KEY_COLOR_HEX, highlightthickness=0, bd=0)
        cv.pack(fill="both", expand=True)
        self._canvas = cv

        self._bg_item_id = cv.create_image(0, 0, anchor="nw", image=photo)

        # -- Перетаскивание окна за верхнюю шапку --
        drag_state = {"active": False, "x": 0, "y": 0, "moved": False}

        def on_drag_start(event) -> None:
            drag_state["active"] = True
            drag_state["moved"] = False
            drag_state["x"] = event.x_root - win.winfo_x()
            drag_state["y"] = event.y_root - win.winfo_y()

        def on_drag_motion(event) -> None:
            if not drag_state["active"]:
                return
            drag_state["moved"] = True
            nx = event.x_root - drag_state["x"]
            ny = event.y_root - drag_state["y"]
            win.geometry(f"+{nx}+{ny}")
            if self._session_live_glass and self._worker is not None and self._worker.is_alive():
                self._worker.update_rect(nx, ny, self._win_w, self._win_h, force=True)

        def on_drag_end(_event) -> None:
            was_moved = drag_state["moved"]
            drag_state["active"] = False
            drag_state["moved"] = False
            if was_moved:
                self._refresh_backdrop_at_current_pos()

        drag_zone = cv.create_rectangle(0, 0, w - px(130), px(48), fill="", outline="")
        cv.tag_bind(drag_zone, "<Button-1>", on_drag_start)
        cv.tag_bind(drag_zone, "<B1-Motion>", on_drag_motion)
        cv.tag_bind(drag_zone, "<ButtonRelease-1>", on_drag_end)

        # -- Шапка: Dicto + ✦ AI v2.0 --
        t_brand = cv.create_text(pad, y_header + px(12), text=APP_NAME, anchor="w", fill=self.TEXT, font=("Segoe UI", 14, "bold"))
        cv.tag_bind(t_brand, "<Button-1>", on_drag_start)
        cv.tag_bind(t_brand, "<B1-Motion>", on_drag_motion)
        cv.tag_bind(t_brand, "<ButtonRelease-1>", on_drag_end)

        cv.create_text(pad + px(62), y_header + px(13), text="✦ AI v2.0", anchor="w", fill=self.ACCENT, font=("Segoe UI", 8, "bold"))

        # -- Переключатель языка EN | RU | ES в шапке --
        if self._on_select_ui_language is not None:
            lang_x = w - pad - px(92)
            for idx, code in enumerate(SUPPORTED_UI_LANGUAGES):
                is_curr = code == lang
                lx = lang_x + idx * px(24)
                tag_lang = f"lang_{code}"
                cv.create_text(
                    lx,
                    y_header + px(12),
                    text=code.upper(),
                    anchor="center",
                    fill=self.ACCENT if is_curr else self.TEXT3,
                    font=("Segoe UI", 8, "bold" if is_curr else "normal"),
                    tags=(tag_lang,),
                )

                def _make_lang_cb(c=code):
                    def _cb(_e) -> None:
                        if self._on_select_ui_language is not None and c != lang:
                            self._on_select_ui_language(c)
                            self._reopen()
                    return _cb

                cv.tag_bind(tag_lang, "<Button-1>", _make_lang_cb())
                cv.tag_bind(tag_lang, "<Enter>", lambda _e: cv.configure(cursor="hand2"))
                cv.tag_bind(tag_lang, "<Leave>", lambda _e: cv.configure(cursor=""))

        # -- Кнопка закрытия ✕ --
        close_id = cv.create_text(w - pad - px(4), y_header + px(12), text="\u2715", anchor="e", fill=self.TEXT3, font=("Segoe UI", 11))
        cv.tag_bind(close_id, "<Button-1>", lambda _e: self.close())
        cv.tag_bind(close_id, "<Enter>", lambda _e: (cv.itemconfigure(close_id, fill=self.ACCENT), cv.configure(cursor="hand2")))
        cv.tag_bind(close_id, "<Leave>", lambda _e: (cv.itemconfigure(close_id, fill=self.TEXT3), cv.configure(cursor="")))

        # -- Статус движка --
        cv.create_oval(pad, y_status + px(5), pad + px(8), y_status + px(13), fill=eng_ui["dot_color"], outline=eng_ui["dot_color"])
        cv.create_text(pad + px(15), y_status + px(9), text=eng_ui["status_text"], anchor="w", fill=self.TEXT2, font=("Segoe UI", 9, "bold"))

        # -- Режимы и хоткеи --
        mode_rows = [
            ("Ctrl+Alt+D", t("mode_dictation", lang), t("mode_dictation_desc", lang), self.GREEN),
            ("Ctrl+Alt+F", t("mode_voice_edit", lang), t("mode_voice_edit_desc", lang), self.PURPLE),
            ("Ctrl+Alt+T", t("mode_ai_lookup", lang), t("mode_ai_lookup_desc", lang), self.ACCENT),
        ]
        for idx, (hk, name, desc, color) in enumerate(mode_rows):
            ry = modes_box[1] + px(15) + idx * px(22)
            cv.create_text(pad + px(12), ry, text=hk, anchor="w", fill=color, font=("Consolas", 8, "bold"))
            cv.create_text(pad + px(98), ry, text=name, anchor="w", fill=self.TEXT, font=("Segoe UI", 8, "bold"))
            cv.create_text(pad + px(170), ry, text=f"• {desc}", anchor="w", fill=self.TEXT3, font=("Segoe UI", 8))

        # -- Статистика за сегодня --
        dict_count, edit_count, total_sec = self._get_stats() if self._get_stats is not None else (0, 0, 0.0)
        minutes = total_sec / 60.0
        sx = pad
        cv.create_text(sx, y_stats + px(8), text=t("today_label", lang), anchor="w", fill=self.TEXT3, font=("Segoe UI", 7, "bold"))
        cv.create_text(
            sx + px(56),
            y_stats + px(8),
            text=f"● {dict_count} {t('today_dictations', lang)}",
            anchor="w",
            fill=self.GREEN,
            font=("Segoe UI", 8, "bold"),
        )
        cv.create_text(
            sx + px(146),
            y_stats + px(8),
            text=f"● {edit_count} {t('today_ai_actions', lang)}",
            anchor="w",
            fill=self.PURPLE,
            font=("Segoe UI", 8, "bold"),
        )
        cv.create_text(
            w - pad,
            y_stats + px(8),
            text=f"● {minutes:.1f} {t('today_saved', lang)}",
            anchor="e",
            fill=self.AMBER,
            font=("Segoe UI", 8, "bold"),
        )

        # -- Разделитель 1 --
        cv.create_line(pad, y_div1 + px(4), w - pad, y_div1 + px(4), fill="#2a344c")

        # -- История --
        cv.create_text(pad, y_hist_hdr + px(8), text=t("history_title", lang), anchor="w", fill=self.TEXT3, font=("Segoe UI", 8, "bold"))
        cv.create_text(w - pad, y_hist_hdr + px(8), text=t("history_hint", lang), anchor="e", fill=self.TEXT3, font=("Segoe UI", 7))

        if logs:
            today_str = datetime.now().strftime("%Y-%m-%d")
            for idx, entry in enumerate(reversed(logs)):
                ry = y_hist_start + idx * row_h
                row_tag = f"hist_row_{idx}"
                hit_rect = cv.create_rectangle(pad - px(4), ry, w - pad + px(4), ry + row_h - 1, fill="", outline="", tags=(row_tag,))

                is_today = entry.get("date") == today_str
                time_s = str(entry.get("time", ""))
                date_s = str(entry.get("date", ""))
                time_disp = time_s[:5] if is_today else f"{date_s[5:]} {time_s[:5]}"
                cv.create_text(pad, ry + px(10), text=time_disp, anchor="w", fill=self.TEXT3, font=("Consolas", 8), tags=(row_tag,))

                etype = entry.get("type")
                text_x = pad + px(66 if is_today else 96)
                if etype == "lookup":
                    cv.create_text(text_x - px(24), ry + px(10), text="✦", anchor="w", fill=self.ACCENT, font=("Segoe UI", 8, "bold"), tags=(row_tag,))
                    preview = f"{entry.get('prompt', '')} → {entry.get('text', '')}" if entry.get("prompt") else str(entry.get("text", ""))
                elif etype == "edit":
                    cv.create_text(text_x - px(24), ry + px(10), text="✦", anchor="w", fill=self.PURPLE, font=("Segoe UI", 8, "bold"), tags=(row_tag,))
                    preview = f"«{entry.get('prompt', '')}» → {entry.get('text', '')}" if entry.get("prompt") else str(entry.get("text", ""))
                else:
                    dur_val = float(entry.get("duration", 0) or 0)
                    if dur_val > 0:
                        cv.create_text(text_x - px(6), ry + px(10), text=f"{dur_val:.0f}s", anchor="e", fill="#fb923c", font=("Consolas", 8), tags=(row_tag,))
                    preview = str(entry.get("text", ""))

                max_chars = 40 if is_today else 33
                if len(preview) > max_chars:
                    preview = preview[:max_chars] + "\u2026"
                txt_id = cv.create_text(text_x, ry + px(10), text=preview, anchor="w", fill=self.TEXT2, font=("Segoe UI", 8), tags=(row_tag,))

                full_text = str(entry.get("text", ""))

                def _make_copy_cb(txt=full_text, tid=txt_id, rect=hit_rect):
                    def _cb(_e) -> None:
                        self._copy_text(txt)
                        try:
                            cv.itemconfigure(tid, fill=self.GREEN)
                            cv.itemconfigure(rect, outline=self.GREEN)
                            win.after(
                                350,
                                lambda: (
                                    cv.itemconfigure(tid, fill=self.TEXT2),
                                    cv.itemconfigure(rect, outline=""),
                                )
                                if win.winfo_exists()
                                else None,
                            )
                        except Exception:
                            pass
                    return _cb

                cv.tag_bind(row_tag, "<Button-1>", _make_copy_cb())
                cv.tag_bind(row_tag, "<Enter>", lambda _e, tid=txt_id: (cv.itemconfigure(tid, fill=self.TEXT), cv.configure(cursor="hand2")))
                cv.tag_bind(row_tag, "<Leave>", lambda _e, tid=txt_id: (cv.itemconfigure(tid, fill=self.TEXT2), cv.configure(cursor="")))
        else:
            cv.create_text(pad, y_hist_start + px(10), text=t("history_empty", lang), anchor="w", fill=self.TEXT3, font=("Segoe UI", 8))

        # -- Разделитель 2 --
        cv.create_line(pad, y_div2 + px(4), w - pad, y_div2 + px(4), fill="#2a344c")

        # -- Движки (STT & SLM) --
        cv.create_text(pad, y_eng_hdr + px(6), text=t("engines_title", lang), anchor="w", fill=self.TEXT3, font=("Segoe UI", 8, "bold"))

        def _bind_canvas_button(
            box: tuple[int, int, int, int],
            label: str,
            fg: str,
            command: Optional[Callable[[], None]],
            tag: str,
        ) -> None:
            cx = (box[0] + box[2]) // 2
            cy = (box[1] + box[3]) // 2
            cv.create_rectangle(box[0], box[1], box[2], box[3], fill="", outline="", tags=(tag,))
            tid = cv.create_text(cx, cy, text=label, anchor="center", fill=fg, font=("Segoe UI", 8, "bold"), tags=(tag,))
            if command is not None:
                cv.tag_bind(tag, "<Button-1>", lambda _e: command())
                cv.tag_bind(tag, "<Enter>", lambda _e, i=tid: (cv.itemconfigure(i, fill="#ffffff"), cv.configure(cursor="hand2")))
                cv.tag_bind(tag, "<Leave>", lambda _e, i=tid, c=fg: (cv.itemconfigure(i, fill=c), cv.configure(cursor="")))

        asr_cmd = (lambda tgt=eng_ui["asr_target"]: (self._on_select_engine(tgt), self.close())) if eng_ui["asr_target"] else None
        if self._on_open_llm_settings is not None and can_click_slm:
            slm_cmd: Optional[Callable[[], None]] = lambda: (self.close(), self._on_open_llm_settings())
        elif can_click_slm and self._on_toggle_slm is not None:
            slm_cmd = self._on_toggle_slm
        else:
            slm_cmd = None
        _bind_canvas_button(asr_box, eng_ui["asr_text"], eng_ui["asr_fg"], asr_cmd, "btn_asr")
        _bind_canvas_button(slm_box, slm_text, slm_fg, slm_cmd, "btn_slm")

        # -- Личный словарь --
        if has_vocab and self._on_add_vocabulary_term is not None:
            vocab_cnt = int(self._get_vocabulary_count()) if self._get_vocabulary_count is not None else 0
            vocab_title_id = cv.create_text(
                pad,
                y_vocab_hdr + px(6),
                text=t("vocab_title", lang, count=vocab_cnt),
                anchor="w",
                fill=self.TEXT3,
                font=("Segoe UI", 8, "bold"),
            )
            vocab_status_id = cv.create_text(
                w - pad,
                y_vocab_hdr + px(6),
                text=t("vocab_hint", lang),
                anchor="e",
                fill=self.TEXT3,
                font=("Segoe UI", 7),
            )

            entry_w = inner_w - vocab_btn_w - px(8)
            vocab_entry = tk.Entry(
                win,
                font=("Segoe UI", 9),
                bg=self.ENTRY_BG,
                fg=self.TEXT,
                insertbackground=self.ACCENT,
                relief=tk.FLAT,
                highlightthickness=1,
                highlightbackground=self.ENTRY_BORDER,
                highlightcolor=self.ACCENT,
            )
            cv.create_window(pad, y_vocab_row, anchor="nw", width=entry_w, height=px(26), window=vocab_entry)

            def _submit_vocab(_e=None) -> None:
                raw = vocab_entry.get().strip()
                if not raw or self._on_add_vocabulary_term is None:
                    return
                added = self._on_add_vocabulary_term(raw)
                vocab_entry.delete(0, tk.END)
                new_cnt = int(self._get_vocabulary_count()) if self._get_vocabulary_count is not None else vocab_cnt
                cv.itemconfigure(vocab_title_id, text=t("vocab_title", lang, count=new_cnt))
                if added > 0:
                    cv.itemconfigure(vocab_status_id, text=t("vocab_added", lang, count=added), fill=self.GREEN)
                else:
                    cv.itemconfigure(vocab_status_id, text=t("vocab_exists", lang), fill=self.AMBER)
                try:
                    win.after(
                        1500,
                        lambda: cv.itemconfigure(vocab_status_id, text=t("vocab_hint", lang), fill=self.TEXT3)
                        if win.winfo_exists()
                        else None,
                    )
                except Exception:
                    pass

            vocab_entry.bind("<Return>", _submit_vocab)
            _bind_canvas_button(vocab_btn_box, t("vocab_add_btn", lang), self.ACCENT, _submit_vocab, "btn_vocab_add")

        # -- Нижние кнопки действий --
        for idx, (lbl, cmd, _fill, _out) in enumerate(action_specs):
            fg_col = self.GREEN if (idx == 0 and calm_on) else self.TEXT
            _bind_canvas_button(action_boxes[idx], lbl, fg_col, cmd, f"btn_action_{idx}")

        # -- Позиционирование и плавная анимация --
        win.geometry(f"{w}x{h}+{x}+{y_start}")
        win.update_idletasks()
        if self._platform is not None and self._session_live_glass:
            try:
                chrome_res = self._platform.apply_window_chrome(
                    win.winfo_id(),
                    topmost=True,
                    exclude_from_capture=True,
                )
            except Exception as exc:
                logger.warning("apply_window_chrome завершился ошибкой: %s", exc)
                chrome_res = False
            if chrome_res is False:
                logger.warning(
                    "Система отказалась скрывать панель от захвата экрана — откат на статичный снимок на эту сессию"
                )
                self._session_live_glass = False
                self._stop_worker()
                if not has_real_frame:
                    static_photo = self._render_backdrop_for_rect(x, y_end, w, h, skip_if_unchanged=False)
                    if static_photo is not None:
                        self._bg_photo = static_photo
                        cv.itemconfigure(self._bg_item_id, image=static_photo)
        self._animate_in(win, x, w, h, y_end, y_start, 0)

        # -- Автозакрытие по клику вне панели и по Escape --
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
