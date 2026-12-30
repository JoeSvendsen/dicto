"""Синтезатор мягких тактильных звуковых сигналов Dicto (профиль Velvet Tap)."""

from __future__ import annotations

from functools import lru_cache
import io
import wave

import numpy as np

from dicto.platform.base import SoundCue

SAMPLE_RATE = 44100


def _to_wav_bytes(samples: np.ndarray, gain: float = 0.78, pre_wake_sec: float = 0.035) -> bytes:
    """Кодирует float32 [-1..1] в 16-bit PCM WAV в памяти с защитой от щелчков и BT-пробуждением."""
    s = np.clip(samples, -1.0, 1.0).astype(np.float32)
    edge = min(int(SAMPLE_RATE * 0.003), len(s) // 4)
    if edge > 0:
        s[:edge] *= np.linspace(0.0, 1.0, edge, dtype=np.float32)
        s[-edge:] *= np.linspace(1.0, 0.0, edge, dtype=np.float32)
    # Короткая пре-подложка будит Bluetooth-наушники (A2DP) до начала короткого тактильного клика
    if pre_wake_sec > 0:
        wake = np.zeros(int(SAMPLE_RATE * pre_wake_sec), dtype=np.float32)
        s = np.concatenate([wake, s])
    pcm = (s * 32767.0 * gain).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def _velvet_glide(f0: float, f1: float, dur: float, decay: float = 38.0, harm2: float = 0.05) -> np.ndarray:
    """Генерирует короткий бархатный тактильный импульс с плавным изменением тона."""
    n = max(1, int(SAMPLE_RATE * dur))
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float64)
    freqs = f0 * ((f1 / f0) ** (t / max(dur, 1e-6)))
    phase = 2.0 * np.pi * np.cumsum(freqs) / SAMPLE_RATE
    env = (1.0 - np.exp(-t / 0.005)) * np.exp(-t * decay)
    sig = np.sin(phase) + harm2 * np.sin(2.0 * phase) * np.exp(-t * decay * 1.5)
    return (sig * env).astype(np.float32)


def _concat_with_gap(parts: list[np.ndarray], gap_sec: float = 0.025) -> np.ndarray:
    gap = np.zeros(int(SAMPLE_RATE * gap_sec), dtype=np.float32)
    out = parts[0]
    for p in parts[1:]:
        out = np.concatenate([out, gap, p])
    return out


@lru_cache(maxsize=16)
def get_cue_wav_bytes(cue: SoundCue) -> bytes:
    """Возвращает кэшированные WAV-байты для указанного звукового события (стиль Velvet Tap)."""
    if cue == SoundCue.RECORD_START:
        sig = _velvet_glide(260.0, 440.0, 0.070, decay=28.0, harm2=0.07)
        return _to_wav_bytes(sig, gain=0.78)
    if cue == SoundCue.RECORD_STOP:
        sig = _velvet_glide(380.0, 220.0, 0.065, decay=30.0, harm2=0.06)
        return _to_wav_bytes(sig, gain=0.75)
    if cue == SoundCue.VOICE_EDIT_START:
        p1 = _velvet_glide(280.0, 440.0, 0.055, decay=32.0, harm2=0.07)
        p2 = _velvet_glide(390.0, 540.0, 0.060, decay=30.0, harm2=0.07)
        return _to_wav_bytes(_concat_with_gap([p1, p2], gap_sec=0.020), gain=0.75)
    if cue == SoundCue.AI_LOOKUP_START:
        p1 = _velvet_glide(320.0, 490.0, 0.055, decay=32.0, harm2=0.07)
        p2 = _velvet_glide(460.0, 620.0, 0.062, decay=28.0, harm2=0.07)
        return _to_wav_bytes(_concat_with_gap([p1, p2], gap_sec=0.020), gain=0.75)
    if cue == SoundCue.READY:
        sig = _velvet_glide(320.0, 520.0, 0.075, decay=25.0, harm2=0.07)
        return _to_wav_bytes(sig, gain=0.65)
    if cue == SoundCue.SUCCESS:
        sig = _velvet_glide(400.0, 560.0, 0.065, decay=28.0, harm2=0.06)
        return _to_wav_bytes(sig, gain=0.65)
    if cue == SoundCue.WARNING:
        sig = _velvet_glide(220.0, 165.0, 0.095, decay=22.0, harm2=0.05)
        return _to_wav_bytes(sig, gain=0.72)
    # SoundCue.ERROR и прочие
    p1 = _velvet_glide(200.0, 150.0, 0.075, decay=24.0, harm2=0.06)
    p2 = _velvet_glide(175.0, 130.0, 0.085, decay=22.0, harm2=0.06)
    return _to_wav_bytes(_concat_with_gap([p1, p2], gap_sec=0.025), gain=0.75)
