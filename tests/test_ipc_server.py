"""
tests/test_ipc_server.py
Модульные тесты IPC-сервера: постановка в FIFO-очередь, защита буфера 64 КБ (DoS),
Windows эксклюзивность порта и остановка cancel_event.
"""

import os
import time
import json
import socket
import pytest
from unittest.mock import MagicMock
from dicto.transcribe.ipc_server import FileTranscriptionServer, MAX_PAYLOAD


def test_server_queue_and_response(tmp_path):
    dummy_file = tmp_path / "audio.mp3"
    dummy_file.write_bytes(b"dummy")

    notifications = []
    def on_notify(title, msg, st="asterisk"):
        notifications.append((title, msg))

    # port=0 биндится на свободный динамический порт ОС
    server = FileTranscriptionServer(
        model_getter=lambda: MagicMock(),
        on_notify=on_notify,
        port=0
    )
    server.start()

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(2.0)
        s.connect((server.host, server.port))

        req = {"action": "transcribe_file", "file_path": str(dummy_file)}
        s.sendall(json.dumps(req).encode("utf-8") + b"\n")

        data = s.recv(4096)
        s.close()

        resp = json.loads(data.decode("utf-8"))
        assert resp["status"] == "queued"
        assert resp["queue_position"] == 1
        assert resp["file_name"] == "audio.mp3"
        assert len(notifications) >= 1
    finally:
        server.stop()


def test_server_payload_limit(tmp_path):
    server = FileTranscriptionServer(
        model_getter=lambda: MagicMock(),
        port=0
    )
    server.start()

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(2.0)
        s.connect((server.host, server.port))

        oversized_data = b"X" * (MAX_PAYLOAD + 100) + b"\n"
        s.sendall(oversized_data)

        data = s.recv(4096)
        s.close()

        resp = json.loads(data.decode("utf-8"))
        assert resp["status"] == "error"
        assert "413" in resp["message"]
    finally:
        server.stop()


def test_server_stop_cancels():
    server = FileTranscriptionServer(
        model_getter=lambda: MagicMock(),
        port=0
    )
    server.start()
    assert server.is_running
    assert not server.cancel_event.is_set()

    server.stop()
    assert not server.is_running
    assert server.cancel_event.is_set()
