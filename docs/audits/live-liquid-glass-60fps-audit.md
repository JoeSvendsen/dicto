# Forensic Audit Report: Плавное живое стекло панели управления (60 FPS Liquid Glass)

> Аудит по конвейеру TSP v2.1 (`REQ-1..REQ-5`, `docs/intents/live-liquid-glass-60fps.intent.md`).

## 1. Выявленные узкие места (подтверждено кодом и замерами на железе)
- `PIL.ImageGrab.grab(all_screens=True)`: **34.4 мс** синхронно в главном потоке Tkinter (`dicto/ui/liquid_glass.py:15-29`).
- `render_liquid_glass_panel` (420×560): **33.7 мс** (`2× GaussianBlur` 10.0 мс + 6× full-frame fancy indexing 10.6 мс + `float32` `inv_tint`/`add_layer`/`cards_overlay`/`3× np.where` 13.1 мс).
- `ImageTk.PhotoImage(img)`: **0.72 мс** (пересоздание вместо `PhotoImage.paste(img)` за **0.20 мс**).
- Фиксированный таймер `master.after(90, ...)` в `dicto/ui/dashboard.py:291` → реальные **~6.3 FPS** и фризы UI на 69 мс каждый кадр.
- `on_drag_motion` (`dicto/ui/dashboard.py:524-536`) вообще не обновляет фон во время перетаскивания (только `on_drag_end`).

## 2. Проверка 5 ситуативных гипотез
1. **Абстрактный метод в `PlatformAdapter`:** `dicto/platform/base.py:148-150` уже использует non-abstract метод с дефолтом (`get_window_title`). Новый метод захвата экрана (`create_screen_capturer`) обязан быть non-abstract с дефолтом `return None`, чтобы не сломать mock/dummy-адаптеры в тестах.
2. **Мультимонитор / выход за границы экрана / `None` от `dxcam`:** `on_drag_motion` не ограничивает `(x, y)` границами экрана. Если окно уехало за край или пересекает мониторы, DXGI/`dxcam` должен бесшовно откатываться на `BitBlt`. Кроме того, `dxcam.grab()` возвращает `None` при неизменном кадре — контракт capturer обязан разделять `FRAME` / `UNCHANGED` / `ERROR`, иначе `render_liquid_glass_panel(None, ...)` нарисует фальшивый градиент.
3. **Жизненный цикл Tkinter + фоновый поток:** `close()`, `_reopen()` (Calm Mode, i18n), `toggle()`, `<FocusOut>`, смена ASR-движка могут мгновенно пересоздать окно с другой высотой `h`. Взаимодействие воркер ↔ UI строго через lock-защищённый single-slot mailbox (latest-frame-wins) + `_session_gen` + `stop_event` + проверка `frame.size == (w, h)`. Воркер никогда не вызывает Tk API.
4. **DPI / `WDA_EXCLUDEFROMCAPTURE` / статичный режим:** `win32.py:500-502` вызывает `SetWindowDisplayAffinity(root_hwnd, 0x11)`, но игнорирует возвращаемый `BOOL` — нужно проверять и логировать warning при отказе. В `win32_capture.py` обязательно явно задать 64-битные `argtypes`/`restype` для всех GDI-функций (`GetDC`, `CreateCompatibleDC`, `CreateDIBSection`, `SelectObject`, `BitBlt`, `DeleteObject`, `DeleteDC`, `ReleaseDC`). Статичный режим `get_live_glass() == False` (`withdraw -> capture -> deiconify`) сохранить полностью нетронутым.
5. **Граница `tests/test_platform_boundary.py`:** `_is_win32_impl` разрешает `platform/win32*`, поэтому `dicto/platform/win32_capture.py` проходит проверку без ослабления правила; `dxcam`/GDI/Win32-вызовы строго внутри `dicto/platform/win32_capture.py`.

## 3. Ключевые рекомендации для плана
- Запекать `cards_overlay` + `inv_tint` + `add_layer` + `inside_mask` один раз на сессию `show()` в предвычисленные `uint16` Q8 таблицы; рефракцию считать только по `rim_idx` (~20.5% пикселей) с быстрым `BoxBlur` → рендер `<= 10–12 мс` (< 16 мс) без потери оптики.
- Хранить в `DashboardWindow` один `ImageTk.PhotoImage` на сессию и обновлять через `photo.paste(img)` (**0.2 мс**).
- В `BitBlt`-режиме вместо `shot.resize((32, 32)).tobytes()` использовать быстрое сравнение прореженного NumPy-среза + проверку `(x, y, w, h)` и адаптивный backoff в простое с мгновенным `wake_event` при перетаскивании.
