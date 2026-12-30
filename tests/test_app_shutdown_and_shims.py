"""Тесты чистого shutdown(), отсутствия импорт-сайд-эффектов, меню UI и удаления 6 шимов (S8)."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from unittest.mock import MagicMock

from dicto.app import DictoApp
from dicto.ui.tray import available_engine_items
from tests.fakes import FakePlatform

PROJECT_ROOT = Path(__file__).resolve().parent.parent

REMOVED_SHIMS = [
    "register_context_menu.py",
    "asr_engines.py",
    "post_processor.py",
    "file_transcriber.py",
    "ipc_server.py",
    "floating_card.py",
]


def test_all_legacy_shims_removed():
    present = [name for name in REMOVED_SHIMS if (PROJECT_ROOT / name).exists()]
    assert not present, f"В корне остались временные шимы: {present}"


def test_ui_exposes_only_tinyasr_and_large_v3_turbo():
    items = available_engine_items()
    ids = [k for k, _ in items]
    labels = " ".join(lbl.lower() for _, lbl in items)
    assert ids == ["tinyasr", "whisper"]
    assert "large-v3-turbo" in labels
    assert "small" not in labels
    assert "base" not in labels


def test_whisper_dictate_wrapper_has_no_import_side_effects(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    before_cwd = os.getcwd()
    spec = importlib.util.spec_from_file_location("wd_thin_wrapper", PROJECT_ROOT / "whisper-dictate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert os.getcwd() == before_cwd
    assert hasattr(mod, "main")


def test_app_shutdown_cleans_all_subsystems_without_os_exit(tmp_path):
    plat = FakePlatform()
    guard = plat.acquire_single_instance("Dicto_Shutdown_Test")
    app = DictoApp(app_dir=tmp_path, data_dir=tmp_path, platform=plat)
    app.single_instance_guard = guard
    app.ipc_server = MagicMock()
    app.engine_manager = MagicMock()
    app.post_processor = MagicMock()
    app.overlay = MagicMock()
    app.tray_icon = MagicMock()

    app.shutdown()

    app.ipc_server.stop.assert_called_once()
    assert plat.unregistered_all is True
    app.overlay.stop.assert_called_once()
    app.tray_icon.stop.assert_called_once()
    app.engine_manager.unload.assert_called_once()
    app.post_processor.unload.assert_called_once()
    assert guard.released is True


def test_app_registers_nvidia_dll_dirs_from_sys_prefix(tmp_path, monkeypatch):
    import sys

    plat = FakePlatform()
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "venv"))
    app = DictoApp(app_dir=tmp_path, data_dir=tmp_path, platform=plat)
    app._register_nvidia_dll_dirs()
    assert (tmp_path / "venv" / "Lib" / "site-packages" / "nvidia" / "cublas" / "bin") in plat.runtime_lib_dirs
    assert (tmp_path / "venv" / "Lib" / "site-packages" / "nvidia" / "cudnn" / "bin") in plat.runtime_lib_dirs


def test_app_ai_lookup_shows_floating_card_and_recovers_on_error(tmp_path, monkeypatch):
    from dicto.postprocess import SmartPostProcessor
    from dicto.state import DictationMode
    from tests.fakes import DummyPostProcessorBackend

    plat = FakePlatform()
    plat.selected_text_to_return = "Error: ValueError"
    app = DictoApp(app_dir=tmp_path, data_dir=tmp_path, platform=plat)
    sp = SmartPostProcessor(backend=DummyPostProcessorBackend(), enabled=True, mode="slm")
    sp.initialize()
    app.post_processor = sp
    app.state.post_processor = sp

    fake_card = MagicMock()
    app.floating_card = fake_card
    monkeypatch.setattr(app, "_start_audio_stream", lambda: True)
    monkeypatch.setattr(app, "_stop_audio_stream", lambda: None)
    monkeypatch.setattr(app, "_transcribe_current_audio", lambda: ("объясни ошибку", 1.0))

    app._on_hotkey_ai_lookup()
    assert fake_card.show_loading.call_count == 1

    app._stop_and_dispatch()
    for t in list(app._bg_threads):
        t.join(timeout=2.0)

    assert fake_card.show_content.call_count == 1
    assert app.state.current_mode == DictationMode.IDLE
    assert app.state.is_draining is False

    # Исключение внутри _transcribe_current_audio не должно оставлять вечный lock-out
    monkeypatch.setattr(app, "_transcribe_current_audio", lambda: (_ for _ in ()).throw(RuntimeError("asr boom")))
    app._on_hotkey_ai_lookup()
    app._stop_and_dispatch()
    for t in list(app._bg_threads):
        t.join(timeout=2.0)
    assert app.state.current_mode == DictationMode.IDLE
    assert app.state.is_draining is False
    assert fake_card.show_error.call_count == 1


def test_build_tray_menu_constructs_valid_pystray_menu():
    from dicto.ui.tray import build_tray_menu

    selected: list[str] = []
    menu = build_tray_menu(
        get_active_engine=lambda: "tinyasr",
        get_calm_mode=lambda: False,
        on_select_engine=selected.append,
        on_toggle_calm=lambda: None,
        on_open_dashboard=lambda: None,
        on_open_logs=lambda: None,
        on_restart=lambda: None,
        on_quit=lambda: None,
    )
    items = list(menu.items)
    asr_submenu = next(i.submenu for i in items if i.text == "Движок ASR")
    eng_items = list(asr_submenu.items)
    assert len(eng_items) == 2
    assert eng_items[0].checked is True
    assert eng_items[1].checked is False
    eng_items[1](None)
    assert selected == ["whisper"]
