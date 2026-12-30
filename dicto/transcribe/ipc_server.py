"""Локальный межпроцессный TCP-сервер очереди транскрибации файлов Dicto."""

from __future__ import annotations

import json
import logging
import os
import queue
import socket
import threading
import time
from typing import Any, Callable, Optional

from dicto.constants import (
    APP_NAME,
    DEFAULT_LANGUAGE,
    IPC_HOST,
    IPC_MAX_PAYLOAD_BYTES,
    IPC_PORT,
)
from dicto.transcribe.file_transcriber import transcribe_file

logger = logging.getLogger("dicto.transcribe.ipc")

HOST = IPC_HOST
DEFAULT_PORT = IPC_PORT
MAX_PAYLOAD = IPC_MAX_PAYLOAD_BYTES
TIMEOUT = 2.0


class FileTranscriptionServer:
    def __init__(
        self,
        model_getter: Optional[Callable[[], Any]] = None,
        model_lock: Optional[threading.Lock] = None,
        live_dictation_event: Optional[threading.Event] = None,
        on_notify: Optional[Callable[[str, str, str], None]] = None,
        host: str = HOST,
        port: int = DEFAULT_PORT,
        acquire_model: Optional[Callable[[threading.Event], Any]] = None,
        release_model: Optional[Callable[[], None]] = None,
        engine_state_cond: Optional[threading.Condition] = None,
        is_busy_getter: Optional[Callable[[], bool]] = None,
        default_language: str = DEFAULT_LANGUAGE,
    ):
        self.model_getter = model_getter
        self.model_lock = model_lock or threading.Lock()
        self.live_dictation_event = live_dictation_event or threading.Event()
        self.on_notify = on_notify
        self.host = host
        self.port = port
        self._acquire_model = acquire_model
        self._release_model = release_model
        self._engine_state_cond = engine_state_cond
        self._is_busy_getter = is_busy_getter
        self._default_language = default_language
        self._local_active_jobs = 0
        self._local_jobs_lock = threading.Lock()

        self.task_queue: queue.Queue = queue.Queue()
        self.cancel_event = threading.Event()
        self.server_sock: Optional[socket.socket] = None
        self._listener_thread: Optional[threading.Thread] = None
        self._worker_thread: Optional[threading.Thread] = None
        self.is_running = False

    def is_busy(self) -> bool:
        if self._is_busy_getter is not None:
            return bool(self._is_busy_getter())
        with self._local_jobs_lock:
            return self._local_active_jobs > 0

    def start(self) -> None:
        if self.is_running:
            return

        self.server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                self.server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except Exception:
                pass

        self.server_sock.bind((self.host, self.port))
        self.port = self.server_sock.getsockname()[1]
        self.server_sock.listen(5)
        self.is_running = True

        self._listener_thread = threading.Thread(target=self._listener_loop, daemon=True, name="dicto-ipc-listener")
        self._listener_thread.start()

        self._worker_thread = threading.Thread(target=self._worker_loop, daemon=True, name="dicto-ipc-worker")
        self._worker_thread.start()
        logger.info("IPC Server запущен на %s:%s", self.host, self.port)

    def stop(self, join_timeout: float = 2.0) -> None:
        """Graceful Shutdown: закрывает сокет, будит воркер и ждёт завершения потоков."""
        self.is_running = False
        self.cancel_event.set()

        if self._engine_state_cond is not None:
            with self._engine_state_cond:
                self._engine_state_cond.notify_all()

        if self.server_sock:
            try:
                self.server_sock.close()
            except Exception:
                pass
            self.server_sock = None

        self.task_queue.put(None)

        for t in (self._listener_thread, self._worker_thread):
            if t is not None and t.is_alive() and t is not threading.current_thread():
                t.join(timeout=join_timeout)

    def _listener_loop(self) -> None:
        while self.is_running:
            sock = self.server_sock
            if sock is None:
                break
            try:
                conn, _ = sock.accept()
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
                            self.on_notify(APP_NAME, f"Файл добавлен в очередь: {os.path.basename(abs_path)}", "asterisk")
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
                self.task_queue.task_done()
                break

            file_path = task.get("file_path")
            file_name = os.path.basename(file_path)
            acquired_via_callback = False
            acquired_local = False

            try:
                if self._acquire_model is not None:
                    model = self._acquire_model(self.cancel_event)
                    if self.cancel_event.is_set():
                        break
                    if model is None:
                        err_msg = f"ASR-модель недоступна для обработки файла: {file_name}"
                        logger.error(err_msg)
                        if self.on_notify:
                            self.on_notify(f"{APP_NAME} Ошибка", err_msg, "hand")
                        continue
                    acquired_via_callback = True
                else:
                    model = None
                    while not self.cancel_event.is_set():
                        model = self.model_getter() if self.model_getter else None
                        if model is not None:
                            break
                        time.sleep(0.1)
                    if self.cancel_event.is_set() or model is None:
                        break
                    with self._local_jobs_lock:
                        self._local_active_jobs += 1
                    acquired_local = True

                if self.on_notify:
                    self.on_notify(APP_NAME, f"Начата транскрибация: {file_name}", "asterisk")

                res = transcribe_file(
                    model=model,
                    file_path=file_path,
                    vad_filter=task.get("vad_filter", True),
                    language=task.get("language", self._default_language),
                    cancel_event=self.cancel_event,
                    live_event=self.live_dictation_event,
                    model_lock=self.model_lock,
                )
                if res.get("status") == "completed":
                    dur_min = res.get("media_duration", 0) / 60
                    el_sec = res.get("elapsed_sec", 0)
                    if self.on_notify:
                        self.on_notify(
                            APP_NAME,
                            f"Транскрибация завершена: {file_name} ({dur_min:.1f} мин за {el_sec:.1f}с)",
                            "asterisk",
                        )
            except Exception as err:
                logger.error("Ошибка транскрибации файла %s: %s", file_path, err, exc_info=True)
                if self.on_notify:
                    self.on_notify(f"{APP_NAME} Ошибка", f"Ошибка обработки {file_name}: {err}", "hand")
            finally:
                if acquired_via_callback and self._release_model is not None:
                    self._release_model()
                elif acquired_local:
                    with self._local_jobs_lock:
                        self._local_active_jobs = max(0, self._local_active_jobs - 1)
                self.task_queue.task_done()
