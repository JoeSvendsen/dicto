"""Подсистема распознавания речи (ASR) Dicto."""

from dicto.asr.base import (
    ALLOWED_WHISPER_MODELS,
    ASREngine,
    DEFAULT_ENGINE_NAME,
    DEFAULT_LANGUAGE,
    DEFAULT_TINYASR_BEAM,
    DEFAULT_TINYASR_DIR,
    DEFAULT_TINYASR_LANGS,
    DEFAULT_WHISPER_MODEL,
    SUPPORTED_ENGINES,
    TINYASR_SAMPLE_RATE,
    TranscriptSegment,
)
from dicto.asr.manager import EngineManager, create_engine, load_engine_with_fallback, resolve_asr_config
from dicto.asr.tinyasr import TinyAsrEngine
from dicto.asr.whisper import WhisperEngine

__all__ = [
    "ALLOWED_WHISPER_MODELS",
    "ASREngine",
    "DEFAULT_ENGINE_NAME",
    "DEFAULT_LANGUAGE",
    "DEFAULT_TINYASR_BEAM",
    "DEFAULT_TINYASR_DIR",
    "DEFAULT_TINYASR_LANGS",
    "DEFAULT_WHISPER_MODEL",
    "EngineManager",
    "SUPPORTED_ENGINES",
    "TINYASR_SAMPLE_RATE",
    "TinyAsrEngine",
    "TranscriptSegment",
    "WhisperEngine",
    "create_engine",
    "load_engine_with_fallback",
    "resolve_asr_config",
]
