"""
ipc_server.py - Локальный межпроцессный TCP-сервер очереди транскрибации.
Работает на 127.0.0.1:48123 с защитой SO_EXCLUSIVEADDRUSE на Windows.
Обрабатывает задачи в порядке FIFO и координирует доступ к GPU через
_model_lock и _live_dictation_active.
"""

import os
import sys
import time
import json
import queue
import socket
import logging
import threading
from typing import Optional, Callable, Any

from file_transcriber import transcribe_file

logger = logging.getLogger("IPCServer")

HOST = "127.0.0.1"
DEFAULT_PORT = 48123
MAX_PAYLOAD = 65536  # 64 KB DoS protection
TIMEOUT = 2.0


class FileTranscriptionServer:
    def __init__(
        self,
        model_getter: Callable[[], Any],
        model_lock: Optional[threading.Lock] = None,
        live_dictation_event: Optional[threading.Event] = None,
        on_notify: Optional[Callable[[str, str, str], None]] = None,
        host: str = HOST,
        port: int = DEFAULT_PORT,
    ):
        self.model_getter = model_getter
        self.model_lock = model_lock or threading.Lock()
        self.live_dictation_event = live_dictation_event or threading.Event()
        self.on_notify = on_notify
        self.host = host
        self.port = port

        self.task_queue: queue.Queue = queue.Queue()
        self.cancel_event = threading.Event()
        self.server_sock: Optional[socket.socket] = None
        self._listener_thread: Optional[threading.Thread] = None
        self._worker_thread: Optional[threading.Thread] = None
        self.is_running = False

    def start(self) -> None:
        """Запуск слушателя сокета и фонового воркера."""
        if self.is_running:
            return

        self.server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # Windows-native protection against port hijacking (D-04)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                self.server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except Exception:
                pass

        self.server_sock.bind((self.host, self.port))
        self.port = self.server_sock.getsockname()[1]
        self.server_sock.listen(5)
        self.is_running = True

        self._listener_thread = threading.Thread(target=self._listener_loop, daemon=True)
        self._listener_thread.start()

        self._worker_thread = threading.Thread(target=self._worker_loop, daemon=True)
        self._worker_thread.start()
        logger.info(f"IPC Server запущен на {self.host}:{self.port}")

    def stop(self) -> None:
        """Graceful Shutdown: остановка сервера и прерывание воркера (D-06)."""
        self.is_running = False
        self.cancel_event.set()

        if self.server_sock:
            try:
                self.server_sock.close()
            except Exception:
                pass
            self.server_sock = None

        self.task_queue.put(None)

    def _listener_loop(self) -> None:
        while self.is_running:
            try:
                conn, _ = self.server_sock.accept()
            except Exception:
                break

            try:
                conn.settimeout(TIMEOUT)
                data = bytearray()
                while True:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data) > MAX_PAYLOAD:
                        err_resp = json.dumps({"status": "error", "message": "413 Payload Too Large"}).encode("utf-8") + b"\n"
                        conn.sendall(err_resp)
                        conn.close()
                        break
                    if b"\n" in chunk:
                        break

                if len(data) > MAX_PAYLOAD or not data:
                    continue

                req = json.loads(data.decode("utf-8").strip())
                action = req.get("action")
                file_path = req.get("file_path")

                if action == "transcribe_file" and file_path:
                    abs_path = os.path.abspath(file_path)
                    if os.path.exists(abs_path):
                        self.task_queue.put(req)
                        q_pos = self.task_queue.qsize()
                        resp = {
                            "status": "queued",
                            "queue_position": q_pos,
                            "file_name": os.path.basename(abs_path),
                        }
                        if self.on_notify:
                            self.on_notify("Whisper-Type", f"Файл добавлен в очередь: {os.path.basename(abs_path)}", "asterisk")
                    else:
                        resp = {"status": "error", "message": f"File not found: {abs_path}"}
                else:
                    resp = {"status": "error", "message": "Invalid request parameters"}

                conn.sendall(json.dumps(resp).encode("utf-8") + b"\n")
            except Exception as e:
                try:
                    conn.sendall(json.dumps({"status": "error", "message": str(e)}).encode("utf-8") + b"\n")
                except Exception:
                    pass
            finally:
                try:
                    conn.close()
                except Exception:
                    pass

    def _worker_loop(self) -> None:
        while not self.cancel_event.is_set():
            try:
                task = self.task_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            if task is None:
                break

            file_path = task.get("file_path")
            file_name = os.path.basename(file_path)

            # Ожидание загрузки модели
            while not self.cancel_event.is_set():
                model = self.model_getter()
                if model is not None:
                    break
                time.sleep(0.5)

            if self.cancel_event.is_set():
                break

            if self.on_notify:
                self.on_notify("Whisper-Type", f"Начата транскрибация: {file_name}", "asterisk")

            try:
                res = transcribe_file(
                    model=model,
                    file_path=file_path,
                    vad_filter=task.get("vad_filter", True),
                    language=task.get("language", "ru"),
                    cancel_event=self.cancel_event,
                    live_event=self.live_dictation_event,
                    model_lock=self.model_lock,
                )
                if res.get("status") == "completed":
                    dur_min = res.get("media_duration", 0) / 60
                    el_sec = res.get("elapsed_sec", 0)
                    if self.on_notify:
                        self.on_notify(
                            "Whisper-Type",
                            f"Транскрибация завершена: {file_name} ({dur_min:.1f} мин за {el_sec:.1f}с)",
                            "asterisk",
                        )
            except Exception as err:
                logger.error(f"Ошибка транскрибации файла {file_path}: {err}", exc_info=True)
                if self.on_notify:
                    self.on_notify("Whisper-Type Ошибка", f"Ошибка обработки {file_name}: {err}", "hand")
            finally:
                self.task_queue.task_done()
