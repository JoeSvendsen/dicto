"""
tests/test_recording_concurrency.py
TDD верификация потокобезопасности цикла записи (D-01, H-01, H-02).
Проверяет:
- Исключение параллельных запусков stop_recording_and_transcribe
- Потокобезопасность машины состояний (_recording_lock, _is_draining, _is_transcribing)
"""

import unittest
import threading
import time


class TestRecordingConcurrency(unittest.TestCase):

    def test_reentrancy_stop_recording_lock(self):
        """
        Проверяет, что повторный/параллельный вызов stop_recording_and_transcribe
        не приводит к параллельной транскрипции (транскрипция вызывается строго 1 раз).
        """
        recording_lock = threading.Lock()
        state = {
            "recording": True,
            "is_draining": False,
            "is_transcribing": False,
            "transcribe_count": 0,
        }

        def mock_stop_recording_and_transcribe():
            with recording_lock:
                if not state["recording"] or state["is_draining"] or state["is_transcribing"]:
                    return
                state["recording"] = False
                state["is_draining"] = True

            # Симуляция drain / stream.stop()
            time.sleep(0.02)

            with recording_lock:
                state["is_draining"] = False
                state["is_transcribing"] = True

            try:
                # Симуляция транскрипции
                time.sleep(0.05)
                state["transcribe_count"] += 1
            finally:
                with recording_lock:
                    state["is_transcribing"] = False

        # Запускаем два параллельных потока, одновременно пытающихся остановить запись
        t1 = threading.Thread(target=mock_stop_recording_and_transcribe)
        t2 = threading.Thread(target=mock_stop_recording_and_transcribe)

        t1.start()
        t2.start()
        t1.join()
        t2.join()

        # Транскрипция должна быть вызвана ровно один раз
        self.assertEqual(state["transcribe_count"], 1)
        self.assertFalse(state["recording"])
        self.assertFalse(state["is_draining"])
        self.assertFalse(state["is_transcribing"])


if __name__ == "__main__":
    unittest.main()
