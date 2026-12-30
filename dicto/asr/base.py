"""Общие контракты и константы движков распознавания речи (ASR)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Optional, Protocol

import numpy as np

from dicto.constants import (
    ALLOWED_WHISPER_MODELS,
    DEFAULT_ENGINE_NAME,
    DEFAULT_LANGUAGE,
    DEFAULT_TINYASR_BEAM,
    DEFAULT_TINYASR_LANGS,
    DEFAULT_WHISPER_MODEL,
    SUPPORTED_ENGINES,
    TINYASR_SAMPLE_RATE,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_TINYASR_DIR = PROJECT_ROOT / "models" / "tinyasr"


@dataclass
class TranscriptSegment:
    """Единый контракт сегмента для фильтров галлюцинаций, пунктуации и file_transcriber."""

    text: str
    start: float
    end: float
    no_speech_prob: float = 0.0


class ASREngine(Protocol):
    name: str
    is_loaded: bool

    @property
    def model_label(self) -> str: ...

    def load(self) -> None: ...

    def unload(self) -> None: ...

    def transcribe(self, audio_data: np.ndarray, duration: float, context: Optional[dict] = None) -> str: ...

    def transcribe_file_segments(
        self,
        file_path: str,
        vad_filter: bool = True,
        language: str = DEFAULT_LANGUAGE,
        cancel_event: Optional[Any] = None,
    ) -> tuple[Iterator[Any], float]: ...


__all__ = [
    "ALLOWED_WHISPER_MODELS",
    "ASREngine",
    "DEFAULT_ENGINE_NAME",
    "DEFAULT_LANGUAGE",
    "DEFAULT_TINYASR_BEAM",
    "DEFAULT_TINYASR_DIR",
    "DEFAULT_TINYASR_LANGS",
    "DEFAULT_WHISPER_MODEL",
    "SUPPORTED_ENGINES",
    "TINYASR_SAMPLE_RATE",
    "TranscriptSegment",
]
