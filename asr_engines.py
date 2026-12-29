"""
ASR Engines Module for whisper-type
===================================
Инференс распознавания речи на базе TinyASR (C API) и OpenAI Whisper (faster-whisper).
"""

import os
import gc
import re
import json
import time
import ctypes
import logging
import threading
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, List, Callable, Any, Iterator, Union
import numpy as np

# Настройка логирования
logger = logging.getLogger("whisper_engines")

DEFAULT_ENGINE_NAME = "tinyasr"
SUPPORTED_ENGINES = ("tinyasr", "whisper")
DEFAULT_TINYASR_DIR = Path(__file__).resolve().parent / "models" / "tinyasr"
DEFAULT_TINYASR_LANGS = "ru,en"
DEFAULT_TINYASR_BEAM = 0
TINYASR_SAMPLE_RATE = 16000
_PUNCT_SPACE_RE = re.compile(r"\s+([,.;:!?])")


@dataclass
class TranscriptSegment:
    """Единый контракт сегмента для filter_hallucinations, пунктуации и file_transcriber."""
    text: str
    start: float
    end: float
    no_speech_prob: float = 0.0


def _normalize_threads(value: Any) -> Optional[int]:
    """Сохраняет явные целые значения (вкл. 0 и 1); некорректные сбрасывает в None (auto)."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        logger.warning(f"Некорректное значение tinyasr_threads={value!r}; используется auto.")
        return None
    return value


def _normalize_beam(value: Any) -> int:
    """Нормализует параметр beam (0 = дефолт библиотеки)."""
    if value is None:
        return DEFAULT_TINYASR_BEAM
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        logger.warning(f"Некорректное значение tinyasr_beam={value!r}; используется {DEFAULT_TINYASR_BEAM}.")
        return DEFAULT_TINYASR_BEAM
    return value


def _append_error_log(error_log_path: Optional[Union[str, Path]], message: str) -> None:
    """Дописывает ошибку с таймстампом в журнал (режим append)."""
    if error_log_path is None:
        return
    try:
        path = Path(error_log_path)
        timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"\n[{timestamp}] {message}\n")
    except Exception as log_err:
        logger.warning(f"Не удалось записать ошибку в {error_log_path}: {log_err}")


def _words_chunk_to_segment(items: Any) -> Optional[TranscriptSegment]:
    """Собирает массив слов одного чанка tinyasr_file_next() в один сегмент-фразу."""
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

    merged_text = " ".join(" ".join(parts).split())
    merged_text = _PUNCT_SPACE_RE.sub(r"\1", merged_text)
    if not merged_text:
        return None

    start_ts = first_start if first_start is not None else 0.0
    if last_end < start_ts:
        last_end = start_ts
    return TranscriptSegment(text=merged_text, start=start_ts, end=last_end, no_speech_prob=0.0)


def _decode_audio_to_pcm16k(
    file_path: Union[str, Path],
    cancel_event: Optional[threading.Event] = None,
) -> tuple[np.ndarray, float]:
    """Декодирует аудио/видеофайл через PyAV в моно PCM float32 16 кГц (со сбросом хвоста resample(None))."""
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

        # Обязательный сброс буферизованного хвоста ресемплера (D-07)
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


def _bind_tinyasr_c_api(dll: ctypes.CDLL) -> None:
    """Привязывает сигнатуры C API tinyasr (сверенные с include/tinyasr.h)."""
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


class WhisperEngine:
    """Чистый движок инференса OpenAI Whisper через CTranslate2 (faster-whisper)."""

    def __init__(self, model_size: str = "large-v3-turbo", device: str = "cuda", compute_type: str = "int8_float16"):
        self.name = "whisper"
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self.model = None
        self.is_loaded = False

    @property
    def model_label(self) -> str:
        return f"faster-whisper ({self.model_size}, {self.device})"

    def load(self) -> None:
        """Инициализация модели WhisperModel с аппаратным CUDA fallback на CPU при сбоях (D-02)."""
        if self.is_loaded and self.model is not None:
            return

        from faster_whisper import WhisperModel

        logger.info(f"Загрузка модели Whisper ({self.model_size}) на {self.device} [{self.compute_type}]...")
        t0 = time.time()
        try:
            self.model = WhisperModel(
                self.model_size,
                device=self.device,
                compute_type=self.compute_type,
            )
            self.is_loaded = True
            logger.info(f"Whisper загружен на {self.device} за {time.time() - t0:.2f}s")
        except Exception as e:
            if self.device == "cuda":
                logger.warning(f"Сбой загрузки на CUDA ({e}). Аварийный fallback на CPU...")
                self.device = "cpu"
                self.compute_type = "int8"
                self.model = WhisperModel(
                    self.model_size,
                    device="cpu",
                    compute_type="int8",
                )
                self.is_loaded = True
                logger.info(f"Whisper аварийно загружен на CPU за {time.time() - t0:.2f}s")
            else:
                logger.error(f"Критическая ошибка инициализации модели Whisper: {e}")
                raise

    def unload(self) -> None:
        """Освобождение памяти и выгрузка модели (включая очистку CUDA-кэша PyTorch)."""
        was_cuda = self.device == "cuda"
        if self.model is not None:
            logger.info("Выгрузка Whisper из памяти...")
            del self.model
            self.model = None
        self.is_loaded = False
        gc.collect()
        if was_cuda:
            try:
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception as e:
                logger.warning(f"Не удалось очистить кэш CUDA: {e}")

    def transcribe(self, audio_data: np.ndarray, duration: float, context: Optional[dict] = None) -> str:
        """
        Транскрибация аудио-массива.
        Гарантирует дефенсивную обработку context=None (D-04).
        """
        if not self.is_loaded or self.model is None:
            self.load()

        context = context or {}
        initial_prompt = context.get("initial_prompt", "")
        filter_fn = context.get("filter_hallucinations")
        process_fn = context.get("process_segments_and_punctuation")

        segments, info = self.model.transcribe(
            audio_data,
            language="ru",
            beam_size=1,  # Greedy search
            vad_filter=True,
            vad_parameters=dict(
                min_silence_duration_ms=500,
                speech_pad_ms=400,
            ),
            condition_on_previous_text=False,
            initial_prompt=initial_prompt,
        )

        segments_list = list(segments)
        if filter_fn and process_fn:
            valid_segs = filter_fn(segments_list)
            text = process_fn(valid_segs, audio_data)
        elif process_fn:
            text = process_fn(segments_list, audio_data)
        else:
            text = " ".join(s.text.strip() for s in segments_list).strip()

        return text

    def transcribe_file_segments(
        self,
        file_path: str,
        vad_filter: bool = True,
        language: str = "ru",
        cancel_event: Optional[threading.Event] = None,
    ) -> tuple[Iterator[Any], float]:
        """Возвращает итератор сегментов и длительность медиа для потоковой записи файла."""
        if not self.is_loaded or self.model is None:
            self.load()

        segments, info = self.model.transcribe(
            str(file_path),
            language=language,
            beam_size=5,
            vad_filter=vad_filter,
            vad_parameters=dict(min_silence_duration_ms=500),
        )
        return iter(segments), float(getattr(info, "duration", 0.0) or 0.0)


class TinyAsrEngine:
    """Лёгкий локальный ASR-движок на базе C API tinyasr.dll и Silero VAD."""

    def __init__(
        self,
        model_dir: Optional[Union[str, Path]] = None,
        threads: Optional[int] = None,
        langs: str = DEFAULT_TINYASR_LANGS,
        beam: int = DEFAULT_TINYASR_BEAM,
    ):
        self.name = "tinyasr"
        self.model_dir = Path(model_dir) if model_dir is not None else DEFAULT_TINYASR_DIR
        self.threads = _normalize_threads(threads)
        self.langs = str(langs).strip() if isinstance(langs, str) and langs.strip() else DEFAULT_TINYASR_LANGS
        self.beam = _normalize_beam(beam)
        # Намеренно используем _handle, а НЕ self.model, чтобы legacy-код не разворачивал C-указатель
        self._dll: Optional[ctypes.CDLL] = None
        self._handle: Optional[int] = None
        self.is_loaded = False

    @property
    def model_label(self) -> str:
        return "TinyASR (en-ru-uk, VAD: Silero)"

    @staticmethod
    def validate_artifacts(model_dir: Union[str, Path]) -> tuple[Path, Path, Path]:
        """Проверяет наличие и ненулевой размер tinyasr.dll, en-ru-uk.tzf и silero_vad.onnx."""
        base_dir = Path(model_dir)
        dll_path = base_dir / "tinyasr.dll"
        model_path = base_dir / "en-ru-uk.tzf"
        vad_path = base_dir / "silero_vad.onnx"

        problems: List[str] = []
        for path in (dll_path, model_path, vad_path):
            if not path.exists() or not path.is_file():
                problems.append(f"не найден {path.name} ({path})")
            elif path.stat().st_size <= 0:
                problems.append(f"пустой файл {path.name} ({path})")

        if problems:
            raise FileNotFoundError("Отсутствуют или повреждены файлы TinyASR: " + "; ".join(problems))

        return dll_path, model_path, vad_path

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
        """Загружает модель TinyASR и Silero VAD; локальные буферы bytes освобождаются сразу после копирования в Rust."""
        if self.is_loaded and self._handle:
            return

        dll_path, model_path, vad_path = self.validate_artifacts(self.model_dir)
        dll = self._load_dll(dll_path)

        logger.info(f"Загрузка модели TinyASR из {self.model_dir}...")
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
            # include/tinyasr.h подтверждает копирование байтов внутрь Rust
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
        logger.info(f"TinyASR загружен за {time.time() - t0:.2f}s (threads={effective_threads}, langs={self.langs})")

    def unload(self) -> None:
        """
        Освобождает RAM весов модели, VAD-сессии и графа инференса через tinyasr_free.
        Не выполняет FreeLibrary (D-06): бинарный образ tinyasr.dll безопасно переиспользуется процессом.
        """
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
                logger.warning(f"Ошибка при вызове tinyasr_free: {e}")
        gc.collect()

    def _iter_tinyasr_segments(
        self,
        pcm: np.ndarray,
        langs: Optional[str] = None,
        beam: Optional[int] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> Iterator[TranscriptSegment]:
        """Единый ленивый генератор сегментов из PCM float32 16 кГц (склейка слов чанка в одну фразу)."""
        if pcm is None or pcm.size == 0:
            return

        if not self.is_loaded or not self._handle or self._dll is None:
            self.load()

        pcm_contig = np.ascontiguousarray(pcm, dtype=np.float32)
        if pcm_contig.ndim > 1:
            pcm_contig = np.ascontiguousarray(pcm_contig.reshape(-1), dtype=np.float32)
        pcm = None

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
                # Немедленно копируем C-строку в Python str до следующего вызова C API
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
        """
        Транскрибация аудио-массива через TinyASR.
        Гарантирует дефенсивную обработку context=None (D-04).
        """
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

        if filter_fn and process_fn:
            valid_segs = filter_fn(segments_list)
            text = process_fn(valid_segs, audio_data)
        elif process_fn:
            text = process_fn(segments_list, audio_data)
        else:
            text = " ".join(s.text.strip() for s in segments_list if s.text.strip()).strip()

        return text

    def transcribe_file_segments(
        self,
        file_path: str,
        vad_filter: bool = True,
        language: str = "ru",
        cancel_event: Optional[threading.Event] = None,
    ) -> tuple[Iterator[TranscriptSegment], float]:
        """Декодирует аудио/видеофайл и возвращает генератор сегментов-фраз TinyASR и длительность."""
        if not self.is_loaded or not self._handle:
            self.load()

        if not vad_filter:
            logger.info("TinyASR использует встроенный Silero VAD; параметр vad_filter=False игнорируется.")

        pcm, total_duration = _decode_audio_to_pcm16k(file_path, cancel_event=cancel_event)
        if pcm.size == 0:
            return iter(()), 0.0

        # Используем self.langs (по умолчанию "ru,en"), чтобы не ломать смешанную речь
        return self._iter_tinyasr_segments(pcm, langs=self.langs, beam=self.beam, cancel_event=cancel_event), total_duration


def resolve_asr_config(config: Optional[dict] = None) -> dict:
    """Нормализует секцию config['asr'] без мутации входного словаря."""
    raw_asr = (config or {}).get("asr")
    if not isinstance(raw_asr, dict):
        raw_asr = {}

    raw_engine = raw_asr.get("engine", DEFAULT_ENGINE_NAME)
    engine_name = str(raw_engine).strip().lower() if raw_engine is not None else DEFAULT_ENGINE_NAME
    if engine_name not in SUPPORTED_ENGINES:
        logger.warning(f"Неизвестный ASR-движок '{raw_engine}', используется '{DEFAULT_ENGINE_NAME}'.")
        engine_name = DEFAULT_ENGINE_NAME

    raw_dir = raw_asr.get("tinyasr_dir")
    if raw_dir:
        dir_path = Path(raw_dir)
        if not dir_path.is_absolute():
            dir_path = Path(__file__).resolve().parent / dir_path
    else:
        dir_path = DEFAULT_TINYASR_DIR

    threads = _normalize_threads(raw_asr.get("tinyasr_threads", None))
    raw_langs = raw_asr.get("tinyasr_langs", DEFAULT_TINYASR_LANGS)
    langs = str(raw_langs).strip() if isinstance(raw_langs, str) and raw_langs.strip() else DEFAULT_TINYASR_LANGS
    beam = _normalize_beam(raw_asr.get("tinyasr_beam", DEFAULT_TINYASR_BEAM))

    return {
        "engine": engine_name,
        "tinyasr_dir": dir_path,
        "tinyasr_threads": threads,
        "tinyasr_langs": langs,
        "tinyasr_beam": beam,
    }


def create_engine(
    config: Optional[dict] = None,
    engine_name: Optional[str] = None,
    model_size: str = "large-v3-turbo",
    device: str = "cuda",
    compute_type: str = "int8_float16",
):
    """Единая фабрика ASR-движков (TinyAsrEngine или WhisperEngine)."""
    asr_cfg = resolve_asr_config(config)
    selected = str(engine_name).strip().lower() if engine_name is not None else asr_cfg["engine"]
    if selected not in SUPPORTED_ENGINES:
        logger.warning(f"Неизвестный ASR-движок '{selected}', используется '{DEFAULT_ENGINE_NAME}'.")
        selected = DEFAULT_ENGINE_NAME

    if selected == "whisper":
        whisper_cfg = (config or {}).get("whisper")
        if isinstance(whisper_cfg, dict):
            model_size = whisper_cfg.get("model_size", model_size)
            device = whisper_cfg.get("device", device)
            compute_type = whisper_cfg.get("compute_type", compute_type)
        return WhisperEngine(model_size=model_size, device=device, compute_type=compute_type)

    return TinyAsrEngine(
        model_dir=asr_cfg["tinyasr_dir"],
        threads=asr_cfg["tinyasr_threads"],
        langs=asr_cfg["tinyasr_langs"],
        beam=asr_cfg["tinyasr_beam"],
    )


def load_engine_with_fallback(
    config: Optional[dict] = None,
    error_log_path: Optional[Union[str, Path]] = None,
    on_fallback: Optional[Callable[[Exception], None]] = None,
    model_size: str = "large-v3-turbo",
    device: str = "cuda",
    compute_type: str = "int8_float16",
):
    """
    Загружает выбранный движок без мутации config.
    При сбое TinyASR дописывает ошибку в error_log_path (append) и откатывается на WhisperEngine.
    """
    asr_cfg = resolve_asr_config(config)
    primary_name = asr_cfg["engine"]
    primary_engine = create_engine(
        config=config,
        engine_name=primary_name,
        model_size=model_size,
        device=device,
        compute_type=compute_type,
    )

    try:
        primary_engine.load()
        return primary_engine
    except Exception as err:
        try:
            primary_engine.unload()
        except Exception:
            pass

        _append_error_log(
            error_log_path,
            f"[ASR-LOAD-ERROR] Движок '{primary_name}' не загрузился: {err}\n{traceback.format_exc()}",
        )
        if primary_name != "tinyasr":
            raise

        logger.warning(f"Сбой загрузки TinyASR ({err}). Аварийный fallback на WhisperEngine...")
        if on_fallback is not None:
            try:
                on_fallback(err)
            except Exception:
                pass

        fallback_engine = create_engine(
            config=config,
            engine_name="whisper",
            model_size=model_size,
            device=device,
            compute_type=compute_type,
        )
        try:
            fallback_engine.load()
            return fallback_engine
        except Exception as fb_err:
            try:
                fallback_engine.unload()
            except Exception:
                pass
            _append_error_log(
                error_log_path,
                f"[ASR-FALLBACK-ERROR] Запасной движок 'whisper' также не загрузился: {fb_err}\n{traceback.format_exc()}",
            )
            raise


# Синглтон движка по умолчанию для совместимости с внешними потребителями (D-01)
engine = WhisperEngine()
