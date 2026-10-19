"""
ASR Engines Module for whisper-type
===================================
Модульная архитектура движков распознавания речи:
1. WhisperEngine (OpenAI faster-whisper large-v3-turbo, beam_size=1)
2. GigaAMEngine (Sber GigaAM v2_ctc + Silero Punctuation ONNX/PyTorch)
3. EngineManager с ленивой загрузкой и строгим контролем VRAM (< 3.2 GB).
"""

import os
import gc
import re
import time
import logging
import numpy as np

# Настройка логирования
logger = logging.getLogger("whisper_engines")


class BaseEngine:
    """Базовый абстрактный класс движка распознавания."""

    def __init__(self, name: str):
        self.name = name
        self.is_loaded = False

    def load(self):
        """Загрузка весов модели в память."""
        raise NotImplementedError

    def unload(self):
        """Полная выгрузка модели и освобождение VRAM/RAM."""
        raise NotImplementedError

    def transcribe(self, audio_data: np.ndarray, duration: float, context: dict) -> str:
        """Распознавание аудиомассива float32 16kHz в текст."""
        raise NotImplementedError


class WhisperEngine(BaseEngine):
    """Обертка для OpenAI Whisper (faster-whisper)."""

    def __init__(self, model_size="large-v3-turbo", device="cuda", compute_type="int8_float16"):
        super().__init__("whisper")
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self.model = None

    def load(self):
        if self.is_loaded and self.model is not None:
            return

        from faster_whisper import WhisperModel
        logger.info(f"Загрузка Whisper ({self.model_size})...")
        t0 = time.time()
        self.model = WhisperModel(
            self.model_size,
            device=self.device,
            compute_type=self.compute_type,
        )
        self.is_loaded = True
        logger.info(f"Whisper загружен за {time.time() - t0:.2f}s")

    def unload(self):
        if self.model is not None:
            logger.info("Выгрузка Whisper из памяти...")
            del self.model
            self.model = None
        self.is_loaded = False
        gc.collect()
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except ImportError:
            pass

    def transcribe(self, audio_data: np.ndarray, duration: float, context: dict) -> str:
        if not self.is_loaded or self.model is None:
            self.load()

        initial_prompt = context.get("initial_prompt", "")
        filter_fn = context.get("filter_hallucinations")
        process_fn = context.get("process_segments_and_punctuation")

        segments, info = self.model.transcribe(
            audio_data,
            language="ru",
            beam_size=1,  # Greedy search
            vad_filter=True,
            condition_on_previous_text=False,
            initial_prompt=initial_prompt,
        )

        segments_list = list(segments)
        if filter_fn and process_fn:
            valid_segs = filter_fn(segments_list)
            text = process_fn(valid_segs, audio_data)
        else:
            text = " ".join(s.text.strip() for s in segments_list).strip()

        return text


class GigaAMEngine(BaseEngine):
    """Обертка для Sber GigaAM (v2_ctc) + Silero Punctuation."""

    def __init__(self, model_name="v2_ctc"):
        super().__init__("gigaam")
        self.model_name = model_name
        self.model = None
        self.apply_te = None

    def load(self):
        if self.is_loaded and self.model is not None and self.apply_te is not None:
            return

        import torch
        import gigaam

        logger.info(f"Загрузка Sber GigaAM ({self.model_name}) и Silero Punctuation...")
        t0 = time.time()

        # Обход weights_only=True для PyTorch 2.6 (чекпоинт Sber содержит OmegaConf cfg)
        orig_load = torch.load
        try:
            torch.load = lambda *args, **kwargs: orig_load(*args, **{**kwargs, "weights_only": False})
            self.model = gigaam.load_model(self.model_name)
        finally:
            torch.load = orig_load

        # Загрузка Silero Punctuation (100% offline через torch.package без обращений к сети)
        punc_model_path = os.path.join(os.path.dirname(__file__), "models", "silero_punc.pt")
        if os.path.exists(punc_model_path):
            from torch import package
            imp = package.PackageImporter(punc_model_path)
            te_model = imp.load_pickle("te_model", "model")
            self.apply_te = lambda text, lan="ru": te_model.enhance_text(text, lan)
        else:
            import silero
            _, _, _, _, self.apply_te = silero.silero_te()

        self.is_loaded = True
        logger.info(f"GigaAM + Silero успешно загружены за {time.time() - t0:.2f}s")

    def unload(self):
        if self.model is not None:
            logger.info("Выгрузка GigaAM из памяти...")
            try:
                self.model.to("cpu")
            except Exception:
                pass
            del self.model
            self.model = None
        if self.apply_te is not None:
            del self.apply_te
            self.apply_te = None
        self.is_loaded = False
        gc.collect()
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

    def _transcribe_chunk(self, chunk_audio: np.ndarray) -> str:
        """Прямой инференс фрагмента аудио через GigaAM без ffmpeg."""
        import torch

        if len(chunk_audio) == 0:
            return ""

        wav = torch.from_numpy(chunk_audio).to(self.model._device).to(self.model._dtype).unsqueeze(0)
        length = torch.full([1], wav.shape[-1], device=self.model._device)

        with torch.inference_mode():
            encoded, encoded_len = self.model.forward(wav, length)
            raw_text = self.model.decoding.decode(self.model.head, encoded, encoded_len)[0]
        return raw_text.strip()

    def transcribe(self, audio_data: np.ndarray, duration: float, context: dict) -> str:
        if not self.is_loaded or self.model is None or self.apply_te is None:
            self.load()

        # Порог максимальной длины одного прохода GigaAM (~22 сек при 16kHz)
        max_chunk_samples = 22 * 16000

        if len(audio_data) <= max_chunk_samples:
            raw_text = self._transcribe_chunk(audio_data)
        else:
            # Чанкование длинного аудио
            chunks = []
            start = 0
            while start < len(audio_data):
                end = min(start + max_chunk_samples, len(audio_data))
                chunk_text = self._transcribe_chunk(audio_data[start:end])
                if chunk_text:
                    chunks.append(chunk_text)
                start = end
            raw_text = " ".join(chunks).strip()

        if not raw_text:
            return ""

        # Восстановление пунктуации и заглавных букв через Silero TE
        try:
            punctuated_text = self.apply_te(raw_text, lan="ru")
        except Exception as te_err:
            logger.warning(f"Silero punctuation error: {te_err}")
            punctuated_text = raw_text

        # Применение голосовых знаков препинания и постобработки
        apply_spoken = context.get("apply_spoken_punctuation")
        apply_words = context.get("apply_word_corrections")
        remove_period = context.get("remove_trailing_period")

        text = punctuated_text
        if apply_spoken:
            text = apply_spoken(text)
        if apply_words:
            text = apply_words(text)
        if remove_period:
            text = remove_period(text)

        # Капитализация первого символа
        if text and text[0].islower():
            text = text[0].upper() + text[1:]

        return text.strip()


class EngineManager:
    """Менеджер движков с поддержкой горячего переключения, ленивой загрузки и Fallback."""

    def __init__(self, default_engine="whisper"):
        self.engines = {
            "whisper": WhisperEngine(),
            "gigaam": GigaAMEngine(),
        }
        self.current_engine_name = default_engine if default_engine in self.engines else "whisper"
        self._lock = None  # Инициализируется в рантайме threading.Lock

    def _get_lock(self):
        if self._lock is None:
            import threading
            self._lock = threading.Lock()
        return self._lock

    def get_current_engine(self) -> BaseEngine:
        return self.engines[self.current_engine_name]

    def set_engine(self, engine_name: str, force_reload=False) -> bool:
        """Переключение активного движка с освобождением VRAM."""
        with self._get_lock():
            if engine_name not in self.engines:
                logger.error(f"Неизвестный движок: {engine_name}")
                return False

            if engine_name == self.current_engine_name and not force_reload:
                # Если движок уже активен и загружен
                if self.engines[engine_name].is_loaded:
                    return True

            logger.info(f"Переключение движка: {self.current_engine_name} -> {engine_name}")

            # Выгружаем все остальные движки для соблюдения лимита VRAM (<3.2 GB)
            for name, engine in self.engines.items():
                if name != engine_name and engine.is_loaded:
                    engine.unload()

            self.current_engine_name = engine_name
            # Загружаем новый движок
            self.engines[engine_name].load()
            return True

    def toggle_engine(self) -> str:
        """Быстрое циклическое переключение (для хоткея)."""
        new_name = "gigaam" if self.current_engine_name == "whisper" else "whisper"
        self.set_engine(new_name)
        return new_name

    def transcribe_with_fallback(self, audio_data: np.ndarray, duration: float, context: dict, log_fn=None, notify_fn=None) -> str:
        """Транскрипция с автоматическим Bulletproof Fallback на Whisper при любых сбоях GigaAM."""
        curr_name = self.current_engine_name
        curr_engine = self.engines[curr_name]

        try:
            return curr_engine.transcribe(audio_data, duration, context)
        except Exception as e:
            if curr_name == "gigaam":
                msg = f"[FALLBACK] Сбой GigaAM ({e}). Автоматический откат на Whisper..."
                logger.error(msg)
                if log_fn:
                    log_fn(msg)
                if notify_fn:
                    notify_fn("Сбой GigaAM", "Переключение на Whisper...")

                # Выгружаем упавший GigaAM и запускаем надежный Whisper
                try:
                    curr_engine.unload()
                except Exception:
                    pass

                whisper_engine = self.engines["whisper"]
                whisper_engine.load()
                return whisper_engine.transcribe(audio_data, duration, context)
            else:
                # Если упал сам Whisper, пробрасываем ошибку выше для регистрации в whisper-history.log
                raise
