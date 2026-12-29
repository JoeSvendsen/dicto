"""Модульные тесты TinyAsrEngine, WhisperEngine, resolve_asr_config и load_engine_with_fallback."""

import ctypes
import json
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest

import asr_engines


class FakeTinyDll:
    def __init__(self, chunks=None, fail_load=False, mutate_buf=False, fail_set_threads=False):
        self.chunks = list(chunks or [])
        self.fail_load = fail_load
        self.mutate_buf = mutate_buf
        self.fail_set_threads = fail_set_threads
        self.load_calls = []
        self.thread_calls = []
        self.file_new_calls = []
        self.file_free_calls = []
        self.free_calls = []
        self._chunk_idx = 0
        self._buf = ctypes.create_string_buffer(2048)

        self.tinyasr_load = self._load
        self.tinyasr_free = self._free
        self.tinyasr_set_threads = self._set_threads
        self.tinyasr_file_new = self._file_new
        self.tinyasr_file_next = self._file_next
        self.tinyasr_file_free = self._file_free

    def _load(self, asr_ptr, asr_len, vad_ptr, vad_len, err_buf, err_len):
        self.load_calls.append((bytes(asr_ptr[:asr_len]), bytes(vad_ptr[:vad_len])))
        if self.fail_load:
            err_buf.value = b"corrupted model"
            return None
        return 101

    def _free(self, handle):
        self.free_calls.append(handle)

    def _set_threads(self, handle, threads):
        if self.fail_set_threads:
            raise RuntimeError("set_threads failed")
        self.thread_calls.append((handle, threads))

    def _file_new(self, handle, pcm_ptr, n, langs, beam):
        self.file_new_calls.append((handle, int(n), langs, beam))
        self._chunk_idx = 0
        return 202

    def _file_next(self, f_handle):
        if self._chunk_idx >= len(self.chunks):
            if self.mutate_buf:
                raw = b"CORRUPTED_AFTER_EOF"
                ctypes.memmove(self._buf, raw + b"\x00", len(raw) + 1)
            return None
        payload = json.dumps(self.chunks[self._chunk_idx], ensure_ascii=False).encode("utf-8")
        self._chunk_idx += 1
        if self.mutate_buf:
            ctypes.memmove(self._buf, payload + b"\x00", len(payload) + 1)
            return ctypes.addressof(self._buf)
        return ctypes.c_char_p(payload)

    def _file_free(self, f_handle):
        self.file_free_calls.append(f_handle)


def _create_dummy_artifacts(base_dir: Path) -> Path:
    base_dir.mkdir(parents=True, exist_ok=True)
    (base_dir / "tinyasr.dll").write_bytes(b"dll")
    (base_dir / "en-ru-uk.tzf").write_bytes(b"tzf-weights")
    (base_dir / "silero_vad.onnx").write_bytes(b"vad-weights")
    return base_dir


def test_public_exports_match_verify_whisper_engine_contract():
    assert hasattr(asr_engines, "engine")
    assert hasattr(asr_engines, "WhisperEngine")
    assert not hasattr(asr_engines, "GigaAMEngine")
    assert not hasattr(asr_engines, "EngineManager")
    assert not hasattr(asr_engines, "BaseEngine")


def test_resolve_asr_config_defaults_and_explicit_threads():
    cfg = {}
    resolved = asr_engines.resolve_asr_config(cfg)
    assert cfg == {}
    assert resolved["engine"] == "tinyasr"
    assert resolved["tinyasr_dir"] == asr_engines.DEFAULT_TINYASR_DIR
    assert resolved["tinyasr_threads"] is None
    assert resolved["tinyasr_langs"] == "ru,en"
    assert resolved["tinyasr_beam"] == 0

    assert asr_engines.resolve_asr_config({"asr": {"tinyasr_threads": 0}})["tinyasr_threads"] == 0
    assert asr_engines.resolve_asr_config({"asr": {"tinyasr_threads": 1}})["tinyasr_threads"] == 1
    assert asr_engines.resolve_asr_config({"asr": {"tinyasr_threads": -3}})["tinyasr_threads"] is None
    assert asr_engines.resolve_asr_config({"asr": {"tinyasr_threads": True}})["tinyasr_threads"] is None
    assert asr_engines.resolve_asr_config({"asr": {"engine": "unknown"}})["engine"] == "tinyasr"


def test_tinyasr_load_unload_threads_and_no_model_attr(tmp_path, monkeypatch):
    art_dir = _create_dummy_artifacts(tmp_path / "tinyasr")
    fake_dll = FakeTinyDll()
    monkeypatch.setattr(asr_engines.TinyAsrEngine, "_load_dll", staticmethod(lambda _: fake_dll))
    monkeypatch.setattr(asr_engines.os, "cpu_count", lambda: 8)

    eng = asr_engines.TinyAsrEngine(model_dir=art_dir, threads=None)
    assert not hasattr(eng, "model")
    eng.load()

    assert eng.is_loaded and eng._handle == 101
    assert fake_dll.load_calls == [(b"tzf-weights", b"vad-weights")]
    assert fake_dll.thread_calls == [(101, 4)]
    assert not hasattr(eng, "asr_bytes") and not hasattr(eng, "vad_bytes")

    eng.unload()
    assert fake_dll.free_calls == [101]
    assert eng._handle is None and not eng.is_loaded

    fake_dll_zero = FakeTinyDll()
    monkeypatch.setattr(asr_engines.TinyAsrEngine, "_load_dll", staticmethod(lambda _: fake_dll_zero))
    eng_zero = asr_engines.TinyAsrEngine(model_dir=art_dir, threads=0)
    eng_zero.load()
    assert fake_dll_zero.thread_calls == [(101, 0)]
    eng_zero.unload()


def test_tinyasr_load_frees_handle_if_set_threads_fails(tmp_path, monkeypatch):
    art_dir = _create_dummy_artifacts(tmp_path / "tinyasr")
    fake_dll = FakeTinyDll(fail_set_threads=True)
    monkeypatch.setattr(asr_engines.TinyAsrEngine, "_load_dll", staticmethod(lambda _: fake_dll))

    eng = asr_engines.TinyAsrEngine(model_dir=art_dir)
    with pytest.raises(RuntimeError, match="set_threads failed"):
        eng.load()
    assert fake_dll.free_calls == [101]
    assert not eng.is_loaded and eng._handle is None


def test_tinyasr_missing_or_empty_artifact_raises(tmp_path):
    art_dir = _create_dummy_artifacts(tmp_path / "tinyasr")
    (art_dir / "en-ru-uk.tzf").write_bytes(b"")
    with pytest.raises(FileNotFoundError, match="en-ru-uk.tzf"):
        asr_engines.TinyAsrEngine.validate_artifacts(art_dir)


def test_tinyasr_transcribe_merges_words_copies_strings_and_frees_on_error(tmp_path, monkeypatch):
    art_dir = _create_dummy_artifacts(tmp_path / "tinyasr")
    chunks = [
        [
            {"text": "Привет", "start": 0.1, "end": 0.4},
            {"text": ",", "start": 0.4, "end": 0.45},
            {"text": "world", "start": 0.5, "end": 0.9},
        ],
        [],
        [
            {"text": "Вторая", "start": 1.2, "end": 1.5},
            {"text": "фраза.", "start": 1.55, "end": 2.0},
        ],
    ]
    fake_dll = FakeTinyDll(chunks=chunks, mutate_buf=True)
    monkeypatch.setattr(asr_engines.TinyAsrEngine, "_load_dll", staticmethod(lambda _: fake_dll))

    eng = asr_engines.TinyAsrEngine(model_dir=art_dir)
    eng.load()

    captured = []

    def filter_fn(segs):
        captured.extend(segs)
        return segs

    def process_fn(segs, audio):
        return " | ".join(f"{s.text}@{s.start:.1f}-{s.end:.1f}" for s in segs)

    audio = np.ones(1600, dtype=np.float32) * 0.1
    result = eng.transcribe(
        audio,
        duration=0.1,
        context={"filter_hallucinations": filter_fn, "process_segments_and_punctuation": process_fn},
    )
    assert len(captured) == 2
    assert captured[0] == asr_engines.TranscriptSegment(text="Привет, world", start=0.1, end=0.9, no_speech_prob=0.0)
    assert captured[1] == asr_engines.TranscriptSegment(text="Вторая фраза.", start=1.2, end=2.0, no_speech_prob=0.0)
    assert "Привет, world@0.1-0.9 | Вторая фраза.@1.2-2.0" == result
    assert fake_dll.file_free_calls == [202]

    assert eng.transcribe(np.zeros(0, dtype=np.float32), duration=0.0, context=None) == ""
    assert len(fake_dll.file_new_calls) == 1

    def boom_filter(segs):
        raise RuntimeError("filter crash")

    with pytest.raises(RuntimeError, match="filter crash"):
        eng.transcribe(audio, duration=0.1, context={"filter_hallucinations": boom_filter, "process_segments_and_punctuation": process_fn})
    assert fake_dll.file_free_calls == [202, 202]


def test_whisper_unload_clears_cuda_cache_only_for_cuda(monkeypatch):
    empty_cache = MagicMock()
    fake_torch = types.SimpleNamespace(
        cuda=types.SimpleNamespace(
            is_available=lambda: True,
            empty_cache=empty_cache,
        )
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)

    w_cuda = asr_engines.WhisperEngine(device="cuda")
    w_cuda.model = MagicMock()
    w_cuda.is_loaded = True
    w_cuda.unload()
    assert w_cuda.model is None and not w_cuda.is_loaded
    empty_cache.assert_called_once()

    def forbidden():
        raise AssertionError("CPU unload не должен обращаться к CUDA")

    monkeypatch.setitem(
        sys.modules,
        "torch",
        types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=forbidden, empty_cache=forbidden)),
    )
    w_cpu = asr_engines.WhisperEngine(device="cpu")
    w_cpu.model = MagicMock()
    w_cpu.is_loaded = True
    w_cpu.unload()
    assert w_cpu.model is None and not w_cpu.is_loaded


def test_create_engine_and_fallback_without_config_mutation(tmp_path, monkeypatch):
    assert isinstance(asr_engines.create_engine({}), asr_engines.TinyAsrEngine)
    w = asr_engines.create_engine({"asr": {"engine": "whisper"}, "whisper": {"model_size": "tiny", "device": "cpu", "compute_type": "int8"}})
    assert isinstance(w, asr_engines.WhisperEngine)
    assert (w.model_size, w.device, w.compute_type) == ("tiny", "cpu", "int8")

    err_log = tmp_path / "whisper-error.log"
    err_log.write_text("OLD_LOG_LINE\n", encoding="utf-8")
    cfg = {"asr": {"engine": "tinyasr", "tinyasr_dir": str(tmp_path / "missing")}}
    fb_called = []

    class FakeWhisper:
        def __init__(self, **kwargs):
            self.name = "whisper"
            self.is_loaded = False
        def load(self):
            self.is_loaded = True
        def unload(self):
            self.is_loaded = False

    monkeypatch.setattr(asr_engines, "WhisperEngine", FakeWhisper)
    loaded = asr_engines.load_engine_with_fallback(cfg, error_log_path=err_log, on_fallback=fb_called.append)
    assert loaded.name == "whisper"
    assert cfg["asr"]["engine"] == "tinyasr"
    assert len(fb_called) == 1
    log_text = err_log.read_text(encoding="utf-8")
    assert "OLD_LOG_LINE" in log_text
    assert "ASR-LOAD-ERROR" in log_text
