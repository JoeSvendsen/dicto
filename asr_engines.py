"""
ASR Engines Module for whisper-type
===================================
Инференс распознавания речи на базе OpenAI Whisper через CTranslate2 (faster-whisper).
"""

import os
import gc
import time
import logging
from typing import Optional, List, Callable, Any
import numpy as np

# Настройка логирования
logger = logging.getLogger("whisper_engines")


class WhisperEngine:
    """Чистый движок инференса OpenAI Whisper через CTranslate2 (faster-whisper)."""

    def __init__(self, model_size: str = "large-v3-turbo", device: str = "cuda", compute_type: str = "int8_float16"):
        self.name = "whisper"
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self.model = None
        self.is_loaded = False

    def load(self) -> None:
        """Инициализация модели WhisperModel с аппаратным CUDA fallback на CPU при сбоях (D-02)."""
        if self.is_loaded and self.model is not None:
            return

        from faster_whisper import WhisperModel

        logger.info(f"Загрузка модели Whisper ({self.model_size}) на {self.device} [{self.compute_type}]...")
        t0 = time.time()
        try:
            self.model = WhisperModel(
                self.model_size,
                device=self.device,
                compute_type=self.compute_type,
            )
            self.is_loaded = True
            logger.info(f"Whisper загружен на {self.device} за {time.time() - t0:.2f}s")
        except Exception as e:
            if self.device == "cuda":
                logger.warning(f"Сбой загрузки на CUDA ({e}). Аварийный fallback на CPU...")
                self.device = "cpu"
                self.compute_type = "int8"
                self.model = WhisperModel(
                    self.model_size,
                    device="cpu",
                    compute_type="int8",
                )
                self.is_loaded = True
                logger.info(f"Whisper аварийно загружен на CPU за {time.time() - t0:.2f}s")
            else:
                logger.error(f"Критическая ошибка инициализации модели Whisper: {e}")
                raise

    def unload(self) -> None:
        """Освобождение памяти и выгрузка модели."""
        if self.model is not None:
            logger.info("Выгрузка Whisper из памяти...")
            del self.model
            self.model = None
        self.is_loaded = False
        gc.collect()

    def transcribe(self, audio_data: np.ndarray, duration: float, context: Optional[dict] = None) -> str:
        """
        Транскрибация аудио-массива.
        Гарантирует дефенсивную обработку context=None (D-04).
        """
        if not self.is_loaded or self.model is None:
            self.load()

        context = context or {}
        initial_prompt = context.get("initial_prompt", "")
        filter_fn = context.get("filter_hallucinations")
        process_fn = context.get("process_segments_and_punctuation")

        segments, info = self.model.transcribe(
            audio_data,
            language="ru",
            beam_size=1,  # Greedy search
            vad_filter=True,
            vad_parameters=dict(
                min_silence_duration_ms=500,
                speech_pad_ms=400,
            ),
            condition_on_previous_text=False,
            initial_prompt=initial_prompt,
        )

        segments_list = list(segments)
        if filter_fn and process_fn:
            valid_segs = filter_fn(segments_list)
            text = process_fn(valid_segs, audio_data)
        elif process_fn:
            text = process_fn(segments_list, audio_data)
        else:
            text = " ".join(s.text.strip() for s in segments_list).strip()

        return text


# Синглтон движка по умолчанию для совместимости с внешними потребителями (D-01)
engine = WhisperEngine()
