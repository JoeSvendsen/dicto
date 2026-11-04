"""
tests/test_audio_tail_padding.py
TDD верификация модуля акустической подготовки: Fade-Out и Tail Padding (H-04).
Проверяет:
- test_tail_padding_duration_and_values (250 мс нулей, float32, сохранение исходного сигнала)
- test_tail_padding_fade_out_continuity (160 сэмплов линейного спада, непрерывность без ступеньки)
- test_tail_padding_on_empty_and_short_audio (граничные случаи: пустой массив и массив < 160 сэмплов)
"""

import unittest
import numpy as np


def apply_tail_fade_and_padding(
    audio_raw: np.ndarray,
    sample_rate: int = 16000,
    fade_samples: int = 160,
    pad_sec: float = 0.25
) -> np.ndarray:
    """
    Применяет 10 мс линейный Fade-Out (C0-непрерывность) и добавляет 250 мс тишины (D-04, H-04).
    Предотвращает спектральное растекание и отсечение безударных согласных Silero VAD.
    """
    if len(audio_raw) == 0:
        return np.zeros(int(sample_rate * pad_sec), dtype=np.float32)

    audio_copy = audio_raw.copy().astype(np.float32)
    fade_len = min(fade_samples, len(audio_copy))
    if fade_len > 0:
        fade_curve = np.linspace(1.0, 0.0, fade_len, dtype=np.float32)
        audio_copy[-fade_len:] = audio_copy[-fade_len:] * fade_curve

    tail_padding = np.zeros(int(sample_rate * pad_sec), dtype=np.float32)
    return np.concatenate([audio_copy, tail_padding])


class TestAudioTailPadding(unittest.TestCase):

    def test_tail_padding_duration_and_values(self):
        """Проверяет добавление ровно 250 мс (4000 сэмплов) нулей float32."""
        sample_rate = 16000
        raw_samples = 16000  # 1.0s аудио
        audio_raw = np.ones(raw_samples, dtype=np.float32)

        padded = apply_tail_fade_and_padding(audio_raw, sample_rate=sample_rate, fade_samples=160, pad_sec=0.25)

        expected_padding_samples = int(sample_rate * 0.25)  # 4000
        expected_total = raw_samples + expected_padding_samples
        self.assertEqual(len(padded), expected_total)
        self.assertEqual(padded.dtype, np.float32)

        # Проверка, что хвостовые 4000 сэмплов строго равны 0.0
        tail = padded[raw_samples:]
        self.assertEqual(len(tail), expected_padding_samples)
        np.testing.assert_array_equal(tail, np.zeros(expected_padding_samples, dtype=np.float32))

        # Проверка сохранения основной части сигнала до fade-out
        np.testing.assert_array_equal(padded[: raw_samples - 160], np.ones(raw_samples - 160, dtype=np.float32))

    def test_tail_padding_fade_out_continuity(self):
        """
        Проверяет линейный спад последних 160 сэмплов (10 мс) к 0.0
        и непрерывность сигнала на границе с тишиной (разрыв амплитуды Delta A < 0.001).
        """
        sample_rate = 16000
        raw_samples = 3200  # 200 мс аудио
        # Сигнал с постоянной максимальной амплитудой 0.8
        audio_raw = np.full(raw_samples, 0.8, dtype=np.float32)

        padded = apply_tail_fade_and_padding(audio_raw, sample_rate=sample_rate, fade_samples=160, pad_sec=0.25)

        fade_region = padded[raw_samples - 160: raw_samples]
        self.assertEqual(len(fade_region), 160)

        # Первое значение fade-region близко к исходной амплитуде (0.8 * 1.0 = 0.8)
        self.assertAlmostEqual(fade_region[0], 0.8, places=3)

        # Последнее значение fade-region строго падает до 0.0 (0.8 * 0.0 = 0.0)
        self.assertAlmostEqual(fade_region[-1], 0.0, places=5)

        # Граница со следующим сэмплом (начало тишины): padded[raw_samples] равен 0.0
        boundary_jump = abs(fade_region[-1] - padded[raw_samples])
        self.assertLess(boundary_jump, 0.001, "Обнаружен ступенчатый разрыв амплитуды на стыке с тишиной!")

        # Монотонное невозрастание в зоне затухания
        diffs = np.diff(fade_region)
        self.assertTrue(np.all(diffs <= 0.0), "Кривая Fade-Out должна монотонно убывать")

    def test_tail_padding_on_empty_and_short_audio(self):
        """Проверяет граничные случаи: пустой массив и аудио короче 160 сэмплов."""
        sample_rate = 16000
        pad_samples = int(sample_rate * 0.25)  # 4000

        # Граничный случай 1: пустой аудио массив
        empty_raw = np.array([], dtype=np.float32)
        padded_empty = apply_tail_fade_and_padding(empty_raw, sample_rate=sample_rate)
        self.assertEqual(len(padded_empty), pad_samples)
        np.testing.assert_array_equal(padded_empty, np.zeros(pad_samples, dtype=np.float32))

        # Граничный случай 2: очень короткий массив (например, 50 сэмплов < 160)
        short_raw = np.full(50, 0.5, dtype=np.float32)
        padded_short = apply_tail_fade_and_padding(short_raw, sample_rate=sample_rate, fade_samples=160)
        self.assertEqual(len(padded_short), 50 + pad_samples)
        # Конечный сэмпл короткого аудио также затухает к 0.0
        self.assertAlmostEqual(padded_short[49], 0.0, places=5)
        # Хвост строго нули
        np.testing.assert_array_equal(padded_short[50:], np.zeros(pad_samples, dtype=np.float32))


if __name__ == "__main__":
    unittest.main()
