"""Подсистема потоковой транскрибации файлов, IPC и CLI."""

from dicto.transcribe.file_transcriber import format_timestamp, transcribe_file
from dicto.transcribe.ipc_server import DEFAULT_PORT, HOST, MAX_PAYLOAD, TIMEOUT, FileTranscriptionServer

__all__ = [
    "DEFAULT_PORT",
    "FileTranscriptionServer",
    "HOST",
    "MAX_PAYLOAD",
    "TIMEOUT",
    "format_timestamp",
    "transcribe_file",
]
