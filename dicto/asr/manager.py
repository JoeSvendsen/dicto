"""Фабрика, загрузка с fallback и потокобезопасное переключение ASR-движков."""

from __future__ import annotations

import logging
import threading
import traceback
from pathlib import Path
from typing import Any, Callable, Optional, Union

from dicto.asr.base import (
    DEFAULT_ENGINE_NAME,
    DEFAULT_LANGUAGE,
    DEFAULT_TINYASR_BEAM,
    DEFAULT_TINYASR_DIR,
    DEFAULT_TINYASR_LANGS,
    DEFAULT_WHISPER_MODEL,
    SUPPORTED_ENGINES,
)
from dicto.asr.tinyasr import TinyAsrEngine, _normalize_beam, _normalize_threads
from dicto.asr.whisper import WhisperEngine
from dicto.logging_setup import append_error_log
from dicto.platform import PlatformAdapter
from dicto.state import AppState

logger = logging.getLogger("dicto.asr.manager")


def resolve_asr_config(config: Optional[dict] = None) -> dict[str, Any]:
    """Нормализует параметры ASR из новой или legacy-конфигурации без мутации входа."""
    cfg = config or {}
    raw_asr = cfg.get("asr") if isinstance(cfg.get("asr"), dict) else {}
    raw_tiny = cfg.get("tinyasr") if isinstance(cfg.get("tinyasr"), dict) else {}

    raw_engine = cfg.get("engine") or raw_asr.get("engine") or DEFAULT_ENGINE_NAME
    engine_name = str(raw_engine).strip().lower() if raw_engine is not None else DEFAULT_ENGINE_NAME
    if engine_name not in SUPPORTED_ENGINES:
        logger.warning("Неизвестный ASR-движок '%s', используется '%s'.", raw_engine, DEFAULT_ENGINE_NAME)
        engine_name = DEFAULT_ENGINE_NAME

    raw_dir = raw_tiny.get("model_dir") or raw_asr.get("tinyasr_dir")
    if raw_dir:
        dir_path = Path(raw_dir)
        if not dir_path.is_absolute():
            dir_path = DEFAULT_TINYASR_DIR.parent.parent / dir_path
    else:
        dir_path = DEFAULT_TINYASR_DIR

    threads = _normalize_threads(raw_tiny.get("threads", raw_asr.get("tinyasr_threads", None)))
    raw_langs = raw_tiny.get("langs", raw_asr.get("tinyasr_langs", DEFAULT_TINYASR_LANGS))
    langs = str(raw_langs).strip() if isinstance(raw_langs, str) and raw_langs.strip() else DEFAULT_TINYASR_LANGS
    beam = _normalize_beam(raw_tiny.get("beam", raw_asr.get("tinyasr_beam", DEFAULT_TINYASR_BEAM)))

    return {
        "engine": engine_name,
        "tinyasr_dir": dir_path,
        "tinyasr_threads": threads,
        "tinyasr_langs": langs,
        "tinyasr_beam": beam,
    }


def create_engine(
    config: Optional[dict] = None,
    engine_name: Optional[str] = None,
    model_size: str = DEFAULT_WHISPER_MODEL,
    device: str = "auto",
    compute_type: str = "auto",
    language: str = DEFAULT_LANGUAGE,
    platform: Optional[PlatformAdapter] = None,
):
    """Единая фабрика ASR-движков (TinyAsrEngine или WhisperEngine)."""
    asr_cfg = resolve_asr_config(config)
    selected = str(engine_name).strip().lower() if engine_name is not None else asr_cfg["engine"]
    if selected not in SUPPORTED_ENGINES:
        logger.warning("Неизвестный ASR-движок '%s', используется '%s'.", selected, DEFAULT_ENGINE_NAME)
        selected = DEFAULT_ENGINE_NAME

    if selected == "whisper":
        whisper_cfg = (config or {}).get("whisper")
        if isinstance(whisper_cfg, dict):
            model_size = whisper_cfg.get("model", whisper_cfg.get("model_size", model_size))
            device = whisper_cfg.get("device", device)
            compute_type = whisper_cfg.get("compute_type", compute_type)
            language = whisper_cfg.get("language", language)
        return WhisperEngine(
            model_size=model_size,
            device=device,
            compute_type=compute_type,
            language=language,
        )

    return TinyAsrEngine(
        model_dir=asr_cfg["tinyasr_dir"],
        threads=asr_cfg["tinyasr_threads"],
        langs=asr_cfg["tinyasr_langs"],
        beam=asr_cfg["tinyasr_beam"],
        platform=platform,
    )


def load_engine_with_fallback(
    config: Optional[dict] = None,
    error_log_path: Optional[Union[str, Path]] = None,
    on_fallback: Optional[Callable[[Exception], None]] = None,
    model_size: str = DEFAULT_WHISPER_MODEL,
    device: str = "auto",
    compute_type: str = "auto",
    language: str = DEFAULT_LANGUAGE,
    platform: Optional[PlatformAdapter] = None,
):
    """Загружает выбранный движок без мутации config с взаимным fallback."""
    asr_cfg = resolve_asr_config(config)
    primary_name = asr_cfg["engine"]
    log_path = Path(error_log_path) if error_log_path is not None else None

    primary_engine = create_engine(
        config=config,
        engine_name=primary_name,
        model_size=model_size,
        device=device,
        compute_type=compute_type,
        language=language,
        platform=platform,
    )

    try:
        primary_engine.load()
        return primary_engine
    except Exception as err:
        try:
            primary_engine.unload()
        except Exception:
            pass

        append_error_log(
            log_path,
            f"[ASR-LOAD-ERROR] Движок '{primary_name}' не загрузился: {err}\n{traceback.format_exc()}",
        )

        # Взаимный fallback: tinyasr -> whisper, либо whisper -> tinyasr (например, нет faster-whisper в Lite)
        fallback_name = "whisper" if primary_name == "tinyasr" else "tinyasr"
        logger.warning("Сбой загрузки '%s' (%s). Аварийный fallback на '%s'...", primary_name, err, fallback_name)
        if on_fallback is not None:
            try:
                on_fallback(err)
            except Exception:
                pass

        fallback_engine = create_engine(
            config=config,
            engine_name=fallback_name,
            model_size=model_size,
            device=device,
            compute_type=compute_type,
            language=language,
            platform=platform,
        )
        try:
            fallback_engine.load()
            return fallback_engine
        except Exception as fb_err:
            try:
                fallback_engine.unload()
            except Exception:
                pass
            append_error_log(
                log_path,
                f"[ASR-FALLBACK-ERROR] Запасной движок '{fallback_name}' также не загрузился: {fb_err}\n{traceback.format_exc()}",
            )
            raise err from fb_err


class EngineManager:
    """Управляет жизненным циклом ASR-движков строго по DAG локов AppState."""

    def __init__(self, state: AppState, platform: Optional[PlatformAdapter] = None):
        self.state = state
        self.platform = platform

    def begin_file_job(self, stop_event: threading.Event):
        """Ожидает завершения переключения движка и захватывает модель для файловой задачи."""
        with self.state.engine_state_cond:
            while self.state.is_switching_engine and not stop_event.is_set():
                self.state.engine_state_cond.wait(timeout=0.2)
            if stop_event.is_set() or self.state.model is None:
                return None
            self.state.active_file_jobs += 1
            return self.state.model

    def end_file_job(self) -> None:
        with self.state.engine_state_cond:
            self.state.active_file_jobs = max(0, self.state.active_file_jobs - 1)
            if self.state.active_file_jobs == 0:
                self.state.engine_state_cond.notify_all()

    def load_initial(self, config: dict[str, Any], error_log_path: Optional[Path] = None) -> Any:
        asr_cfg = resolve_asr_config(config)
        with self.state.engine_state_cond:
            self.state.configured_engine_name = asr_cfg["engine"]

        def _on_fb(err: Exception) -> None:
            with self.state.engine_state_cond:
                self.state.engine_error_message = str(err)

        loaded = load_engine_with_fallback(
            config=config,
            error_log_path=error_log_path,
            on_fallback=_on_fb,
            platform=self.platform,
        )
        with self.state.model_lock:
            self.state.model = loaded
            with self.state.engine_state_cond:
                self.state.active_engine_name = getattr(loaded, "name", asr_cfg["engine"])
                self.state.engine_state_cond.notify_all()
        return loaded

    def switch_engine(self, target_name: str, config: dict[str, Any], wait_timeout: float = 10.0) -> bool:
        """Безопасное горячее переключение движка с ожиданием active_file_jobs."""
        target = str(target_name).strip().lower()
        if target not in SUPPORTED_ENGINES:
            logger.warning("Неподдерживаемый движок для переключения: %s", target_name)
            return False

        # Pre-flight проверка артефактов до выгрузки текущей модели
        if target == "tinyasr":
            asr_cfg = resolve_asr_config(config)
            TinyAsrEngine.validate_artifacts(asr_cfg["tinyasr_dir"], platform=self.platform)

        with self.state.engine_state_cond:
            if self.state.is_switching_engine:
                return False
            self.state.is_switching_engine = True
            deadline_left = wait_timeout
            while self.state.active_file_jobs > 0 and deadline_left > 0:
                self.state.engine_state_cond.wait(timeout=min(0.1, deadline_left))
                deadline_left -= 0.1
            if self.state.active_file_jobs > 0:
                self.state.is_switching_engine = False
                self.state.engine_state_cond.notify_all()
                return False

        old_engine = None
        new_engine = None
        try:
            with self.state.model_lock:
                old_engine = self.state.model
                if old_engine is not None:
                    old_engine.unload()
                new_engine = create_engine(config=config, engine_name=target, platform=self.platform)
                new_engine.load()
                self.state.model = new_engine
                with self.state.engine_state_cond:
                    self.state.active_engine_name = target
                    self.state.configured_engine_name = target
                    self.state.engine_error_message = ""
            return True
        except Exception as exc:
            logger.error("Ошибка переключения на '%s': %s. Попытка отката...", target, exc)
            if new_engine is not None:
                try:
                    new_engine.unload()
                except Exception:
                    pass
            with self.state.model_lock:
                if old_engine is not None:
                    try:
                        old_engine.load()
                        self.state.model = old_engine
                    except Exception:
                        self.state.model = None
                with self.state.engine_state_cond:
                    self.state.engine_error_message = str(exc)
            return False
        finally:
            with self.state.engine_state_cond:
                self.state.is_switching_engine = False
                self.state.engine_state_cond.notify_all()

    def unload(self) -> None:
        with self.state.model_lock:
            current = self.state.model
            self.state.model = None
            if current is not None:
                try:
                    current.unload()
                except Exception as exc:
                    logger.warning("Ошибка выгрузки ASR-движка: %s", exc)
            with self.state.engine_state_cond:
                self.state.active_engine_name = None
                self.state.engine_state_cond.notify_all()
