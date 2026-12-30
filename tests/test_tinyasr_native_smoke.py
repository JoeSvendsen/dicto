"""
Дымовой тест нативной библиотеки models/tinyasr/tinyasr.dll (Срез 1, REQ-1).
Проверяет экспорты C API, загрузку en-ru-uk.tzf + silero_vad.onnx,
прогон PCM через tinyasr_file_* и безопасный отказ на битых данных в подпроцессе.
"""

import ctypes
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TINYASR_DIR = PROJECT_ROOT / "models" / "tinyasr"
DLL_PATH = TINYASR_DIR / "tinyasr.dll"
MODEL_PATH = TINYASR_DIR / "en-ru-uk.tzf"
VAD_PATH = TINYASR_DIR / "silero_vad.onnx"


def _bind_tinyasr(dll: ctypes.CDLL) -> None:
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

    dll.tinyasr_lang_count.argtypes = [ctypes.c_void_p]
    dll.tinyasr_lang_count.restype = ctypes.c_uint32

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


@pytest.mark.skipif(
    not (DLL_PATH.exists() and MODEL_PATH.exists() and VAD_PATH.exists()),
    reason="Локальные артефакты models/tinyasr/ не собраны",
)
def test_tinyasr_dll_load_langs_and_file_pass():
    dll = ctypes.CDLL(str(DLL_PATH))
    _bind_tinyasr(dll)

    version = dll.tinyasr_version()
    assert version >= 8

    asr_bytes = MODEL_PATH.read_bytes()
    vad_bytes = VAD_PATH.read_bytes()
    err_buf = ctypes.create_string_buffer(512)

    handle = dll.tinyasr_load(
        asr_bytes, len(asr_bytes),
        vad_bytes, len(vad_bytes),
        err_buf, len(err_buf),
    )
    del asr_bytes, vad_bytes
    assert handle, f"tinyasr_load failed: {err_buf.value.decode('utf-8', errors='replace')}"

    try:
        lang_count = dll.tinyasr_lang_count(handle)
        langs = [dll.tinyasr_lang(handle, i).decode("utf-8") for i in range(lang_count)]
        assert "ru" in langs and "en" in langs

        dll.tinyasr_set_threads(handle, 2)

        # Короткий PCM (0.5с тишины/тона 16kHz float32) — проверяем полный цикл без крэша
        pcm = np.zeros(8000, dtype=np.float32)
        f_handle = dll.tinyasr_file_new(
            handle,
            pcm.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
            pcm.size,
            b"ru,en",
            0,
        )
        assert f_handle
        try:
            chunks = []
            while True:
                ptr = dll.tinyasr_file_next(f_handle)
                if not ptr:
                    break
                raw = ctypes.string_at(ptr).decode("utf-8")
                chunks.append(json.loads(raw))
            assert isinstance(chunks, list)
        finally:
            dll.tinyasr_file_free(f_handle)
    finally:
        dll.tinyasr_free(handle)


@pytest.mark.skipif(not DLL_PATH.exists(), reason="models/tinyasr/tinyasr.dll не найден")
def test_tinyasr_corrupted_bytes_rejected_safely_in_subprocess():
    """Негативный тест в изолированном подпроцессе (защита от panic=abort)."""
    code = f"""
import ctypes
dll = ctypes.CDLL(r"{DLL_PATH}")
dll.tinyasr_load.argtypes = [
    ctypes.c_char_p, ctypes.c_size_t,
    ctypes.c_char_p, ctypes.c_size_t,
    ctypes.c_char_p, ctypes.c_size_t,
]
dll.tinyasr_load.restype = ctypes.c_void_p
err = ctypes.create_string_buffer(512)
bad = b"not a valid tzf file"
h = dll.tinyasr_load(bad, len(bad), bad, len(bad), err, len(err))
assert not h, "Expected NULL for corrupted bytes"
msg = err.value.decode("utf-8", errors="replace")
assert len(msg) > 0, "Expected non-empty error message"
print("SAFE_ERR:", msg)
"""
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, f"Subprocess failed ({proc.returncode}): {proc.stderr}"
    assert "SAFE_ERR:" in proc.stdout


@pytest.mark.skipif(
    not (DLL_PATH.exists() and MODEL_PATH.exists() and VAD_PATH.exists()),
    reason="Локальные артефакты models/tinyasr/ не собраны",
)
def test_tinyasr_engine_recognizes_real_synthesized_speech(tmp_path):
    """Сквозная проверка настоящего TinyAsrEngine (transcribe + transcribe_file_segments) на реальной речи."""
    from dicto.asr import tinyasr as asr_engines

    wav_path = tmp_path / "speech_probe.wav"
    ps_script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.SetOutputToWaveFile('{wav_path}'); "
        "$s.Speak('Hello world, testing speech recognition one two three.'); "
        "$s.Dispose()"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if proc.returncode != 0 or not wav_path.exists() or wav_path.stat().st_size == 0:
        pytest.skip(f"Windows SAPI TTS недоступен в среде: {proc.stderr}")

    eng = asr_engines.TinyAsrEngine(model_dir=TINYASR_DIR, threads=2, langs="ru,en")
    eng.load()
    try:
        # 1. Проверка файлового пайплайна (PyAV + tinyasr_file_new/next + _words_chunk_to_segment)
        segs_iter, duration = eng.transcribe_file_segments(str(wav_path), vad_filter=True, language="ru")
        segs = list(segs_iter)
        assert duration > 0.5
        assert len(segs) >= 1, "Ожидался хотя бы один распознанный сегмент речи"
        full_file_text = " ".join(s.text for s in segs).strip().lower()
        assert len(full_file_text) >= 5, f"Слишком короткий результат: {full_file_text!r}"
        assert any(word in full_file_text for word in ("hello", "world", "test", "speech", "one", "two", "three")), (
            f"Неожиданный текст распознавания: {full_file_text!r}"
        )
        assert all(s.end >= s.start >= 0.0 for s in segs)

        # 2. Проверка живого пайплайна transcribe(pcm, duration, context=None)
        pcm, pcm_dur = asr_engines.decode_audio_to_pcm16k(wav_path)
        live_text = eng.transcribe(pcm, pcm_dur, context=None)
        assert live_text.strip(), "TinyAsrEngine.transcribe() вернул пустую строку на реальной речи"
    finally:
        eng.unload()
