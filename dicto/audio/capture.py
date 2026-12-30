"""Акустическая подготовка аудиопотока (нормализация, fade-out, tail padding, RMS-уровень)."""

from __future__ import annotations

import numpy as np

from dicto.constants import TINYASR_SAMPLE_RATE


def normalize_speech_level(
    audio_raw: np.ndarray,
    *,
    target_peak: float = 0.5,
    min_speech_peak: float = 0.003,
    max_gain: float = 20.0,
) -> tuple[np.ndarray, float]:
    """Удаляет DC-смещение и мягко усиливает тихую речь, не поднимая пустой фоновый шум."""
    if audio_raw is None or len(audio_raw) == 0:
        return np.zeros(0, dtype=np.float32), 1.0

    audio = np.asarray(audio_raw, dtype=np.float32).reshape(-1).copy()
    audio -= float(np.mean(audio))
    peak = float(np.max(np.abs(audio)))

    if peak < min_speech_peak or peak >= target_peak:
        return audio, 1.0

    gain = min(float(max_gain), float(target_peak) / peak)
    normalized = np.clip(audio * gain, -0.98, 0.98).astype(np.float32)
    return normalized, gain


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
