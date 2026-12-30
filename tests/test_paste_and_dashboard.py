"""Регрессионные тесты задержки восстановления буфера, парсинга истории и геометрии Dashboard."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import numpy as np

from dicto.audio.capture import normalize_speech_level
from dicto.logging_setup import get_recent_logs, get_today_stats
from dicto.modes.common import (
    DEFAULT_CLIPBOARD_RESTORE_DELAY_SEC,
    paste_text_with_snapshot,
    resolve_restore_delay_sec,
)
from dicto.platform import ClipboardSnapshot, Rect
from dicto.ui.dashboard import compute_dashboard_geometry


class _RecordingPlatform:
    def __init__(self, events: list[tuple]) -> None:
        self.events = events

    def snapshot_clipboard(self) -> ClipboardSnapshot:
        self.events.append(("snapshot",))
        return ClipboardSnapshot(text="OLD_CLIP", is_non_text=False)

    def clipboard_copy(self, text: str) -> bool:
        self.events.append(("copy", text))
        return True

    def paste_into_window(self, hwnd=None) -> bool:
        self.events.append(("paste", hwnd))
        return True

    def restore_clipboard(self, snapshot: ClipboardSnapshot) -> bool:
        self.events.append(("restore", snapshot.text))
        return True

    def play_cue(self, cue) -> None:
        self.events.append(("cue", cue))


def test_paste_waits_before_restoring_clipboard():
    events: list[tuple] = []
    plat = _RecordingPlatform(events)

    def fake_sleep(sec: float) -> None:
        events.append(("sleep", round(sec, 4)))

    with patch("dicto.modes.common.time.sleep", side_effect=fake_sleep):
        ok = paste_text_with_snapshot("Надиктованный текст", target_hwnd=123, platform=plat)

    assert ok is True
    assert events[0] == ("snapshot",)
    assert events[1] == ("copy", "Надиктованный текст")
    assert events[2][0] == "sleep" and events[2][1] > 0
    assert events[3] == ("paste", 123)
    assert events[4] == ("sleep", round(DEFAULT_CLIPBOARD_RESTORE_DELAY_SEC, 4))
    assert events[4][1] > 0
    assert events[5] == ("restore", "OLD_CLIP")


def test_resolve_restore_delay_from_config():
    assert resolve_restore_delay_sec(None) == DEFAULT_CLIPBOARD_RESTORE_DELAY_SEC
    assert resolve_restore_delay_sec({"post_processor": {"voice_edit": {"clipboard_restore_delay_ms": 180}}}) == 0.18
    assert resolve_restore_delay_sec({"post_processor": {"voice_edit": {"clipboard_restore_delay_ms": -5}}}) == 0.0


def test_history_stats_and_logs_merge_legacy_and_new(tmp_path: Path):
    legacy = tmp_path / "whisper-history.log"
    legacy.write_text(
        "\n".join(
            [
                "[2026-12-30 09:00:00] [DEBUG] ignore me",
                "[2026-12-30 10:00:00] (5.5s) Привет из старого лога",
                "[2026-12-30 10:05:00] [VOICE-EDIT] 'плохо' + 'исправь' -> 'хорошо'",
                "[2026-12-30 10:10:00] [AI-LOOKUP] 'hello' + 'переведи' -> 'привет'",
                "[2026-12-29 22:00:00] Вчерашняя запись без длительности",
            ]
        ),
        encoding="utf-8",
    )
    new_log = tmp_path / "dicto-history.log"
    new_log.write_text(
        "\n".join(
            [
                "[2026-12-30 13:27:54] [DICTATION] (4.5s) Новая диктовка",
                "[2026-12-30 13:28:00] [VOICE_EDIT] (2.0s) сделай короче -> Кратко",
                "[2026-12-30 13:29:00] [AI_LOOKUP] (1.0s) explain -> Объяснение",
            ]
        ),
        encoding="utf-8",
    )

    dict_cnt, edit_cnt, total_sec = get_today_stats(tmp_path, today_str="2026-12-30")
    assert dict_cnt == 2
    assert edit_cnt == 4
    # 5.5 + 4.5 (dict) + 40 + 40 (edit) + 30 + 30 (lookup) = 150.0
    assert abs(total_sec - 150.0) < 1e-6

    recent = get_recent_logs(tmp_path, max_entries=12)
    assert len(recent) == 7
    assert recent[0]["text"] == "Вчерашняя запись без длительности"
    assert recent[-1]["type"] == "lookup"
    assert recent[-1]["prompt"] == "explain"
    assert recent[-1]["text"] == "Объяснение"


def test_dashboard_geometry_bottom_right_above_tray():
    wa = Rect(left=0, top=0, right=1920, bottom=1032)
    x, y_end, y_start = compute_dashboard_geometry(410, 560, 1920, 1080, work_area=wa)
    assert x == 1920 - 410 - 18
    assert y_end == 1032 - 560 - 12
    assert y_start == y_end + 20

    x2, y_end2, y_start2 = compute_dashboard_geometry(410, 560, 1920, 1080, work_area=None)
    assert x2 == 1920 - 410 - 18
    assert y_end2 == 1080 - 560 - 52
    assert y_start2 == y_end2 + 20

    # Clamp для маленького экрана
    xc, yc, ys = compute_dashboard_geometry(500, 700, 400, 400, work_area=Rect(0, 0, 400, 380))
    assert xc == 0
    assert yc == 0
    assert ys == 20


def test_normalize_speech_level_boosts_quiet_speech_and_ignores_silence():
    # Тишина / фоновый шум ниже порога не усиливаются
    silence = np.full(1600, 0.0002, dtype=np.float32)
    out_s, gain_s = normalize_speech_level(silence)
    assert gain_s == 1.0
    assert float(np.max(np.abs(out_s))) < 0.001

    # Тихая речь (peak=0.01 с DC-смещением) усиливается до target_peak=0.5 (ограничено max_gain=20)
    t = np.linspace(0, 1, 1600, dtype=np.float32)
    quiet = 0.01 * np.sin(2 * np.pi * 10 * t) + 0.05  # DC offset 0.05
    out_q, gain_q = normalize_speech_level(quiet)
    assert gain_q == 20.0
    assert abs(float(np.mean(out_q))) < 1e-4
    assert 0.18 <= float(np.max(np.abs(out_q))) <= 0.22

    # Нормально громкая речь (peak=0.6 >= 0.5) не трогается
    loud = 0.6 * np.sin(2 * np.pi * 10 * t)
    out_l, gain_l = normalize_speech_level(loud)
    assert gain_l == 1.0
    assert 0.59 <= float(np.max(np.abs(out_l))) <= 0.61


def test_build_system_prompt_injects_deduped_vocabulary():
    from dicto.postprocess.prompts import DEFAULT_SYSTEM_PROMPT, build_system_prompt

    assert build_system_prompt(DEFAULT_SYSTEM_PROMPT, []) == DEFAULT_SYSTEM_PROMPT
    assert build_system_prompt(DEFAULT_SYSTEM_PROMPT, None) == DEFAULT_SYSTEM_PROMPT

    prompt = build_system_prompt(DEFAULT_SYSTEM_PROMPT, ["Dicto", "TinyASR", "dicto", " start_dicto.bat "])
    assert "СЛОВАРЬ ТЕРМИНОВ ПОЛЬЗОВАТЕЛЯ" in prompt
    assert "Dicto, TinyASR, start_dicto.bat" in prompt
    assert prompt.count("Dicto") == 1


def test_velvet_tap_sound_cues_generate_valid_wav():
    from dicto.audio.sounds import get_cue_wav_bytes
    from dicto.platform import SoundCue

    for cue in SoundCue:
        wav = get_cue_wav_bytes(cue)
        assert wav[:4] == b"RIFF"
        assert wav[8:12] == b"WAVE"
        assert len(wav) > 1000


def test_context_memory_resets_on_window_change_title_change_and_ttl():
    from dicto.state import AppState

    st = AppState()
    st.record_context_phrase(100, "main.py - VS Code", "Первая фраза", now=10.0)
    st.record_context_phrase(100, "main.py - VS Code", "Вторая фраза", now=20.0)
    st.record_context_phrase(100, "main.py - VS Code", "Третья фраза", now=30.0)

    # Хранятся только 2 последние фразы
    assert st.get_recent_context(100, "main.py - VS Code", now=40.0) == ["Вторая фраза", "Третья фраза"]

    # Смена заголовка (например, другая вкладка) мгновенно сбрасывает контекст
    assert st.get_recent_context(100, "README.md - VS Code", now=45.0) == []

    # Смена окна (hwnd) сбрасывает контекст
    st.record_context_phrase(100, "Chat A", "Привет", now=50.0)
    assert st.get_recent_context(200, "Chat B", now=55.0) == []

    # Истечение TTL (> 90 сек) очищает устаревшие фразы
    st.record_context_phrase(200, "Chat B", "Свежая мысль", now=100.0)
    assert st.get_recent_context(200, "Chat B", now=150.0) == ["Свежая мысль"]
    assert st.get_recent_context(200, "Chat B", now=200.0) == []


def test_post_processor_live_vocabulary_and_context_prompt():
    from dicto.postprocess.processor import SmartPostProcessor

    pp = SmartPostProcessor(backend=None, enabled=False, mode="rules_only", config={"vocabulary": ["Dicto"]})
    assert pp.add_vocabulary_term("FastAPI") is True
    assert pp.add_vocabulary_term("fastapi") is False  # дубль
    assert "FastAPI" in pp.system_prompt

    prompt = pp._build_prompt("Запустим сервер.", recent_context=["Настраиваем FastAPI бэкенд."])
    assert "Предыдущие фразы" in prompt
    assert "Настраиваем FastAPI бэкенд." in prompt
    assert 'Исходная речь: "Запустим сервер."' in prompt


def test_i18n_languages_and_resolution():
    from dicto.i18n import SUPPORTED_UI_LANGUAGES, TRANSLATIONS, resolve_ui_language, t

    assert SUPPORTED_UI_LANGUAGES == ("en", "ru", "es")
    en_keys = set(TRANSLATIONS["en"].keys())
    for lang in ("ru", "es"):
        assert set(TRANSLATIONS[lang].keys()) == en_keys

    assert resolve_ui_language("en") == "en"
    assert resolve_ui_language("ru") == "ru"
    assert resolve_ui_language("es") == "es"
    assert "Personal" in t("vocab_title", "en", count=5).title()
    assert "5" in t("vocab_title", "ru", count=5)
    assert "5" in t("vocab_title", "es", count=5)


def test_liquid_glass_panel_renders_refraction_and_rounded_corners():
    from PIL import Image
    from dicto.ui.liquid_glass import draw_glass_card, render_liquid_glass_panel

    # Контрастный двухцветный фон (белая левая половина, тёмная правая) для проверки преломления
    arr = np.zeros((160, 220, 3), dtype=np.uint8)
    arr[:, :110] = 240
    bg = Image.fromarray(arr, mode="RGB")

    glass = render_liquid_glass_panel(bg, 220, 160, radius=20, outer_bg_rgb=(1, 1, 1))
    assert glass.size == (220, 160)
    # Угловой пиксель (0, 0) строго за пределами скруглённого прямоугольника -> key color (1, 1, 1)
    assert glass.getpixel((0, 0)) == (1, 1, 1)
    # Внутренний пиксель не key color
    assert glass.getpixel((110, 80)) != (1, 1, 1)

    with_card = draw_glass_card(glass, (16, 16, 200, 60), radius=10)
    assert with_card.size == (220, 160)


def test_dashboard_live_glass_paste_filters_stale_gen_and_size_and_stops_when_worker_dead(caplog):
    import logging
    from unittest.mock import MagicMock
    from PIL import Image
    from dicto.ui.dashboard import DashboardWindow

    master = MagicMock()
    win = MagicMock()
    win.winfo_exists.return_value = True
    photo = MagicMock()

    dash = DashboardWindow(
        master,
        get_active_engine=lambda: "tinyasr",
        get_calm_mode=lambda: False,
        on_select_engine=lambda _e: None,
        on_toggle_calm=lambda: None,
        on_open_logs=lambda: None,
        on_quit=lambda: None,
    )
    dash.window = win
    dash._bg_photo = photo
    dash._win_w = 100
    dash._win_h = 80
    dash._session_gen = 5
    dash._session_live_glass = True

    worker = MagicMock()
    worker.is_alive.return_value = True
    dash._worker = worker

    # 1. Пустой mailbox -> 0 paste()
    worker.pop_frame.return_value = None
    assert dash._apply_pending_worker_frame(win) is False
    assert photo.paste.call_count == 0

    # 2. Старый session_gen -> отброшен
    worker.pop_frame.return_value = (4, Image.new("RGB", (100, 80)))
    assert dash._apply_pending_worker_frame(win) is False
    assert photo.paste.call_count == 0

    # 3. Неверный размер -> отброшен
    worker.pop_frame.return_value = (5, Image.new("RGB", (90, 80)))
    assert dash._apply_pending_worker_frame(win) is False
    assert photo.paste.call_count == 0

    # 4. Валидный кадр -> ровно один вызов photo.paste(img)
    good_img = Image.new("RGB", (100, 80), (10, 20, 30))
    worker.pop_frame.return_value = (5, good_img)
    assert dash._apply_pending_worker_frame(win) is True
    photo.paste.assert_called_once_with(good_img)

    # 5. Мёртвый воркер -> одноразовый warning и остановка after(16, ...)
    worker.is_alive.return_value = False
    master.after.reset_mock()
    with caplog.at_level(logging.WARNING):
        dash._live_glass_tick(win)
    assert master.after.call_count == 0
    assert dash._live_after_id is None
    assert any("остановлен" in rec.message for rec in caplog.records)


def test_dashboard_refresh_backdrop_uses_worker_in_live_mode_and_withdraw_in_static_mode():
    from unittest.mock import MagicMock
    from dicto.ui.dashboard import DashboardWindow

    master = MagicMock()
    win = MagicMock()
    win.winfo_exists.return_value = True
    win.winfo_x.return_value = 320
    win.winfo_y.return_value = 180
    cv = MagicMock()

    dash = DashboardWindow(
        master,
        get_active_engine=lambda: "tinyasr",
        get_calm_mode=lambda: False,
        on_select_engine=lambda _e: None,
        on_toggle_calm=lambda: None,
        on_open_logs=lambda: None,
        on_quit=lambda: None,
    )
    dash.window = win
    dash._canvas = cv
    dash._bg_item_id = 1
    dash._win_w = 420
    dash._win_h = 560

    # Ветка live_glass=True: только worker.update_rect, 0 синхронных capture_screen_region
    worker = MagicMock()
    worker.is_alive.return_value = True
    dash._worker = worker
    dash._session_live_glass = True

    with patch("dicto.ui.dashboard.capture_screen_region") as mock_cap:
        dash._refresh_backdrop_at_current_pos()
    worker.update_rect.assert_called_once_with(320, 180, 420, 560, force=True)
    assert mock_cap.call_count == 0
    assert win.withdraw.call_count == 0

    # Ветка static (live_glass=False или откат по D-08): withdraw -> capture -> deiconify
    dash._session_live_glass = False
    fake_photo = MagicMock()
    with patch.object(dash, "_render_backdrop_for_rect", return_value=fake_photo) as mock_render:
        dash._refresh_backdrop_at_current_pos()
    win.withdraw.assert_called_once()
    win.deiconify.assert_called_once()
    mock_render.assert_called_once_with(320, 180, 420, 560, skip_if_unchanged=False)


def test_dashboard_show_wda_refusal_falls_back_to_static_and_reopen_reuses_live_worker(caplog):
    import logging
    import tkinter as tk
    from dicto.platform.base import CaptureResult, CaptureStatus, CursorContext
    from dicto.ui.dashboard import DashboardWindow

    try:
        root = tk.Tk()
        root.withdraw()
    except tk.TclError:
        return  # headless без Tk дисплея

    class FakeCapturer:
        active_backend = "dxgi"

        def grab(self, x, y, w, h, *, force=False):
            return CaptureResult(
                status=CaptureStatus.FRAME,
                frame=np.full((h, w, 3), 40, dtype=np.uint8),
            )

        def close(self) -> None:
            pass

    class FakePlatform:
        def __init__(self, wda_result):
            self.wda_result = wda_result
            self.chrome_calls: list[dict] = []

        def get_cursor_context(self) -> CursorContext:
            return CursorContext(x=100, y=100, work_area=Rect(0, 0, 1920, 1032))

        def create_screen_capturer(self):
            return FakeCapturer()

        def apply_window_chrome(self, hwnd: int, **kwargs):
            self.chrome_calls.append(kwargs)
            return self.wda_result

    try:
        # 1. Отказ WDA_EXCLUDEFROMCAPTURE (False) -> warning + статичный откат (воркер остановлен)
        plat_deny = FakePlatform(wda_result=False)
        dash_deny = DashboardWindow(
            root,
            get_active_engine=lambda: "tinyasr",
            get_calm_mode=lambda: False,
            on_select_engine=lambda _e: None,
            on_toggle_calm=lambda: None,
            on_open_logs=lambda: None,
            on_quit=lambda: None,
            platform=plat_deny,
            get_live_glass=lambda: True,
        )
        with caplog.at_level(logging.WARNING):
            dash_deny.show()
        assert plat_deny.chrome_calls and plat_deny.chrome_calls[0].get("exclude_from_capture") is True
        assert dash_deny._session_live_glass is False
        assert dash_deny._worker is None
        assert any("отказалась скрывать" in rec.message for rec in caplog.records)
        dash_deny.close()

        # 2. Успешный WDA (True) -> живой воркер, _reopen() переиспользует его, close() сбрасывает
        plat_ok = FakePlatform(wda_result=True)
        dash_ok = DashboardWindow(
            root,
            get_active_engine=lambda: "tinyasr",
            get_calm_mode=lambda: False,
            on_select_engine=lambda _e: None,
            on_toggle_calm=lambda: None,
            on_open_logs=lambda: None,
            on_quit=lambda: None,
            platform=plat_ok,
            get_live_glass=lambda: True,
        )
        dash_ok.show()
        w1 = dash_ok._worker
        gen1 = dash_ok._session_gen
        assert dash_ok._session_live_glass is True
        assert w1 is not None and w1.is_alive()

        dash_ok._reopen()
        assert dash_ok._worker is w1
        assert dash_ok._session_gen > gen1

        dash_ok.close()
        assert dash_ok._worker is None

        # 3. Статичный режим (get_live_glass=False) -> воркер не создаётся
        dash_static = DashboardWindow(
            root,
            get_active_engine=lambda: "tinyasr",
            get_calm_mode=lambda: False,
            on_select_engine=lambda _e: None,
            on_toggle_calm=lambda: None,
            on_open_logs=lambda: None,
            on_quit=lambda: None,
            platform=plat_ok,
            get_live_glass=lambda: False,
        )
        with patch("dicto.ui.dashboard.capture_screen_region", return_value=None):
            dash_static.show()
        assert dash_static._worker is None
        assert dash_static._session_live_glass is False
        dash_static.close()

        # 4. HiDPI 200% (4K): ширина панели масштабируется синхронно со шрифтами (420 -> 840)
        dash_hidpi = DashboardWindow(
            root,
            get_active_engine=lambda: "tinyasr",
            get_calm_mode=lambda: False,
            on_select_engine=lambda _e: None,
            on_toggle_calm=lambda: None,
            on_open_logs=lambda: None,
            on_quit=lambda: None,
            platform=plat_ok,
            get_live_glass=lambda: False,
        )
        with (
            patch.object(dash_hidpi, "_get_dpi_scale", return_value=2.0),
            patch("dicto.ui.dashboard.capture_screen_region", return_value=None),
        ):
            dash_hidpi.show()
        assert dash_hidpi._win_w == 840
        assert dash_hidpi._win_h >= 600
        dash_hidpi.close()
    finally:
        root.destroy()




