"""
tests/test_asr_vad_parameters.py
TDD верификация конфигурации Silero VAD в WhisperEngine (H-04).
"""

import unittest
from unittest.mock import MagicMock

import numpy as np

from dicto.asr.whisper import WhisperEngine


class TestAsrVadParameters(unittest.TestCase):

    def test_whisper_engine_vad_parameters(self):
        engine = WhisperEngine()
        mock_model = MagicMock()
        mock_segment = MagicMock()
        mock_segment.text = "тестовая речь"
        mock_model.transcribe.return_value = ([mock_segment], None)

        engine.model = mock_model
        engine.is_loaded = True

        dummy_audio = np.zeros(16000, dtype=np.float32)
        _ = engine.transcribe(dummy_audio, duration=1.0)

        self.assertTrue(mock_model.transcribe.called)
        call_kwargs = mock_model.transcribe.call_args[1]
        self.assertTrue(call_kwargs.get("vad_filter"))
        vad_params = call_kwargs.get("vad_parameters", {})
        self.assertEqual(vad_params.get("speech_pad_ms"), 400)
        self.assertEqual(vad_params.get("min_silence_duration_ms"), 500)


if __name__ == "__main__":
    unittest.main()
