"""
tests/test_file_transcriber.py
Модульные тесты форматирования таймкодов, потокового инкрементального сброса
и корректного прерывания транскрибации.
"""

import os
import time
import threading
import pytest
from pathlib import Path
from unittest.mock import MagicMock
from dicto.transcribe.file_transcriber import format_timestamp, transcribe_file


def test_format_timestamp():
    assert format_timestamp(0) == "00:00:00"
    assert format_timestamp(5.4) == "00:00:05"
    assert format_timestamp(65) == "00:01:05"
    assert format_timestamp(3661) == "01:01:01"
    assert format_timestamp(4952.8) == "01:22:32"
    assert format_timestamp(-10) == "00:00:00"


class FakeSegment:
    def __init__(self, start, end, text):
        self.start = start
        self.end = end
        self.text = text


class FakeInfo:
    def __init__(self, duration):
        self.duration = duration


def test_transcribe_file_streaming(tmp_path):
    media_file = tmp_path / "test_audio.mp3"
    media_file.write_bytes(b"dummy_media_bytes")

    fake_segments = [
        FakeSegment(0.0, 5.0, "Привет мир"),
        FakeSegment(6.0, 10.0, "Вторая реплика"),
    ]

    mock_model = MagicMock()
    mock_model.transcribe.return_value = (iter(fake_segments), FakeInfo(10.0))

    res = transcribe_file(mock_model, str(media_file), language="ru")

    assert res["status"] == "completed"
    assert res["segment_count"] == 2

    txt_path = tmp_path / "test_audio_транскрибация.txt"
    md_path = tmp_path / "test_audio_транскрибация.md"

    assert txt_path.exists()
    assert md_path.exists()

    txt_content = txt_path.read_text(encoding="utf-8")
    assert "Привет мир" in txt_content
    assert "Вторая реплика" in txt_content
    assert "[" not in txt_content  # Без таймкодов в txt

    md_content = md_path.read_text(encoding="utf-8")
    assert "# Транскрибация: test_audio.mp3" in md_content
    assert "[00:00:00 - 00:00:05] Привет мир" in md_content
    assert "[00:00:06 - 00:00:10] Вторая реплика" in md_content


def test_transcribe_file_cancel(tmp_path):
    media_file = tmp_path / "cancel_audio.mp3"
    media_file.write_bytes(b"dummy_media_bytes")

    cancel_event = threading.Event()

    def generate_segments():
        for i in range(5):
            if i == 2:
                cancel_event.set()
            yield FakeSegment(i * 5.0, (i + 1) * 5.0, f"Сегмент {i}")

    mock_model = MagicMock()
    mock_model.transcribe.return_value = (generate_segments(), FakeInfo(25.0))

    res = transcribe_file(mock_model, str(media_file), cancel_event=cancel_event)

    assert res["status"] == "interrupted"

    txt_content = (tmp_path / "cancel_audio_транскрибация.txt").read_text(encoding="utf-8")
    assert "[Внимание: Транскрибация прервана пользователем при выходе из приложения." in txt_content
