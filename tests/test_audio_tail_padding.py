"""
tests/test_audio_tail_padding.py
TDD верификация модуля акустической подготовки: Fade-Out и Tail Padding (H-04).
"""

import unittest

import numpy as np

from dicto.audio.capture import apply_tail_fade_and_padding


class TestAudioTailPadding(unittest.TestCase):

    def test_tail_padding_duration_and_values(self):
        sample_rate = 16000
        raw_samples = 16000
        audio_raw = np.ones(raw_samples, dtype=np.float32)

        padded = apply_tail_fade_and_padding(audio_raw, sample_rate=sample_rate, fade_samples=160, pad_sec=0.25)

        expected_padding_samples = int(sample_rate * 0.25)
        self.assertEqual(len(padded), raw_samples + expected_padding_samples)
        self.assertEqual(padded.dtype, np.float32)
        np.testing.assert_array_equal(padded[raw_samples:], np.zeros(expected_padding_samples, dtype=np.float32))
        np.testing.assert_array_equal(padded[: raw_samples - 160], np.ones(raw_samples - 160, dtype=np.float32))

    def test_tail_padding_fade_out_continuity(self):
        sample_rate = 16000
        raw_samples = 3200
        audio_raw = np.full(raw_samples, 0.8, dtype=np.float32)

        padded = apply_tail_fade_and_padding(audio_raw, sample_rate=sample_rate, fade_samples=160, pad_sec=0.25)
        fade_region = padded[raw_samples - 160: raw_samples]
        self.assertEqual(len(fade_region), 160)
        self.assertAlmostEqual(fade_region[0], 0.8, places=3)
        self.assertAlmostEqual(fade_region[-1], 0.0, places=5)
        self.assertLess(abs(fade_region[-1] - padded[raw_samples]), 0.001)
        self.assertTrue(np.all(np.diff(fade_region) <= 0.0))

    def test_tail_padding_on_empty_and_short_audio(self):
        sample_rate = 16000
        pad_samples = int(sample_rate * 0.25)

        padded_empty = apply_tail_fade_and_padding(np.array([], dtype=np.float32), sample_rate=sample_rate)
        self.assertEqual(len(padded_empty), pad_samples)
        np.testing.assert_array_equal(padded_empty, np.zeros(pad_samples, dtype=np.float32))

        short_raw = np.full(50, 0.5, dtype=np.float32)
        padded_short = apply_tail_fade_and_padding(short_raw, sample_rate=sample_rate, fade_samples=160)
        self.assertEqual(len(padded_short), 50 + pad_samples)
        self.assertAlmostEqual(padded_short[49], 0.0, places=5)
        np.testing.assert_array_equal(padded_short[50:], np.zeros(pad_samples, dtype=np.float32))


if __name__ == "__main__":
    unittest.main()
