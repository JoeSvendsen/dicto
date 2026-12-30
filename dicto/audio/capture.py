"""Акустическая подготовка аудиопотока (fade-out, tail padding, RMS-уровень)."""

from __future__ import annotations

import numpy as np

from dicto.constants import TINYASR_SAMPLE_RATE


def apply_tail_fade_and_padding(
    audio_raw: np.ndarray,
    sample_rate: int = TINYASR_SAMPLE_RATE,
    fade_samples: int = 160,
    pad_sec: float = 0.25,
) -> np.ndarray:
    """Применяет линейный Fade-Out (C0-непрерывность) и добавляет тишину в хвост."""
    if len(audio_raw) == 0:
        return np.zeros(int(sample_rate * pad_sec), dtype=np.float32)

    audio_copy = audio_raw.copy().astype(np.float32)
    fade_len = min(fade_samples, len(audio_copy))
    if fade_len > 0:
        fade_curve = np.linspace(1.0, 0.0, fade_len, dtype=np.float32)
        audio_copy[-fade_len:] = audio_copy[-fade_len:] * fade_curve

    tail_padding = np.zeros(int(sample_rate * pad_sec), dtype=np.float32)
    return np.concatenate([audio_copy, tail_padding])


def compute_rms_level(chunk: np.ndarray) -> float:
    """Вычисляет нормализованный RMS-уровень сигнала для индикатора записи."""
    if chunk is None or chunk.size == 0:
        return 0.0
    return float(min(1.0, np.sqrt(np.mean(np.square(chunk, dtype=np.float32))) * 8.0))
