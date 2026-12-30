"""Декодирование медиафайлов в моно PCM float32 16 кГц через PyAV."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, List, Optional, Union

import numpy as np

from dicto.constants import TINYASR_SAMPLE_RATE


def decode_audio_to_pcm16k(
    file_path: Union[str, Path],
    cancel_event: Optional[threading.Event] = None,
) -> tuple[np.ndarray, float]:
    """Декодирует аудио/видеофайл через PyAV со сбросом хвоста resample(None)."""
    import av

    chunks: List[np.ndarray] = []
    with av.open(str(file_path)) as container:
        if not container.streams.audio:
            raise ValueError(f"Аудиодорожка не найдена в файле: {file_path}")

        audio_stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=TINYASR_SAMPLE_RATE)

        def _collect_resampled(resampled_obj: Any) -> None:
            if resampled_obj is None:
                return
            frames = resampled_obj if isinstance(resampled_obj, (list, tuple)) else [resampled_obj]
            for rf in frames:
                arr = rf.to_ndarray()
                if arr is None or arr.size == 0:
                    continue
                chunks.append(np.asarray(arr, dtype=np.float32).reshape(-1))

        for frame in container.decode(audio_stream):
            if cancel_event is not None and cancel_event.is_set():
                chunks.clear()
                return np.zeros(0, dtype=np.float32), 0.0
            _collect_resampled(resampler.resample(frame))

        if cancel_event is not None and cancel_event.is_set():
            chunks.clear()
            return np.zeros(0, dtype=np.float32), 0.0
        _collect_resampled(resampler.resample(None))

    if not chunks:
        return np.zeros(0, dtype=np.float32), 0.0

    pcm = np.ascontiguousarray(np.concatenate(chunks, axis=0), dtype=np.float32)
    chunks.clear()
    if pcm.size == 0:
        return np.zeros(0, dtype=np.float32), 0.0

    duration = float(pcm.size) / float(TINYASR_SAMPLE_RATE)
    return pcm, duration
