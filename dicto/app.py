"""Точка сборки (composition root) и жизненный цикл приложения Dicto."""

from __future__ import annotations

import argparse
import copy
import logging
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np

from dicto.asr.manager import EngineManager
from dicto.audio.capture import apply_tail_fade_and_padding, compute_rms_level, normalize_speech_level
from dicto.config import load_config, save_config
from dicto.constants import (
    APP_NAME,
    APP_VERSION,
    HISTORY_LOG_FILENAME,
    IPC_HOST,
    IPC_PORT,
    LOG_FILENAME,
    SHUTDOWN_TIMEOUT_SEC,
    SINGLE_INSTANCE_MUTEX_NAME,
)
from dicto.hardware import detect_hardware, resolve_slm_gpu_layers, resolve_whisper_device
from dicto.i18n import resolve_ui_language, t as tr
from dicto.logging_setup import (
    LEGACY_HISTORY_LOG_FILENAME,
    append_history_log,
    get_recent_logs,
    get_today_stats,
    setup_logging,
)
from dicto.modes import (
    complete_ai_lookup,
    complete_dictation,
    complete_voice_edit,
    start_ai_lookup,
    start_dictation,
    start_voice_edit,
)
from dicto.platform import PlatformAdapter, SoundCue, get_platform
from dicto.postprocess import CLOUD_PROVIDER_ORDER, CLOUD_PROVIDERS, create_post_processor, filter_hallucinations
from dicto.state import AppState, DictationMode
from dicto.transcribe.ipc_server import FileTranscriptionServer
from dicto.ui.dashboard import DashboardWindow
from dicto.ui.floating_card import FloatingCardWindow
from dicto.ui.llm_settings import LLMSettingsDialog
from dicto.ui.overlay import RecordingOverlay
from dicto.ui.tray import build_tray_menu, create_status_icon

logger = logging.getLogger("dicto.app")


class DictoApp:
    """Главный контроллер Dicto с чистым запуском и корректным shutdown без os._exit."""

    def __init__(
        self,
        *,
        app_dir: Optional[Path] = None,
        data_dir: Optional[Path] = None,
        config_path: Optional[Path] = None,
        platform: Optional[PlatformAdapter] = None,
    ):
        self.app_dir = Path(app_dir) if app_dir is not None else Path(__file__).resolve().parent.parent
        self.platform = platform if platform is not None else get_platform()
        self.data_dir = Path(data_dir) if data_dir is not None else self.platform.get_app_data_dir(self.app_dir)
        self.config_path = config_path
        self.config = load_config(self.data_dir, explicit_path=config_path)

        self.state = AppState()
        self.engine_manager = EngineManager(self.state, platform=self.platform)
        self.post_processor = create_post_processor(self.config)
        self.state.post_processor = self.post_processor

        self.ipc_server: Optional[FileTranscriptionServer] = None
        self.single_instance_guard: Any = None
        self.tray_icon: Any = None
        self.overlay: Any = None
        self.floating_card: Optional[FloatingCardWindow] = None
        self._llm_settings_dialog: Optional[LLMSettingsDialog] = None
        self._audio_stream: Any = None
        self._audio_lock = threading.Lock()
        self._audio_chunks: list[np.ndarray] = []
        self._audio_overflow_count: int = 0
        self._audio_level: float = 0.0
        self._bg_threads: list[threading.Thread] = []
        self._shutdown_lock = threading.Lock()
        self._shut_down = False

    def _register_nvidia_dll_dirs(self) -> None:
        # В Windows venv sys.prefix указывает на корень venv (venv\Lib\site-packages\nvidia),
        # тогда как Path(sys.executable).parent указывает на venv\Scripts
        candidates = [
            Path(sys.prefix) / "Lib" / "site-packages" / "nvidia",
            Path(sys.executable).resolve().parent / "Lib" / "site-packages" / "nvidia",
        ]
        dirs: list[Path] = []
        for base in candidates:
            dirs.append(base / "cublas" / "bin")
            dirs.append(base / "cudnn" / "bin")
        self.platform.register_runtime_library_dirs(dirs)

    def _schedule_ui(self, fn) -> None:
        root = getattr(self.overlay, "root", None) if self.overlay is not None else None
        if root is not None:
            try:
                root.after(0, fn)
                return
            except Exception as exc:
                logger.debug("UI dispatch skipped: %s", exc)
        # Безопасный fallback в headless/test окружении
        try:
            fn()
        except Exception as exc:
            logger.debug("UI fallback skipped: %s", exc)

    def _ensure_floating_card(self) -> Optional[FloatingCardWindow]:
        if self.floating_card is not None:
            return self.floating_card
        root = getattr(self.overlay, "root", None) if self.overlay is not None else None
        if root is None:
            return None
        ai_cfg = self.config.get("post_processor", {}).get("ai_lookup", {})
        self.floating_card = FloatingCardWindow(root, config=ai_cfg, platform=self.platform)
        return self.floating_card

    def _prune_bg_threads(self) -> None:
        self._bg_threads = [t for t in self._bg_threads if t.is_alive()]

    def _notify(self, title: str, msg: str, level: str = "info") -> None:
        logger.info("[%s/%s] %s", title, level, msg)
        if self.tray_icon is not None and hasattr(self.tray_icon, "notify"):
            try:
                self.tray_icon.notify(msg[:250], title[:60])
            except Exception:
                pass

    def _transcribe_current_audio(self) -> tuple[str, float]:
        with self._audio_lock:
            chunks = list(self._audio_chunks)
            overflows = self._audio_overflow_count
            self._audio_chunks.clear()
            self._audio_overflow_count = 0
        if not chunks:
            return "", 0.0
        audio_cfg = self.config.get("audio", {})
        sample_rate = int(audio_cfg.get("sample_rate", 16000))
        audio_raw = np.concatenate(chunks, axis=0).astype(np.float32).reshape(-1)
        duration = float(len(audio_raw)) / float(sample_rate)
        if duration < 0.3:
            return "", duration

        raw_peak = float(np.max(np.abs(audio_raw))) if audio_raw.size else 0.0
        raw_rms = float(np.sqrt(np.mean(np.square(audio_raw, dtype=np.float32)))) if audio_raw.size else 0.0
        gain = 1.0
        if bool(audio_cfg.get("auto_gain", True)):
            audio_proc, gain = normalize_speech_level(audio_raw)
        else:
            audio_proc = audio_raw

        padded = apply_tail_fade_and_padding(audio_proc, sample_rate=sample_rate)
        text_rules_cfg = self.config.get("text_rules", {}) if isinstance(self.config.get("text_rules"), dict) else {}
        hallucinations = text_rules_cfg.get("hallucination_phrases")
        whisper_cfg = self.config.get("whisper", {})
        hotwords_list: list[str] = []
        raw_vocab = text_rules_cfg.get("vocabulary")
        if isinstance(raw_vocab, list):
            hotwords_list.extend(str(x).strip() for x in raw_vocab if str(x).strip())
        elif isinstance(raw_vocab, str):
            hotwords_list.extend(p.strip() for p in raw_vocab.split(",") if p.strip())
        raw_terms = text_rules_cfg.get("project_terms")
        if isinstance(raw_terms, list):
            for item in raw_terms:
                if isinstance(item, (list, tuple)) and len(item) == 2 and str(item[1]).strip():
                    hotwords_list.append(str(item[1]).strip())
                elif isinstance(item, dict) and str(item.get("replacement", "")).strip():
                    hotwords_list.append(str(item["replacement"]).strip())
        context = {
            "initial_prompt": whisper_cfg.get("initial_prompt", ""),
            "language": whisper_cfg.get("language", "ru"),
            "beam_size": whisper_cfg.get("beam_size"),
            "hotwords": hotwords_list,
            "filter_hallucinations": lambda segs: filter_hallucinations(segs, phrases=hallucinations),
        }
        with self.state.model_lock:
            model = self.state.model
            if model is None:
                return "", duration
            eng_name = getattr(model, "name", self.state.active_engine_name or "asr")
            text = model.transcribe(padded, duration=duration, context=context)
        clean_raw = (text or "").strip()
        logger.info(
            "[ASR-RAW:%s] dur=%.1fs peak=%.4f rms=%.4f gain=%.1fx ovf=%d text=%r",
            eng_name,
            duration,
            raw_peak,
            raw_rms,
            gain,
            overflows,
            clean_raw[:200],
        )
        return clean_raw, duration

    def _audio_callback(self, indata, _frames, _time_info, status) -> None:
        if status:
            self._audio_overflow_count += 1
        if self.state.recording or self.state.is_draining:
            arr = indata.copy()
            with self._audio_lock:
                self._audio_chunks.append(arr)
            self._audio_level = compute_rms_level(arr)

    def _start_audio_stream(self) -> bool:
        try:
            import sounddevice as sd

            audio_cfg = self.config.get("audio", {})
            sr = int(audio_cfg.get("sample_rate", 16000))
            device = audio_cfg.get("input_device", None)
            with self._audio_lock:
                self._audio_chunks.clear()
                self._audio_overflow_count = 0

            try:
                self._audio_stream = sd.InputStream(
                    samplerate=sr,
                    channels=1,
                    dtype="float32",
                    callback=self._audio_callback,
                    blocksize=512,
                    latency="low",
                    device=device,
                )
            except Exception as low_err:
                logger.warning("Low-latency InputStream недоступен (%s); fallback на blocksize=1024.", low_err)
                self._audio_stream = sd.InputStream(
                    samplerate=sr,
                    channels=1,
                    dtype="float32",
                    callback=self._audio_callback,
                    blocksize=1024,
                    latency=None,
                    device=device,
                )
            self._audio_stream.start()
            try:
                dev_idx = self._audio_stream.device
                if isinstance(dev_idx, (tuple, list)):
                    dev_idx = dev_idx[0]
                dev_info = sd.query_devices(dev_idx)
                logger.info(
                    "Аудиопоток открыт: device=%s (%s), sr=%s, blocksize=%s",
                    dev_idx,
                    dev_info.get("name", "?"),
                    self._audio_stream.samplerate,
                    self._audio_stream.blocksize,
                )
            except Exception:
                pass
            return True
        except Exception as exc:
            logger.error("Не удалось открыть микрофон: %s", exc)
            self.platform.play_cue(SoundCue.ERROR)
            return False

    def _stop_audio_stream(self) -> None:
        stream = self._audio_stream
        self._audio_stream = None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception as exc:
                logger.debug("Ошибка остановки аудиопотока: %s", exc)

    def _update_tray_icon(self, color_hex: str, title: Optional[str] = None) -> None:
        if self.tray_icon is None:
            return
        try:
            self.tray_icon.icon = create_status_icon(color_hex)
            if title is not None:
                self.tray_icon.title = title
        except Exception:
            pass

    def _set_overlay_color(self, color_hex: str) -> None:
        if self.overlay is not None and hasattr(self.overlay, "set_theme_color"):
            try:
                self.overlay.set_theme_color(color_hex)
            except Exception:
                pass

    def _get_slm_info(self) -> dict[str, Any]:
        if self.post_processor is not None and hasattr(self.post_processor, "get_status_info"):
            return self.post_processor.get_status_info()
        pp_cfg = self.config.get("post_processor", {})
        mode = str(pp_cfg.get("mode", "rules_only")).strip().lower()
        enabled = bool(pp_cfg.get("enabled", False)) and mode != "rules_only"
        return {
            "mode": mode,
            "enabled": enabled,
            "model": str(pp_cfg.get("model", "qwen2.5-1.5b")),
            "is_cloud": mode == "cloud",
        }

    def _get_configured_cloud_providers(self) -> list[tuple[str, str]]:
        """Возвращает список настроенных облачных провайдеров для быстрого выбора в трее."""
        pp_cfg = self.config.get("post_processor", {})
        cloud_cfg = pp_cfg.get("cloud", {}) if isinstance(pp_cfg.get("cloud"), dict) else {}
        providers_map = cloud_cfg.get("providers", {}) if isinstance(cloud_cfg.get("providers"), dict) else {}
        active_pid = str(cloud_cfg.get("provider", "")).strip().lower() if str(pp_cfg.get("mode", "")) == "cloud" else ""
        items: list[tuple[str, str]] = []
        for pid in CLOUD_PROVIDER_ORDER:
            spec = CLOUD_PROVIDERS[pid]
            pcfg = providers_map.get(pid, {}) if isinstance(providers_map.get(pid), dict) else {}
            api_key = str(pcfg.get("api_key", "")).strip()
            base_url = str(pcfg.get("base_url", "")).strip()
            model = str(pcfg.get("model", "") or spec.default_model).strip()
            is_configured = bool(api_key) or (pid == "custom" and bool(base_url) and pid == active_pid)
            if is_configured or pid == active_pid:
                short_name = spec.name.split("(")[0].strip()
                items.append((pid, f"☁ {short_name} ({model})"))
        return items

    def _rebuild_tray_menu(self, lang: Optional[str] = None) -> None:
        if self.tray_icon is None:
            return
        resolved = lang or self._get_ui_language()
        try:
            self.tray_icon.menu = build_tray_menu(
                get_active_engine=lambda: self.state.active_engine_name,
                get_calm_mode=lambda: bool(self.config.get("ui", {}).get("calm_mode", False)),
                on_select_engine=self._on_select_engine,
                on_toggle_calm=self._on_toggle_calm,
                on_open_dashboard=lambda: self.overlay.request_dashboard_toggle() if self.overlay else None,
                on_open_logs=self._on_open_logs,
                on_restart=self._on_restart,
                on_quit=self.shutdown,
                lang=resolved,
                get_llm_info=self._get_slm_info,
                get_configured_cloud_providers=self._get_configured_cloud_providers,
                on_select_llm_preset=self._on_select_llm_preset,
                on_open_llm_settings=self._open_llm_settings,
            )
            self.tray_icon.update_menu()
        except Exception:
            pass

    def _open_llm_settings(self) -> None:
        def _show_dialog() -> None:
            root = getattr(self.overlay, "root", None) if self.overlay is not None else None
            if root is None:
                return
            if self._llm_settings_dialog is not None and self._llm_settings_dialog.is_visible:
                self._llm_settings_dialog.show()
                return
            self._llm_settings_dialog = LLMSettingsDialog(
                root,
                post_processor_config=self.config.get("post_processor", {}),
                on_apply=self._apply_llm_config,
                lang=self._get_ui_language(),
            )
            self._llm_settings_dialog.show()

        self._schedule_ui(_show_dialog)

    def _apply_llm_config(
        self,
        new_pp_patch: dict[str, Any],
        on_done: Optional[Callable[[bool, str], None]] = None,
    ) -> None:
        def _worker() -> None:
            candidate_cfg = copy.deepcopy(self.config)
            candidate_cfg["post_processor"] = copy.deepcopy(new_pp_patch)
            ok, msg = self.post_processor.reconfigure(candidate_cfg)
            if ok:
                self.config["post_processor"] = copy.deepcopy(new_pp_patch)
                save_config(self.data_dir, self.config, target_path=self.config_path)
                self._rebuild_tray_menu()
                self._notify(APP_NAME, msg)
            else:
                self._notify(APP_NAME, msg, "warning")
            if on_done is not None:
                on_done(ok, msg)

        self._prune_bg_threads()
        t = threading.Thread(target=_worker, daemon=True, name="dicto-llm-switch")
        self._bg_threads.append(t)
        t.start()

    def _on_select_llm_preset(self, mode: str, target: str) -> None:
        pp = copy.deepcopy(self.config.get("post_processor", {}))
        pp["mode"] = mode
        pp["enabled"] = mode in ("slm", "cloud")
        if mode == "slm":
            pp["model"] = target
            pp["model_path"] = (
                "models/qwen2.5-0.5b-instruct-q4_k_m.gguf"
                if "0.5b" in target
                else "models/qwen2.5-1.5b-instruct-q4_k_m.gguf"
            )
        elif mode == "cloud":
            pp.setdefault("cloud", {})["provider"] = target
        self._apply_llm_config(pp)

    def _get_ui_language(self) -> str:
        return resolve_ui_language(self.config.get("ui", {}).get("language", "auto"))

    def _on_select_ui_language(self, lang_code: str) -> None:
        resolved = resolve_ui_language(lang_code)
        self.config.setdefault("ui", {})["language"] = resolved
        save_config(self.data_dir, self.config, target_path=self.config_path)
        self._rebuild_tray_menu(lang=resolved)

    def _get_vocabulary_count(self) -> int:
        vocab = self.config.get("text_rules", {}).get("vocabulary", [])
        return len(vocab) if isinstance(vocab, list) else 0

    def _on_add_vocabulary_term(self, raw_terms: str) -> int:
        """Добавляет термины в config.json, whisper.initial_prompt и Qwen на лету без перезапуска."""
        parts = [p.strip() for p in str(raw_terms or "").split(",") if p.strip()]
        if not parts:
            return 0
        tr_cfg = self.config.setdefault("text_rules", {})
        vocab = tr_cfg.setdefault("vocabulary", [])
        if not isinstance(vocab, list):
            vocab = []
            tr_cfg["vocabulary"] = vocab

        existing_lower = {str(x).strip().lower() for x in vocab}
        w_cfg = self.config.setdefault("whisper", {})
        prompt_parts = [p.strip() for p in str(w_cfg.get("initial_prompt") or "").split(",") if p.strip()]
        prompt_lower = {p.lower() for p in prompt_parts}

        added = 0
        for term in parts:
            key = term.lower()
            if key not in existing_lower:
                vocab.append(term)
                existing_lower.add(key)
                added += 1
            if key not in prompt_lower:
                prompt_parts.append(term)
                prompt_lower.add(key)
            if self.post_processor is not None and hasattr(self.post_processor, "add_vocabulary_term"):
                self.post_processor.add_vocabulary_term(term)

        if added > 0:
            w_cfg["initial_prompt"] = ", ".join(prompt_parts)
            save_config(self.data_dir, self.config, target_path=self.config_path)
            logger.info("Личный словарь пополнен (+%d): %s", added, ", ".join(parts))
        return added

    def _on_toggle_slm(self) -> None:
        pp_cfg = self.config.setdefault("post_processor", {})
        curr_model = str(pp_cfg.get("model", "qwen2.5-1.5b")).lower()
        is_15b = "1.5b" in curr_model
        if is_15b:
            pp_cfg["model"] = "qwen2.5-0.5b"
            pp_cfg["model_path"] = "models/qwen2.5-0.5b-instruct-q4_k_m.gguf"
        else:
            pp_cfg["model"] = "qwen2.5-1.5b"
            pp_cfg["model_path"] = "models/qwen2.5-1.5b-instruct-q4_k_m.gguf"
        save_config(self.data_dir, self.config, target_path=self.config_path)
        self._on_restart()

    def _on_hotkey_dictation(self) -> None:
        if self.state.recording and self.state.current_mode == DictationMode.DICTATION:
            self._stop_and_dispatch()
        elif start_dictation(self.state, self.platform):
            if not self._start_audio_stream():
                self.state.finish_mode(DictationMode.DICTATION)
                return
            self._set_overlay_color("#00ff66")
            self._update_tray_icon("#ef4444", f"{APP_NAME} — Запись...")

    def _on_hotkey_voice_edit(self) -> None:
        if self.state.recording and self.state.current_mode == DictationMode.VOICE_EDIT:
            self._stop_and_dispatch()
        elif start_voice_edit(self.state, self.platform, config=self.config, on_notify=self._notify):
            if not self._start_audio_stream():
                self.state.finish_mode(DictationMode.VOICE_EDIT)
                return
            self._set_overlay_color("#8b5cf6")
            self._update_tray_icon("#ef4444", f"{APP_NAME} — Voice Edit...")

    def _on_hotkey_ai_lookup(self) -> None:
        if self.state.recording and self.state.current_mode == DictationMode.AI_LOOKUP:
            self._stop_and_dispatch()
        elif start_ai_lookup(self.state, self.platform, config=self.config, on_notify=self._notify):
            if not self._start_audio_stream():
                self.state.finish_mode(DictationMode.AI_LOOKUP)
                return
            self._set_overlay_color("#00d2ff")
            self._update_tray_icon("#ef4444", f"{APP_NAME} — AI Lookup...")
            with self.state.recording_lock:
                ctx = self.state.active_ai_lookup_context
            if ctx is not None:
                def _show_loader() -> None:
                    card = self._ensure_floating_card()
                    if card is not None:
                        card.show_loading(ctx.session_id, ctx.cursor_x, ctx.cursor_y, ctx.work_area, context=ctx)
                self._schedule_ui(_show_loader)

    def _stop_and_dispatch(self) -> None:
        with self.state.recording_lock:
            mode = self.state.current_mode
            lookup_ctx = self.state.active_ai_lookup_context if mode == DictationMode.AI_LOOKUP else None
            self.state.recording = False
            self.state.is_draining = True
        self._stop_audio_stream()
        with self.state.recording_lock:
            self.state.is_draining = False
        self.platform.play_cue(SoundCue.RECORD_STOP)

        def _worker() -> None:
            try:
                raw_text, dur = self._transcribe_current_audio()
                on_hist = lambda txt, d, tag: append_history_log(self.data_dir, txt, d, tag)
                if mode == DictationMode.DICTATION:
                    complete_dictation(raw_text, self.state, self.platform, config=self.config, on_history=on_hist, duration=dur)
                elif mode == DictationMode.VOICE_EDIT:
                    complete_voice_edit(raw_text, self.state, self.platform, on_history=on_hist, duration=dur, config=self.config)
                elif mode == DictationMode.AI_LOOKUP:
                    ui_lang = self._get_ui_language()
                    default_act = self.config.get("post_processor", {}).get("ai_lookup", {}).get(
                        "default_action",
                        tr("ai_lookup_default_action", ui_lang),
                    )
                    result = complete_ai_lookup(raw_text, self.state, self.platform, default_action=default_act, on_history=on_hist, duration=dur)
                    if lookup_ctx is not None:
                        def _show_result() -> None:
                            card = self._ensure_floating_card()
                            if card is None:
                                return
                            if result:
                                card.show_content(lookup_ctx.session_id, tr("ai_lookup_card_title", ui_lang), result)
                            else:
                                card.show_error(lookup_ctx.session_id, tr("ai_lookup_error", ui_lang))
                        self._schedule_ui(_show_result)
            except Exception as exc:
                logger.error("Ошибка выполнения режима %s: %s", mode, exc, exc_info=True)
                self.platform.play_cue(SoundCue.ERROR)
                if lookup_ctx is not None:
                    err_text = str(exc)
                    def _show_err() -> None:
                        card = self._ensure_floating_card()
                        if card is not None:
                            card.show_error(lookup_ctx.session_id, f"Ошибка обработки: {err_text}")
                    self._schedule_ui(_show_err)
            finally:
                self.state.finish_mode(mode)
                self._update_tray_icon("#10b981", APP_NAME)

        self._prune_bg_threads()
        t = threading.Thread(target=_worker, daemon=True, name="dicto-mode-worker")
        self._bg_threads.append(t)
        t.start()

    def _on_select_engine(self, engine_name: str) -> None:
        def _switch() -> None:
            self._update_tray_icon("#f59e0b", f"{APP_NAME} — Переключение на {engine_name}...")
            try:
                ok = self.engine_manager.switch_engine(engine_name, self.config)
                if ok:
                    self.config["engine"] = engine_name
                    save_config(self.data_dir, self.config, target_path=self.config_path)
                    self._notify(APP_NAME, f"Активный движок: {engine_name}")
                else:
                    self._notify(APP_NAME, f"Не удалось переключить движок на {engine_name}", "warning")
            finally:
                self._update_tray_icon("#10b981", APP_NAME)

        self._prune_bg_threads()
        t = threading.Thread(target=_switch, daemon=True, name="dicto-engine-switch")
        self._bg_threads.append(t)
        t.start()

    def _on_toggle_calm(self) -> None:
        cur = bool(self.config.get("ui", {}).get("calm_mode", False))
        self.config.setdefault("ui", {})["calm_mode"] = not cur
        save_config(self.data_dir, self.config, target_path=self.config_path)

    def _on_open_history_log(self) -> None:
        for name in (HISTORY_LOG_FILENAME, LEGACY_HISTORY_LOG_FILENAME, LOG_FILENAME):
            candidate = self.data_dir / name
            if candidate.exists():
                self.platform.open_path(candidate)
                return

    def _on_open_logs(self) -> None:
        log_path = self.data_dir / LOG_FILENAME
        if log_path.exists():
            self.platform.open_path(log_path)

    def _on_restart(self) -> None:
        cmd = [sys.executable, "-m", "dicto"]
        if self.data_dir is not None:
            cmd.extend(["--data-dir", str(self.data_dir)])
        if self.config_path is not None:
            cmd.extend(["--config", str(self.config_path)])
        self.shutdown()
        self.platform.spawn_detached(cmd, cwd=self.app_dir)

    def shutdown(self, timeout_sec: float = SHUTDOWN_TIMEOUT_SEC) -> None:
        """Корректное завершение всех подсистем без os._exit(0)."""
        with self._shutdown_lock:
            if self._shut_down:
                return
            self._shut_down = True

        self.state.shutdown_event.set()
        if self.ipc_server is not None:
            try:
                self.ipc_server.stop(join_timeout=min(2.0, timeout_sec))
            except Exception as exc:
                logger.warning("Ошибка остановки IPC-сервера: %s", exc)

        for t in list(self._bg_threads):
            if t.is_alive() and t is not threading.current_thread():
                t.join(timeout=timeout_sec)

        self._stop_audio_stream()
        self.platform.unregister_all_hotkeys()

        if self.floating_card is not None:
            try:
                self.floating_card.dismiss(restore_clipboard=True)
            except Exception:
                pass

        if self._llm_settings_dialog is not None:
            try:
                self._llm_settings_dialog.close()
            except Exception:
                pass

        if self.overlay is not None:
            try:
                self.overlay.stop()
            except Exception:
                pass

        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception:
                pass

        self.engine_manager.unload()
        if self.post_processor is not None:
            try:
                self.post_processor.unload()
            except Exception:
                pass

        if self.single_instance_guard is not None:
            try:
                self.single_instance_guard.release()
            finally:
                self.single_instance_guard = None

    def run(self) -> int:
        setup_logging(self.data_dir)
        self.platform.set_process_dpi_aware()
        self._register_nvidia_dll_dirs()

        guard = self.platform.acquire_single_instance(SINGLE_INSTANCE_MUTEX_NAME)
        if guard is None:
            self.platform.show_alert(APP_NAME, f"{APP_NAME} уже запущен.", level="warning")
            return 0
        self.single_instance_guard = guard

        try:
            self.engine_manager.load_initial(self.config, error_log_path=self.data_dir / LOG_FILENAME)
            if self.post_processor is not None:
                self.post_processor.initialize()

            self.ipc_server = FileTranscriptionServer(
                acquire_model=self.engine_manager.begin_file_job,
                release_model=self.engine_manager.end_file_job,
                engine_state_cond=self.state.engine_state_cond,
                live_dictation_event=self.state.live_dictation_event,
                model_lock=self.state.model_lock,
                on_notify=self._notify,
                host=IPC_HOST,
                port=IPC_PORT,
                default_language=str(self.config.get("whisper", {}).get("language", "ru")),
            )
            self.ipc_server.start()

            hk = self.config.get("hotkeys", {})
            self.platform.register_hotkey(hk.get("dictation", "ctrl+alt+d"), self._on_hotkey_dictation)
            self.platform.register_hotkey(hk.get("voice_edit", "ctrl+alt+f"), self._on_hotkey_voice_edit)
            self.platform.register_hotkey(hk.get("ai_lookup", "ctrl+alt+t"), self._on_hotkey_ai_lookup)

            self._dashboard: Optional[DashboardWindow] = None

            def _toggle_dashboard_ui() -> None:
                if self.overlay is None or self.overlay.root is None:
                    return
                if self._dashboard is None:
                    self._dashboard = DashboardWindow(
                        self.overlay.root,
                        get_active_engine=lambda: self.state.active_engine_name,
                        get_calm_mode=lambda: bool(self.config.get("ui", {}).get("calm_mode", False)),
                        on_select_engine=self._on_select_engine,
                        on_toggle_calm=self._on_toggle_calm,
                        on_open_logs=self._on_open_history_log,
                        on_quit=self.shutdown,
                        platform=self.platform,
                        get_stats=lambda: get_today_stats(self.data_dir),
                        get_recent_logs=lambda: get_recent_logs(self.data_dir, 12),
                        get_slm_info=self._get_slm_info,
                        is_switching_engine=lambda: self.state.is_switching_engine,
                        on_toggle_slm=self._on_toggle_slm,
                        on_open_llm_settings=self._open_llm_settings,
                        on_restart=self._on_restart,
                        get_vocabulary_count=self._get_vocabulary_count,
                        on_add_vocabulary_term=self._on_add_vocabulary_term,
                        get_ui_language=self._get_ui_language,
                        on_select_ui_language=self._on_select_ui_language,
                        get_live_glass=lambda: bool(self.config.get("ui", {}).get("live_glass", True)),
                    )
                self._dashboard.toggle()

            self.overlay = RecordingOverlay(
                is_recording=lambda: self.state.recording,
                get_audio_level=lambda: self._audio_level,
                get_calm_mode=lambda: bool(self.config.get("ui", {}).get("calm_mode", False)),
                platform=self.platform,
                on_toggle_dashboard=_toggle_dashboard_ui,
            )
            self.overlay.start()

            import pystray

            menu = build_tray_menu(
                get_active_engine=lambda: self.state.active_engine_name,
                get_calm_mode=lambda: bool(self.config.get("ui", {}).get("calm_mode", False)),
                on_select_engine=self._on_select_engine,
                on_toggle_calm=self._on_toggle_calm,
                on_open_dashboard=lambda: self.overlay.request_dashboard_toggle() if self.overlay else None,
                on_open_logs=self._on_open_logs,
                on_restart=self._on_restart,
                on_quit=self.shutdown,
                lang=self._get_ui_language(),
                get_llm_info=self._get_slm_info,
                get_configured_cloud_providers=self._get_configured_cloud_providers,
                on_select_llm_preset=self._on_select_llm_preset,
                on_open_llm_settings=self._open_llm_settings,
            )
            self.tray_icon = pystray.Icon(APP_NAME, create_status_icon("#10b981"), APP_NAME, menu)
            # Левый клик по иконке трея открывает/закрывает Dashboard
            if hasattr(self.tray_icon, "_on_notify"):
                orig_on_notify = self.tray_icon._on_notify

                def _patched_on_notify(wparam, lparam):
                    if lparam == 0x0202:  # WM_LBUTTONUP
                        if self.overlay is not None:
                            self.overlay.request_dashboard_toggle()
                    else:
                        orig_on_notify(wparam, lparam)

                self.tray_icon._on_notify = _patched_on_notify
                handlers = getattr(self.tray_icon, "_message_handlers", None)
                if isinstance(handlers, dict):
                    for msg_id, handler in list(handlers.items()):
                        if handler == orig_on_notify:
                            handlers[msg_id] = _patched_on_notify
            self.platform.play_cue(SoundCue.READY)
            self.tray_icon.run()
            return 0
        finally:
            self.shutdown()


def run_self_check(
    app_dir: Optional[Path] = None,
    data_dir: Optional[Path] = None,
    config_path: Optional[Path] = None,
) -> int:
    """Диагностика окружения (`python -m dicto --check`)."""
    root = Path(app_dir) if app_dir is not None else Path(__file__).resolve().parent.parent
    plat = get_platform()
    resolved_data = Path(data_dir) if data_dir is not None else plat.get_app_data_dir(root)
    cfg = load_config(resolved_data, explicit_path=config_path)
    hw = detect_hardware()
    w_dev, w_ct = resolve_whisper_device(
        cfg["whisper"]["device"], cfg["whisper"]["compute_type"], hardware=hw
    )
    slm_layers = resolve_slm_gpu_layers(cfg["post_processor"]["device"], hardware=hw)

    print(f"{APP_NAME} v{APP_VERSION} — self-check")
    print(f"  data_dir: {resolved_data}")
    print(f"  engine:   {cfg['engine']}")
    print(f"  whisper:  model={cfg['whisper']['model']}, device={w_dev} ({w_ct}), lang={cfg['whisper']['language']}")
    print(f"  slm:      mode={cfg['post_processor']['mode']}, enabled={cfg['post_processor']['enabled']}, n_gpu_layers={slm_layers}")
    print(f"  hardware: cuda={hw.has_cuda}, gpu={hw.gpu_name or 'CPU-only'}, source={hw.source}")
    print(f"  tinyasr_lib: {plat.shared_lib_filename('tinyasr')}")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="dicto", description=f"{APP_NAME} voice assistant")
    parser.add_argument("--check", action="store_true", help="Run environment and config self-check")
    parser.add_argument("--data-dir", type=Path, default=None, help="Override config/logs directory")
    parser.add_argument("--config", type=Path, default=None, help="Explicit config.json path")
    args = parser.parse_args(argv)

    if args.check:
        return run_self_check(data_dir=args.data_dir, config_path=args.config)

    app = DictoApp(data_dir=args.data_dir, config_path=args.config)
    return app.run()


if __name__ == "__main__":
    raise SystemExit(main())
