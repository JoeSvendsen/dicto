"""Лёгкий локальный ASR-движок на базе C API TinyASR и Silero VAD."""

from __future__ import annotations

import ctypes
import gc
import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Iterator, List, Optional, Union

import numpy as np

from dicto.asr.base import (
    DEFAULT_TINYASR_BEAM,
    DEFAULT_TINYASR_DIR,
    DEFAULT_TINYASR_LANGS,
    TranscriptSegment,
)
from dicto.audio.decode import decode_audio_to_pcm16k
from dicto.platform import PlatformAdapter, get_platform

logger = logging.getLogger("dicto.asr.tinyasr")
_PUNCT_SPACE_RE = re.compile(r"\s+([,.;:!?])")


def _normalize_threads(value: Any) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        logger.warning("Некорректное значение tinyasr_threads=%r; используется auto.", value)
        return None
    return value


def _normalize_beam(value: Any) -> int:
    if value is None:
        return DEFAULT_TINYASR_BEAM
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        logger.warning("Некорректное значение tinyasr_beam=%r; используется %s.", value, DEFAULT_TINYASR_BEAM)
        return DEFAULT_TINYASR_BEAM
    return value


def _words_chunk_to_segment(items: Any) -> Optional[TranscriptSegment]:
    if not isinstance(items, list) or not items:
        return None

    parts: List[str] = []
    first_start: Optional[float] = None
    last_end = 0.0

    for item in items:
        if not isinstance(item, dict):
            continue
        word = str(item.get("text", "")).strip()
        if not word:
            continue
        parts.append(word)
        start_val = float(item.get("start", 0.0))
        end_val = float(item.get("end", start_val))
        if first_start is None:
            first_start = start_val
        last_end = max(last_end, end_val)

    if not parts:
        return None

    merged_text = _PUNCT_SPACE_RE.sub(r"\1", " ".join(" ".join(parts).split()))
    if not merged_text:
        return None

    start_ts = first_start if first_start is not None else 0.0
    if last_end < start_ts:
        last_end = start_ts
    return TranscriptSegment(text=merged_text, start=start_ts, end=last_end, no_speech_prob=0.0)


def _bind_tinyasr_c_api(dll: ctypes.CDLL) -> None:
    if hasattr(dll, "tinyasr_version"):
        dll.tinyasr_version.argtypes = []
        dll.tinyasr_version.restype = ctypes.c_uint32

    dll.tinyasr_load.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
    ]
    dll.tinyasr_load.restype = ctypes.c_void_p

    dll.tinyasr_free.argtypes = [ctypes.c_void_p]
    dll.tinyasr_free.restype = None

    if hasattr(dll, "tinyasr_lang_count"):
        dll.tinyasr_lang_count.argtypes = [ctypes.c_void_p]
        dll.tinyasr_lang_count.restype = ctypes.c_uint32

    if hasattr(dll, "tinyasr_lang"):
        dll.tinyasr_lang.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        dll.tinyasr_lang.restype = ctypes.c_char_p

    dll.tinyasr_set_threads.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    dll.tinyasr_set_threads.restype = None

    dll.tinyasr_file_new.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_float),
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_uint32,
    ]
    dll.tinyasr_file_new.restype = ctypes.c_void_p

    dll.tinyasr_file_next.argtypes = [ctypes.c_void_p]
    dll.tinyasr_file_next.restype = ctypes.c_void_p

    dll.tinyasr_file_free.argtypes = [ctypes.c_void_p]
    dll.tinyasr_file_free.restype = None


class TinyAsrEngine:
    """Лёгкий локальный ASR-движок на базе нативной библиотеки TinyASR и Silero VAD."""

    def __init__(
        self,
        model_dir: Optional[Union[str, Path]] = None,
        threads: Optional[int] = None,
        langs: str = DEFAULT_TINYASR_LANGS,
        beam: int = DEFAULT_TINYASR_BEAM,
        platform: Optional[PlatformAdapter] = None,
    ):
        self.name = "tinyasr"
        self.model_dir = Path(model_dir) if model_dir is not None else DEFAULT_TINYASR_DIR
        self.threads = _normalize_threads(threads)
        self.langs = str(langs).strip() if isinstance(langs, str) and langs.strip() else DEFAULT_TINYASR_LANGS
        self.beam = _normalize_beam(beam)
        self._platform = platform
        self._dll: Optional[ctypes.CDLL] = None
        self._handle: Optional[int] = None
        self.is_loaded = False

    @property
    def model_label(self) -> str:
        return "TinyASR (en-ru-uk, VAD: Silero)"

    @staticmethod
    def _lib_name(platform: Optional[PlatformAdapter] = None) -> str:
        if platform is not None:
            return platform.shared_lib_filename("tinyasr")
        try:
            return get_platform().shared_lib_filename("tinyasr")
        except NotImplementedError:
            return "libtinyasr.so"

    @staticmethod
    def validate_artifacts(
        model_dir: Union[str, Path],
        platform: Optional[PlatformAdapter] = None,
    ) -> tuple[Path, Path, Path]:
        base_dir = Path(model_dir)
        lib_filename = TinyAsrEngine._lib_name(platform=platform)
        lib_path = base_dir / lib_filename
        model_path = base_dir / "en-ru-uk.tzf"
        vad_path = base_dir / "silero_vad.onnx"

        problems: List[str] = []
        for path in (lib_path, model_path, vad_path):
            if not path.exists() or not path.is_file():
                problems.append(f"не найден {path.name} ({path})")
            elif path.stat().st_size <= 0:
                problems.append(f"пустой файл {path.name} ({path})")

        if problems:
            raise FileNotFoundError("Отсутствуют или повреждены файлы TinyASR: " + "; ".join(problems))

        return lib_path, model_path, vad_path

    def _effective_threads(self) -> int:
        if self.threads is None:
            return min(4, os.cpu_count() or 1)
        return self.threads

    @staticmethod
    def _load_dll(dll_path: Path) -> ctypes.CDLL:
        if hasattr(os, "add_dll_directory"):
            with os.add_dll_directory(str(dll_path.parent)):
                dll = ctypes.CDLL(str(dll_path))
        else:
            dll = ctypes.CDLL(str(dll_path))
        _bind_tinyasr_c_api(dll)
        return dll

    def load(self) -> None:
        if self.is_loaded and self._handle:
            return

        dll_path, model_path, vad_path = self.validate_artifacts(self.model_dir, platform=self._platform)
        dll = self._load_dll(dll_path)

        logger.info("Загрузка модели TinyASR из %s...", self.model_dir)
        t0 = time.time()
        asr_bytes = model_path.read_bytes()
        vad_bytes = vad_path.read_bytes()
        err_buf = ctypes.create_string_buffer(512)
        try:
            handle = dll.tinyasr_load(
                asr_bytes, len(asr_bytes),
                vad_bytes, len(vad_bytes),
                err_buf, len(err_buf),
            )
        finally:
            del asr_bytes, vad_bytes

        if not handle:
            err_msg = err_buf.value.decode("utf-8", errors="replace").strip() or "неизвестная ошибка tinyasr_load"
            raise RuntimeError(f"Ошибка загрузки TinyASR: {err_msg}")

        effective_threads = self._effective_threads()
        try:
            dll.tinyasr_set_threads(handle, effective_threads)
        except Exception:
            try:
                dll.tinyasr_free(handle)
            except Exception:
                pass
            raise

        self._dll = dll
        self._handle = handle
        self.is_loaded = True
        logger.info("TinyASR загружен за %.2fs (threads=%d, langs=%s)", time.time() - t0, effective_threads, self.langs)

    def unload(self) -> None:
        handle = self._handle
        dll = self._dll
        self._handle = None
        self._dll = None
        self.is_loaded = False
        if handle and dll is not None:
            logger.info("Выгрузка TinyASR из памяти (tinyasr_free)...")
            try:
                dll.tinyasr_free(handle)
            except Exception as e:
                logger.warning("Ошибка при вызове tinyasr_free: %s", e)
        gc.collect()

    def _iter_tinyasr_segments(
        self,
        pcm: np.ndarray,
        langs: Optional[str] = None,
        beam: Optional[int] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> Iterator[TranscriptSegment]:
        if pcm is None or pcm.size == 0:
            return

        if not self.is_loaded or not self._handle or self._dll is None:
            self.load()

        pcm_contig = np.ascontiguousarray(pcm, dtype=np.float32)
        if pcm_contig.ndim > 1:
            pcm_contig = np.ascontiguousarray(pcm_contig.reshape(-1), dtype=np.float32)

        langs_bytes = (langs if langs is not None else self.langs).encode("utf-8")
        beam_val = self.beam if beam is None else _normalize_beam(beam)
        dll = self._dll
        handle = self._handle

        f_handle = dll.tinyasr_file_new(
            handle,
            pcm_contig.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
            pcm_contig.size,
            langs_bytes,
            beam_val,
        )
        if not f_handle:
            del pcm_contig
            raise RuntimeError("tinyasr_file_new вернул NULL")

        try:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    break
                ptr = dll.tinyasr_file_next(f_handle)
                if not ptr:
                    break
                raw_json = ctypes.string_at(ptr).decode("utf-8", errors="replace")
                chunk_items = json.loads(raw_json)
                seg = _words_chunk_to_segment(chunk_items)
                if seg is not None:
                    yield seg
        finally:
            try:
                dll.tinyasr_file_free(f_handle)
            finally:
                del pcm_contig

    def transcribe(self, audio_data: np.ndarray, duration: float, context: Optional[dict] = None) -> str:
        if not self.is_loaded or not self._handle:
            self.load()

        context = context or {}
        filter_fn = context.get("filter_hallucinations")
        process_fn = context.get("process_segments_and_punctuation")

        pcm = (
            np.asarray(audio_data, dtype=np.float32).reshape(-1)
            if audio_data is not None
            else np.zeros(0, dtype=np.float32)
        )
        gen = self._iter_tinyasr_segments(pcm)
        try:
            segments_list = list(gen)
        finally:
            gen.close()

        if filter_fn:
            segments_list = list(filter_fn(segments_list))
        if process_fn:
            return process_fn(segments_list, audio_data)
        return " ".join(s.text.strip() for s in segments_list if s.text.strip()).strip()

    def transcribe_file_segments(
        self,
        file_path: str,
        vad_filter: bool = True,
        language: str = "ru",
        cancel_event: Optional[threading.Event] = None,
    ) -> tuple[Iterator[TranscriptSegment], float]:
        if not self.is_loaded or not self._handle:
            self.load()

        if not vad_filter:
            logger.info("TinyASR использует встроенный Silero VAD; параметр vad_filter=False игнорируется.")

        pcm, total_duration = decode_audio_to_pcm16k(file_path, cancel_event=cancel_event)
        if pcm.size == 0:
            return iter(()), 0.0

        return self._iter_tinyasr_segments(pcm, langs=self.langs, beam=self.beam, cancel_event=cancel_event), total_duration
