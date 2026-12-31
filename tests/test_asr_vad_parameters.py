"""
tests/test_asr_vad_parameters.py
TDD верификация конфигурации Silero VAD в WhisperEngine (H-04).
"""

import unittest
from unittest.mock import MagicMock

import numpy as np

from dicto.asr.whisper import WhisperEngine
from dicto.constants import DEFAULT_WHISPER_BEAM_CPU, DEFAULT_WHISPER_BEAM_CUDA, DEFAULT_WHISPER_INITIAL_PROMPTS


class TestAsrVadParameters(unittest.TestCase):

    def _make_engine(self, device: str = "cuda"):
        engine = WhisperEngine(device=device)
        mock_model = MagicMock()
        mock_segment = MagicMock()
        mock_segment.text = "тестовая речь"
        mock_model.transcribe.return_value = ([mock_segment], None)
        engine.model = mock_model
        engine.is_loaded = True
        return engine, mock_model

    def test_whisper_engine_vad_parameters(self):
        engine, mock_model = self._make_engine(device="cuda")

        dummy_audio = np.zeros(16000, dtype=np.float32)
        _ = engine.transcribe(dummy_audio, duration=1.0)

        self.assertTrue(mock_model.transcribe.called)
        call_kwargs = mock_model.transcribe.call_args[1]
        self.assertTrue(call_kwargs.get("vad_filter"))
        vad_params = call_kwargs.get("vad_parameters", {})
        self.assertEqual(vad_params.get("speech_pad_ms"), 400)
        self.assertEqual(vad_params.get("min_silence_duration_ms"), 500)
        self.assertEqual(call_kwargs.get("beam_size"), DEFAULT_WHISPER_BEAM_CUDA)
        self.assertEqual(call_kwargs.get("initial_prompt"), DEFAULT_WHISPER_INITIAL_PROMPTS["ru"])
        self.assertEqual(call_kwargs.get("repetition_penalty"), 1.05)
        self.assertEqual(call_kwargs.get("no_repeat_ngram_size"), 3)
        self.assertEqual(call_kwargs.get("no_speech_threshold"), 0.6)
        self.assertEqual(call_kwargs.get("compression_ratio_threshold"), 2.2)
        self.assertNotIn("hotwords", call_kwargs)

    def test_whisper_engine_adaptive_beam_and_overrides(self):
        dummy_audio = np.zeros(16000, dtype=np.float32)

        cpu_engine, cpu_mock = self._make_engine(device="cpu")
        cpu_engine.transcribe(dummy_audio, duration=1.0)
        self.assertEqual(cpu_mock.transcribe.call_args[1]["beam_size"], DEFAULT_WHISPER_BEAM_CPU)

        cpu_engine.transcribe(
            dummy_audio,
            duration=1.0,
            context={
                "beam_size": 5,
                "initial_prompt": "Пользовательский промпт.",
                "hotwords": ["Dicto", "FastAPI", "dicto", "  PostgreSQL "],
            },
        )
        kwargs = cpu_mock.transcribe.call_args[1]
        self.assertEqual(kwargs["beam_size"], 5)
        self.assertEqual(kwargs["initial_prompt"], "Пользовательский промпт.")
        self.assertEqual(kwargs["hotwords"], "Dicto, FastAPI, PostgreSQL")


if __name__ == "__main__":
    unittest.main()
