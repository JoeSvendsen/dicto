"""Тесты PyAV (resample(None), без аудиопотока, pcm.size==0) и диспетчеризации file_transcriber."""

import sys
import threading
import types

import numpy as np
import pytest

import asr_engines
from file_transcriber import transcribe_file


class _FakeFrame:
    def __init__(self, data: np.ndarray):
        self._data = data
    def to_ndarray(self):
        return self._data


class _FakeResampler:
    def __init__(self, format, layout, rate, return_list=False):
        self.tail = []
        self.flush_called = False
        self.return_list = return_list

    def resample(self, frame):
        if frame is None:
            self.flush_called = True
            return list(self.tail) if self.return_list else (self.tail[0] if self.tail else None)
        arr = frame.to_ndarray()
        mid = len(arr) // 2
        if mid > 0:
            self.tail.append(_FakeFrame(arr[mid:]))
            out = _FakeFrame(arr[:mid])
            return [out] if self.return_list else out
        return [] if self.return_list else frame


def _install_fake_av(monkeypatch, frames, has_audio=True, return_list=False):
    holder = {}

    class _FakeContainer:
        def __init__(self, path):
            self.streams = types.SimpleNamespace(audio=[object()] if has_audio else [])
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def decode(self, stream):
            return iter(frames)

    def _make_resampler(format, layout, rate):
        r = _FakeResampler(format, layout, rate, return_list=return_list)
        holder["resampler"] = r
        return r

    fake_av = types.SimpleNamespace(open=_FakeContainer, AudioResampler=_make_resampler)
    monkeypatch.setitem(sys.modules, "av", fake_av)
    return holder


def test_decode_audio_flushes_resampler_tail_and_handles_list_return(monkeypatch):
    src = [_FakeFrame(np.array([1.0, 2.0, 3.0, 4.0], dtype=np.float32))]
    holder = _install_fake_av(monkeypatch, src, has_audio=True, return_list=True)

    pcm, duration = asr_engines._decode_audio_to_pcm16k("dummy.mp4")
    assert holder["resampler"].flush_called is True
    assert pcm.dtype == np.float32
    assert list(pcm) == [1.0, 2.0, 3.0, 4.0]
    assert duration == pytest.approx(4 / 16000.0)


def test_decode_audio_raises_value_error_without_audio_stream(monkeypatch):
    _install_fake_av(monkeypatch, [], has_audio=False)
    with pytest.raises(ValueError, match="Аудиодорожка не найдена"):
        asr_engines._decode_audio_to_pcm16k("video_only.mp4")


def test_decode_audio_empty_pcm_does_not_crash_or_call_tinyasr_file_new(monkeypatch):
    _install_fake_av(monkeypatch, [], has_audio=True)
    eng = asr_engines.TinyAsrEngine()
    eng.is_loaded = True
    eng._handle = 1
    called = []
    eng._iter_tinyasr_segments = lambda *a, **kw: called.append(True)

    segs, duration = eng.transcribe_file_segments("silent.wav")
    assert list(segs) == []
    assert duration == 0.0
    assert called == []


def test_transcribe_file_dispatches_tinyasr_without_model_attr_and_closes_generator(tmp_path):
    media = tmp_path / "meeting.mp4"
    media.write_bytes(b"video")
    closed = []

    class FakeTinyEngine:
        name = "tinyasr"
        model_label = "TinyASR (en-ru-uk, VAD: Silero)"

        def transcribe_file_segments(self, file_path, vad_filter=True, language="ru", cancel_event=None):
            def _gen():
                try:
                    yield asr_engines.TranscriptSegment("Привет мир", 0.0, 2.0)
                    yield asr_engines.TranscriptSegment("Hello world", 2.5, 4.0)
                finally:
                    closed.append(True)
            return _gen(), 4.0

    lock = threading.Lock()
    res = transcribe_file(FakeTinyEngine(), str(media), model_lock=lock)
    assert res["status"] == "completed"
    assert res["segment_count"] == 2
    assert closed == [True]

    md_text = (tmp_path / "meeting_транскрибация.md").read_text(encoding="utf-8")
    assert "- **Модель:** TinyASR (en-ru-uk, VAD: Silero)" in md_text
    assert "[00:00:00 - 00:00:02] Привет мир" in md_text
    assert "[00:00:02 - 00:00:04] Hello world" in md_text


def test_transcribe_file_uses_whisper_engine_label(tmp_path):
    media = tmp_path / "call.mp3"
    media.write_bytes(b"audio")

    class FakeWhisperEngine:
        name = "whisper"
        model_label = "faster-whisper (large-v3-turbo, cuda)"

        def transcribe_file_segments(self, file_path, vad_filter=True, language="ru", cancel_event=None):
            return iter([asr_engines.TranscriptSegment("Тест", 0.0, 1.0)]), 1.0

    res = transcribe_file(FakeWhisperEngine(), str(media))
    assert res["status"] == "completed"
    md_text = (tmp_path / "call_транскрибация.md").read_text(encoding="utf-8")
    assert "- **Модель:** faster-whisper (large-v3-turbo, cuda)" in md_text
