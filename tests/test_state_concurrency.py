"""Тесты конкурентности и атомарности AppState (S3)."""

from __future__ import annotations

import threading

from dicto.state import AppState, DictationMode


def test_try_begin_mode_allows_only_one_thread():
    state = AppState()
    barrier = threading.Barrier(2)
    results: list[bool] = []
    lock = threading.Lock()

    def worker(mode: DictationMode) -> None:
        barrier.wait()
        ok = state.try_begin_mode(mode)
        with lock:
            results.append(ok)

    t1 = threading.Thread(target=worker, args=(DictationMode.DICTATION,))
    t2 = threading.Thread(target=worker, args=(DictationMode.VOICE_EDIT,))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert sorted(results) == [False, True]
    assert state.current_mode in (DictationMode.DICTATION, DictationMode.VOICE_EDIT)

    state.finish_mode()
    assert state.current_mode == DictationMode.IDLE
    assert not state.live_dictation_event.is_set()
