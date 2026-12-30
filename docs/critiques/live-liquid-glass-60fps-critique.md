# Отчёт критики плана: live-liquid-glass-60fps

Вердикт Такта 3B (`adversarial-reviewer`): **`REJECTED / BLOCKED`** (4 `IN-SCOPE BLOCKER`, 3 `IN-SCOPE RISK`, 1 `USER_DECISION_NEEDED`).

## Дельты для усиления (`D-01..D-08`)
- **`D-01` [IN-SCOPE BLOCKER]:** Порог юнит-теста `<= 12 мс` рискует флакать на `full-res Q8` (`14.28 мс`). Зафиксировать гибрид `1/2-res refract + 1/1-res uint16` (`10.58 мс`), а блокирующий порог в `tests/test_liquid_glass_perf.py` задать по `REQ-1`: медиана `<= 16.0 мс` (`<= 12 мс` — ориентир живого бенчмарка Среза 5).
- **`D-02` [IN-SCOPE BLOCKER]:** Ветка `live_glass=True` в `_refresh_backdrop_at_current_pos()` (вызывается из `on_drag_end`) осталась на синхронном `ImageGrab`. Перевести её на `worker.update_rect(nx, ny, w, h, force=True)` (ветку `live_glass=False` не трогать) + тест.
- **`D-03` [IN-SCOPE BLOCKER]:** При `_reopen()` с `keep_worker=True` нужен атомарный `configure_session(session_gen, renderer, x, y, w, h, *, force=True) -> threading.Event` со сбросом `_mailbox`, новым `session_ready`, `++_rect_seq`, одноразовым `force=True` и сбросом backoff. Переиспользовать воркер только при `live_glass=True and worker is not None and worker.is_alive()`. В `close(keep_worker=False)` сбрасывать `self._worker = None`.
- **`D-04` [IN-SCOPE BLOCKER]:** `force` потребляется атомарно 1 раз на `_rect_seq`; при `DXGI` + `UNCHANGED` обязательно pacing-ожидание `_wake_event.wait(timeout=max(0.0, 0.016 - elapsed))` (без busy-spin 100% CPU).
- **`D-05` [IN-SCOPE RISK]:** `apply_window_chrome(..., exclude_from_capture=True)` вызывается до шага `_animate_in` с `alpha > 0`; синхронизация координат при 112-мс анимации (обновлять `worker.update_rect(x, y, w, h, force=False)` на шагах `_animate_in` или стартовать `_live_glass_tick` по завершении анимации).
- **`D-06` [IN-SCOPE RISK]:** Уточнить для `DxgiScreenCapturer`: границы `output_idx=0` (`origin=(0,0)`), `dxcam_factory() -> None`, валидация `shape/dtype/C-contiguous`, идемпотентный `release()`. Для `BitBltScreenCapturer`: отдельный буфер `self._prev_bgra` без алиасинга с `DIBSection`. Для `SetWindowDisplayAffinity`: проверить 64-битные `argtypes/restype`.
- **`D-07` [IN-SCOPE RISK]:** В `_live_glass_tick` останавливать `after(16, ...)`, если `self._worker is None or not self._worker.is_alive()`.
- **`D-08` [USER_DECISION_NEEDED]:** Вынести в Вариант Б на Gate 1 развилку при отказе `SetWindowDisplayAffinity`: оставить живое обновление с предупреждением в журнале или автоматически откатываться на разовый статичный снимок при открытии и после перетаскивания.
