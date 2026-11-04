"""
tests/test_asr_vad_parameters.py
TDD верификация конфигурации Silero VAD в WhisperEngine (H-04).
Проверяет:
- speech_pad_ms == 400 (защита безударных согласных и окончаний)
- min_silence_duration_ms == 500 (стабильное отсечение пауз)
"""

import unittest
from unittest.mock import MagicMock
import numpy as np
from asr_engines import WhisperEngine


class TestAsrVadParameters(unittest.TestCase):

    def test_whisper_engine_vad_parameters(self):
        """Проверяет передачу speech_pad_ms=400 и min_silence_duration_ms=500 в model.transcribe."""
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

        self.assertEqual(vad_params.get("speech_pad_ms"), 400, "speech_pad_ms должен быть равен 400 мс")
        self.assertEqual(vad_params.get("min_silence_duration_ms"), 500, "min_silence_duration_ms должен быть равен 500 мс")


if __name__ == "__main__":
    unittest.main()
