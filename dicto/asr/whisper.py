"""Движок инференса OpenAI Whisper через CTranslate2 (faster-whisper)."""

from __future__ import annotations

import gc
import logging
import threading
import time
from typing import Any, Iterator, Optional

import numpy as np

from dicto.asr.base import ALLOWED_WHISPER_MODELS, DEFAULT_LANGUAGE, DEFAULT_WHISPER_MODEL
from dicto.hardware import resolve_whisper_device

logger = logging.getLogger("dicto.asr.whisper")


def _assert_allowed_model(model_size: str) -> str:
    cleaned = str(model_size or "").strip().lower()
    if cleaned not in ALLOWED_WHISPER_MODELS:
        raise ValueError(
            f"Модель Whisper '{model_size}' не поддерживается. "
            f"Допустимы только: {', '.join(ALLOWED_WHISPER_MODELS)} (для лёгкого режима используйте TinyASR)."
        )
    return cleaned


class WhisperEngine:
    """Чистый движок инференса OpenAI Whisper (только large-v3-turbo, автовыбор GPU/CPU)."""

    def __init__(
        self,
        model_size: str = DEFAULT_WHISPER_MODEL,
        device: str = "auto",
        compute_type: str = "auto",
        language: str = DEFAULT_LANGUAGE,
    ):
        self.name = "whisper"
        self.model_size = _assert_allowed_model(model_size)
        self.requested_device = device
        self.requested_compute_type = compute_type
        self.device = device
        self.compute_type = compute_type
        self.language = language or DEFAULT_LANGUAGE
        self.model = None
        self.is_loaded = False

    @property
    def model_label(self) -> str:
        return f"faster-whisper ({self.model_size}, {self.device})"

    def load(self) -> None:
        if self.is_loaded and self.model is not None:
            return

        from faster_whisper import WhisperModel

        resolved_device, resolved_compute = resolve_whisper_device(
            device=self.requested_device,
            compute_type=self.requested_compute_type,
        )
        self.device = resolved_device
        self.compute_type = resolved_compute

        logger.info("Загрузка модели Whisper (%s) на %s [%s]...", self.model_size, self.device, self.compute_type)
        t0 = time.time()
        try:
            self.model = WhisperModel(
                self.model_size,
                device=self.device,
                compute_type=self.compute_type,
            )
            self.is_loaded = True
            logger.info("Whisper загружен на %s за %.2fs", self.device, time.time() - t0)
        except Exception as e:
            if self.device == "cuda":
                logger.warning("Сбой загрузки на CUDA (%s). Аварийный fallback на CPU...", e)
                self.device = "cpu"
                self.compute_type = "int8"
                self.model = WhisperModel(
                    self.model_size,
                    device="cpu",
                    compute_type="int8",
                )
                self.is_loaded = True
                logger.info("Whisper аварийно загружен на CPU за %.2fs", time.time() - t0)
            else:
                logger.error("Критическая ошибка инициализации модели Whisper: %s", e)
                raise

    def unload(self) -> None:
        was_cuda = self.device == "cuda"
        if self.model is not None:
            logger.info("Выгрузка Whisper из памяти...")
            del self.model
            self.model = None
        self.is_loaded = False
        gc.collect()
        if was_cuda:
            try:
                import torch

                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception as e:
                logger.warning("Не удалось очистить кэш CUDA: %s", e)

    def transcribe(self, audio_data: np.ndarray, duration: float, context: Optional[dict] = None) -> str:
        if not self.is_loaded or self.model is None:
            self.load()

        context = context or {}
        initial_prompt = context.get("initial_prompt", "")
        filter_fn = context.get("filter_hallucinations")
        process_fn = context.get("process_segments_and_punctuation")
        lang = context.get("language") or self.language

        segments, _info = self.model.transcribe(
            audio_data,
            language=lang,
            beam_size=1,
            vad_filter=True,
            vad_parameters=dict(
                min_silence_duration_ms=500,
                speech_pad_ms=400,
            ),
            condition_on_previous_text=False,
            initial_prompt=initial_prompt,
        )

        segments_list = list(segments)
        if filter_fn:
            segments_list = list(filter_fn(segments_list))
        if process_fn:
            return process_fn(segments_list, audio_data)
        return " ".join(s.text.strip() for s in segments_list).strip()

    def transcribe_file_segments(
        self,
        file_path: str,
        vad_filter: bool = True,
        language: Optional[str] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> tuple[Iterator[Any], float]:
        if not self.is_loaded or self.model is None:
            self.load()

        lang = language or self.language
        segments, info = self.model.transcribe(
            str(file_path),
            language=lang,
            beam_size=5,
            vad_filter=vad_filter,
            vad_parameters=dict(min_silence_duration_ms=500),
        )
        return iter(segments), float(getattr(info, "duration", 0.0) or 0.0)
