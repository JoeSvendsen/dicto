# План реализации: Плавное живое стекло панели управления (до 60 кадров/с)

## 0. Человеческое резюме для Gate 1

### Что изменится для пользователя
- **REQ-1:** Когда пользователь прокручивает страницы или смотрит видео за открытой панелью управления, матовое стекло с линзовым преломлением, цветными краями, чёткими бликами, ровными скруглёнными углами и стеклянными карточками обновляется плавно — до 60 кадров в секунду, без заметного отставания.
- **REQ-2:** Когда пользователь перетаскивает панель мышью, отпускает её или нажимает кнопки, окно остаётся отзывчивым без подвисаний, фон за стеклом пересчитывается на лету сразу вслед за движением окна, а при открытии панель сразу появляется с готовым фоном конечного положения без сдвигов и мелькания.
- **REQ-3:** Когда пользователь открывает панель на современной системе, автоматически включается быстрый системный захват экрана; если он недоступен или сбился (нет отдельной видеокарты, удалённый рабочий стол, нет дополнительного модуля, окно уехало за край монитора или между мониторами), система без сбоев автоматически переключается на универсальный резервный захват.
- **REQ-4:** Когда картинка за панелью не меняется, программа вообще не пересчитывает стекло и не обновляет изображение в окне, и не нагружает процессор холостыми проверками; в резервном режиме при спокойном экране она сама реже проверяет фон, а при первом движении сзади или сдвиге окна мгновенно возвращается к полной скорости.
- **REQ-5:** Весь системный захват экрана аккуратно вынесен в отдельный системный слой, само окно панели защищено от попадания в снимок экрана ещё до появления на экране, режим с выключенным живым стеклом работает по-старому, а все автоматические проверки проекта проходят на 100 процентов.

### Вариант Б — Что я додумал и какие ограничения добавил от себя
- **Защита от «зеркального тоннеля», если система отказалась скрывать панель от захвата:** по умолчанию, если операционная система не разрешает скрыть окно панели от снимков экрана (например, на старой сборке), программа пишет предупреждение в журнал и на время этого открытия автоматически переключается на разовый статичный снимок фона (при открытии и после перетаскивания), чтобы окно не начало снимать само себя — *(можешь изменить — оставить живое обновление с предупреждением)*.
- **Снижение частоты проверок в резервном режиме при покое (и ограничение опроса в быстром режиме):** в резервном режиме при неподвижном экране проверки фона замедляются примерно с 60 до 4 раз в секунду (не реже одного раза в четверть секунды) и мгновенно разгоняются обратно при первом движении или сдвиге окна; в быстром режиме опрос тоже ограничен примерно 60 разами в секунду, чтобы не греть процессор впустую — *(можешь убрать или изменить порог)*.
- **Дополнительный лёгкий модуль системного захвата:** для максимальной плавности ставится необязательный модуль только для вашей операционной системы (около 1–2 МБ); если его нет или он не запустился, автоматически работает встроенный резервный захват без ошибок — *(согласовано, можешь изменить)*.
- **Объединение частых сдвигов при перетаскивании:** при очень быстром движении мышью промежуточные позиции окна объединяются, и фон пересчитывается не чаще примерно 60 раз в секунду, чтобы не тратить ресурсы впустую — *(можешь убрать)*.
- **Разовое переключение на резервный захват при выходе за край монитора:** если окно сдвинули за пределы основного монитора, на второй монитор или быстрый захват не выдал свежий кадр для новой позиции, этот кадр мгновенно снимается универсальным резервным захватом; при фатальном сбое быстрый захват отключается до закрытия панели с предупреждением в журнал — *(можешь изменить поведение)*.
- **Короткое ожидание при закрытии и сохранение фонового потока при переоткрытии:** при закрытии панели окно ждёт остановки фоновой работы не дольше 50 миллисекунд, чтобы не подвисать; при быстром переоткрытии (смена языка или режима спокойствия) фоновый поток переиспользуется только если он ещё жив, чтобы избежать конфликта с системным захватом — *(можешь убрать или изменить)*.
- **Ожидание первого кадра при открытии до 100 миллисекунд:** если система ещё запускает быстрый захват в момент открытия панели, окно не ждёт дольше 100 миллисекунд — оно плавно проявляется с мягкой подложкой и сразу подменяет её настоящим фоном по готовности первого кадра — *(можешь изменить)*.
- **Полное сравнение кадров в резервном режиме вместо упрощённого сжатия:** чтобы не пропускать мелкие изменения (например, мигающий курсор или тонкий текст), резервный режим сравнивает снимок целиком в памяти (около десятой доли миллисекунды) — *(можешь изменить)*.

### Что сознательно НЕ делаем
- Не переписываем панель управления на другой графический каркас и не переводим проект на другие языки программирования.
- Не меняем дизайн, расположение и состав кнопок, тексты, переводы и логику работы самой панели.
- Не отправляем изменения в удалённый репозиторий.

---

## 1. Метаданные, Якорь замысла и Таблица трассировки `REQ-1..REQ-5`

- **Статус:** `[Hardened]`
- **Дата:** `2026-12-30`
- **Slug:** `live-liquid-glass-60fps`
- **Исходные артефакты:**
  - Замысел (Gate 0 approved): [live-liquid-glass-60fps.intent.md](file:///c:/Projects/whisper-type/docs/intents/live-liquid-glass-60fps.intent.md)
  - Аудит и замеры: [live-liquid-glass-60fps-audit.md](file:///c:/Projects/whisper-type/docs/audits/live-liquid-glass-60fps-audit.md)
  - Отчёт критики: [live-liquid-glass-60fps-critique.md](file:///c:/Projects/whisper-type/docs/critiques/live-liquid-glass-60fps-critique.md)
- **Вне скоупа (Non-Goals):** смена UI-фреймворка/языка, правки дизайна/кнопок/i18n/бизнес-логики Dashboard, `git push`.

### Таблица трассировки `REQ-1..REQ-5`

| REQ | Срез | Параллельные ветки (Mirror-Flows) | Целевые файлы | Бизнес-тест |
|---|---|---|---|---|
| **REQ-1** [Изменение] | Срез 2, Срез 4 | `live_glass=True` (DXGI / BitBlt); внешние вызовы `render_liquid_glass_panel` и `draw_glass_card` | `dicto/ui/liquid_glass.py`, `dicto/ui/dashboard.py`, `tests/test_liquid_glass_perf.py`, `tests/test_paste_and_dashboard.py` | Гибрид `1/2-res refract + 1/1-res uint16`: медиана `GlassSessionRenderer.render_frame(420×560) <= 16.0 мс` (ориентир живого бенчмарка `<= 12 мс`); в `1/1` сохранены чёткие 1px блики, границы `cards_overlay` и скруглённая маска `outer_bg_rgb=(1,1,1)` без алиасинга; `render_liquid_glass_panel` обратно совместим |
| **REQ-2** [Изменение] | Срез 3, Срез 4 | `live_glass=True` (`on_drag_motion` и `on_drag_end` → `_refresh_backdrop_at_current_pos`); `_reopen()` (Calm Mode, i18n, новая высота `h`); `_animate_in` (112 мс); `close()` во время кадра; смерть воркера | `dicto/ui/dashboard.py`, `tests/test_live_glass_worker.py`, `tests/test_paste_and_dashboard.py` | Воркер без Tk API; `on_drag_motion` и `on_drag_end` используют `worker.update_rect(...)` (0 синхронных `ImageGrab`); `_reopen()` переиспользует только живой воркер через атомарный `configure_session`; UI обновляет кадр только через `self._bg_photo.paste(img)` (`< 2 мс`); `_live_glass_tick` стартует после финального шага `_animate_in` и останавливается при мёртвом/отсутствующем воркере; кадры чужого `session_gen`/`(w, h)` отбрасываются |
| **REQ-3** [Новое] | Срез 1, Срез 5 | DXGI (`dxcam`, `output_idx=0`); авто-откат на `BitBlt` (`ImportError`, `dxcam_factory() -> None`, сбой init, RDP, `out_of_bounds`, мультимонитор, `dxgi_no_frame_for_new_rect`, невалидный `shape/dtype`); `platform is None` / `create_screen_capturer() -> None` | `dicto/platform/base.py`, `dicto/platform/win32_capture.py`, `dicto/platform/win32.py`, `pyproject.toml`, `tests/test_win32_capture.py` | При недоступности/ошибке DXGI, выходе за границы `output_idx=0`, `dxcam_factory() -> None` или отсутствии `dxcam` система без падений переключается на `BitBlt` (отдельный `self._prev_bgra` + переиспользуемый `DIBSection`) и продолжает отдавать `FRAME`; `dxcam` добавлен в опциональные зависимости Windows |
| **REQ-4** [Изменение] | Срез 1, Срез 3, Срез 4 | `DXGI` (`UNCHANGED` + pacing `16 мс`, 0% busy-spin); `BitBlt` (`UNCHANGED` + адаптивный backoff + мгновенный сброс); одноразовый `force` на `_rect_seq` | `dicto/platform/win32_capture.py`, `dicto/ui/dashboard.py`, `tests/test_win32_capture.py`, `tests/test_live_glass_worker.py`, `tests/test_paste_and_dashboard.py` | На `UNCHANGED` capturer не рендерит (`0` рендеров и `0` `paste()`); `force` потребляется ровно 1 раз на `_rect_seq`; `DXGI` делает pacing `_wake_event.wait(max(0, 0.016 - elapsed))`; `BitBlt` backoff растёт `16 → 32 → 64 → 125 → 250 мс` и мгновенно сбрасывается при `FRAME` или новом `_rect_seq` |
| **REQ-5** [Новое] | Срез 1, Срез 4, Срез 5 | `live_glass=False` (статичный режим не тронут); dummy/mock `PlatformAdapter` (без `create_screen_capturer`, `apply_window_chrome -> None`); отказ `SetWindowDisplayAffinity` (`BOOL == 0` → `False` → статичный откат по D-08) | `dicto/platform/base.py`, `dicto/platform/win32_capture.py`, `dicto/platform/win32.py`, `dicto/ui/dashboard.py`, `tests/test_platform_boundary.py`, `tests/test_win32_capture.py`, `tests/test_paste_and_dashboard.py` | `test_platform_boundary.py` зелёный без ослабления; `SetWindowDisplayAffinity` вызывается при `alpha == 0.0` до шага 1 `_animate_in`, имеет 64-битные `argtypes/restype`, при `0` логирует `warning` и возвращает `False` → статичный откат без «зеркального тоннеля»; при `live_glass=False` воркер не запускается; весь `pytest` зелёный |

---

## 2. Архитектурный дизайн

### 2.1. Контракт захвата экрана в `dicto/platform/base.py`
- `CaptureStatus(str, Enum)`: `FRAME = "frame"`, `UNCHANGED = "unchanged"`, `ERROR = "error"`.
- `@dataclass(frozen=True) class CaptureResult`: `status`, `frame: Optional[Any] = None` (C-contiguous `np.ndarray` `(h, w, 3)` `uint8` `RGB`), `reason: Optional[str] = None`, `fatal: bool = False`.
- `class ScreenCapturer(Protocol)`: `active_backend: str`, `grab(x, y, width, height, *, force: bool = False) -> CaptureResult`, `close() -> None`.
- Non-abstract метод в `PlatformAdapter`: `def create_screen_capturer(self) -> Optional[ScreenCapturer]: return None`.

### 2.2. Системный захват в `dicto/platform/win32_capture.py` и [win32.py](file:///c:/Projects/whisper-type/dicto/platform/win32.py)
- `DxgiScreenCapturer`: ленивый импорт `dxcam` (+ DI `_dxcam_factory` для тестов); по умолчанию `output_idx=0` с границами `(origin_x=0, origin_y=0, width, height)`. Если `_dxcam_factory() -> None` или ошибка инициализации → фатальный `ERROR` (`fatal=True`). Проверяет вхождение `(x, y, x+w, y+h)` в границы монитора; `out_of_bounds` или `None` при смене `rect`/`force` → нефатальный `ERROR` (`fatal=False`); `None` при неизменном `rect` → `UNCHANGED`. Валидирует возвращаемый кадр (`ndim == 3`, `shape == (h, w, 3)`, `dtype == np.uint8`, `np.ascontiguousarray` при неконтигуальном буфере; иначе `ERROR` с `fatal=True`). Идемпотентный `close()` (вызывает `release()` не более одного раза).
- `BitBltScreenCapturer`: явные 64-битные `argtypes`/`restype` для всех GDI-функций (`GetDC`, `ReleaseDC`, `CreateCompatibleDC`, `DeleteDC`, `CreateDIBSection`, `SelectObject`, `DeleteObject`, `BitBlt`), переиспользуемый `DIBSection` (32-bit top-down) + `mem_dc`. Детекция изменений выполняется против **отдельного неалиасированного буфера** `self._prev_bgra: Optional[np.ndarray]` (никогда не ссылка на view `DIBSection`) через `np.array_equal` + проверку `(x, y, w, h)`; при `FRAME` копирует текущий кадр в `self._prev_bgra`, конвертирует BGRA→RGB. Идемпотентный `close()` в правильном порядке освобождения GDI-ресурсов.
- `AdaptiveScreenCapturer`: пробует `DxgiScreenCapturer`; при `fatal=False` снимает один кадр через ленивый `BitBltScreenCapturer`, оставляя DXGI живым; при `fatal=True` логирует `warning`, закрывает DXGI и навсегда переключает сессию на `BitBlt`.
- `Win32Platform`: переопределяет `create_screen_capturer()` → `create_win32_screen_capturer()`. В `apply_window_chrome(..., exclude_from_capture=True)` ([win32.py](file:///c:/Projects/whisper-type/dicto/platform/win32.py)) использует уже заданные в `_bind_win32_types` 64-битные `argtypes/restype` для `SetWindowDisplayAffinity`, проверяет возвращаемый `BOOL`, при `0` / отсутствии API / исключении логирует `warning` и возвращает `False` (в остальных случаях — `True`). Заглушки/моки, возвращающие `None`, в `DashboardWindow` трактуются как «не отказ» (`res is False` проверяется строго).

### 2.3. Гибридный `GlassSessionRenderer` (`1/2-res refract + 1/1-res uint16`) в `dicto/ui/liquid_glass.py`
- **В `1/2-res` (только то, что и так размыто):** понижающая выборка, быстрый `BoxBlur` (`1/4` для центра, `1/2` для ободка) и линзовая рефракция/хроматика ободка (предрасчитанные 1D flat-индексы `int32` только по пикселям ободка в `1/2-res`), затем плавный апскейл размытого/преломлённого буфера до `(h, w)`.
- **В `1/1-res` (полная чёткость без алиасинга):**
  - Предзапечённые на сессию коэффициенты композита в `uint16` Q8 без переполнения (`max = 255*256+128 = 65408 <= 65535`):
    - `mul_q8 = np.rint(np.clip(inv_tint * (1 - c_alpha), 0, 1) * 256).astype(np.uint16)` (снаружи `inside_mask` = `0`).
    - `add_u8 = np.clip(np.rint(add_layer * (1 - c_alpha) + c_rgb * c_alpha), 0, 255).astype(np.uint16)` (снаружи `inside_mask` = `outer_bg_rgb = (1, 1, 1)`).
  - Тонкие `1px` блики, чёткие границы `cards_overlay` и скруглённая маска `outer_bg_rgb = (1, 1, 1)` применяются строго в **полном разрешении `1/1`**.
  - Применение: `((buf_u16 * mul_q8 + 128) >> 8) + add_u8`, clamp в `uint8`.
- `GlassSessionRenderer.render_frame(rgb: np.ndarray) -> Image.Image` и `render_image(bg_image: Optional[Image.Image]) -> Image.Image`.
- 100% обратная совместимость `render_liquid_glass_panel`, `build_cards_overlay`, `draw_glass_card`, `capture_screen_region`, `make_fallback_backdrop`.

### 2.4. Фоновый воркер `_LiveGlassWorker` и интеграция в [dashboard.py](file:///c:/Projects/whisper-type/dicto/ui/dashboard.py)
- `_LiveGlassWorker(threading.Thread)` (`daemon=True`) создаёт и закрывает `ScreenCapturer` строго в `run()` (с `finally: capturer.close()`). Не обращается к Tk API.
- Lock-защищённое состояние: `_target`, `_rect_seq`, `_force_pending_seq`, `_session_gen`, `_renderer`, `_mailbox` (latest-frame-wins), `_session_ready: threading.Event`, `_wake_event`, `_stop_event`, `_backoff_s`.
- `configure_session(session_gen, renderer, x, y, w, h, *, force=True) -> threading.Event`: атомарно под lock сбрасывает `_mailbox`, обновляет `_session_gen`/`_renderer`/`_target`, делает `++_rect_seq`, выставляет одноразовый `_force_pending_seq = _rect_seq` (если `force=True`), создаёт новый `_session_ready`, сбрасывает `_backoff_s` до `0.016`, будит `_wake_event.set()` и возвращает `_session_ready`.
- `update_rect(x, y, w, h, *, force=True)`: атомарно под lock обновляет `_target`, делает `++_rect_seq`, выставляет `_force_pending_seq` (если `force`), сбрасывает `_backoff_s` до `0.016`, будит `_wake_event.set()`.
- Цикл `run()`: под lock читает текущие `_target`, `_rect_seq`, одноразово забирает `force = (_force_pending_seq == _rect_seq)` (сбрасывая `_force_pending_seq = None`), и **до** вызова `grab()` вызывает `_wake_event.clear()`, чтобы не потерять параллельное пробуждение.
  - На `FRAME`: рендерит кадр через `_renderer`, кладёт в `_mailbox` с тегом `(session_gen, w, h)`, ставит `_session_ready.set()`, сбрасывает `_backoff_s = 0.016`.
  - На `UNCHANGED`: `0` вызовов рендера; для `BitBlt` растит `_backoff_s` (`0.016 → 0.032 → 0.064 → 0.125 → 0.250`); для `DXGI` держит `interval_s = 0.016`.
  - На `ERROR`: `0` вызовов рендера (не подменять на градиент), `_session_ready` не блокирует UI сверх `100 мс`.
  - В конце **каждой** итерации (включая `DXGI` + `UNCHANGED`): `_wake_event.wait(timeout=max(0.0, interval_s - elapsed))` (0% busy-spin).
- `DashboardWindow`:
  - Состояние сессии: `_session_gen`, `_session_live_glass: bool`, `_worker: Optional[_LiveGlassWorker]`.
  - `show()`:
    1. Считает финальные `(x, y_end)` и `cards_overlay`, собирает `GlassSessionRenderer`.
    2. Если `self._is_live_glass_enabled()` и `self._platform is not None`: переиспользует `_worker` **только** при `self._worker is not None and self._worker.is_alive()`, иначе создаёт и запускает новый. Вызывает `ready = worker.configure_session(gen, renderer, x, y_end, w, h, force=True)` и ждёт `ready.wait(timeout=0.1)` **до показа нового окна** (если не успел — ставит мягкую подложку `make_fallback_backdrop`).
    3. Создаёт `win` с `alpha=0.0`, вызывает `res = self._platform.apply_window_chrome(win.winfo_id(), ..., exclude_from_capture=True)` строго **до** шага 1 `_animate_in`.
    4. Если `res is False` (по умолчанию **D-08**): логирует `warning`, ставит `self._session_live_glass = False`, останавливает воркер (`self._stop_worker()` → `self._worker = None`), оставляет уже снятый до показа окна чистый первый кадр; дальнейшие перетаскивания пойдут через штатный `withdraw -> capture -> deiconify`.
    5. Во время 112-мс `_animate_in` (7 шагов × 16 мс) `worker.update_rect` **не вызывается**; `_live_glass_tick(win)` запускается один раз на финальном шаге `_animate_in` (только если `self._session_live_glass`).
  - `_live_glass_tick(win)`: если `self.window is not win` → стоп. Если `self._worker is None or not self._worker.is_alive()` → одноразовый `warning` (если `self._session_live_glass`), `self._live_after_id = None`, стоп (без вечного `after(16)`). Забирает кадр из mailbox, сверяет `(session_gen, w, h)`, делает `self._bg_photo.paste(img)` (`< 2 мс`).
  - `on_drag_motion` и `_refresh_backdrop_at_current_pos()` (вызывается из `on_drag_end`): при `self._session_live_glass` делегируют в `worker.update_rect(nx, ny, self._win_w, self._win_h, force=True)` (0 синхронных захватов в UI-потоке); при выключенном живом стекле или откате по D-08 работает нетронутая ветка `withdraw -> capture -> deiconify`.
  - `close(keep_worker=False)`: при `keep_worker=False` вызывает `worker.stop()` + `join(timeout=0.05)` и **всегда** сбрасывает `self._worker = None`; `_reopen()` вызывает `close(keep_worker=self._session_live_glass)`.

---

## 3. Critique Remediation Log (`D-01..D-08`)

| ID | Статус | Закрытие в плане |
|---|---|---|
| `D-01` | `ACCEPTED` | Раздел 2.3 + Срез 2: гибрид `1/2-res refract + 1/1-res uint16` (1px блики, `cards_overlay`, маска `(1,1,1)` в `1/1`); блокирующий порог теста `<= 16.0 мс` по `REQ-1`. |
| `D-02` | `ACCEPTED` | Раздел 2.4 + Срез 4: ветка live в `_refresh_backdrop_at_current_pos()` переведена на `worker.update_rect(..., force=True)`. |
| `D-03` | `ACCEPTED` | Раздел 2.4 + Срезы 3–4: атомарный `configure_session(...) -> Event`, проверка `is_alive()` при переиспользовании, `self._worker = None` в `close(keep_worker=False)`. |
| `D-04` | `ACCEPTED` | Раздел 2.4 + Срез 3: одноразовый `force` на `_rect_seq`, pacing `_wake_event.wait(max(0, interval_s - elapsed))` для `DXGI` и `BitBlt`, очистка `_wake_event` до `grab()`. |
| `D-05` | `ACCEPTED` | Раздел 2.4 + Срез 4: первый кадр под `(x, y_end)` до показа окна; `apply_window_chrome(..., exclude_from_capture=True)` при `alpha=0.0`; `_live_glass_tick` стартует после финального шага `_animate_in` (без `update_rect` в анимации). |
| `D-06` | `ACCEPTED` | Раздел 2.2 + Срез 1: `output_idx=0` (`origin=(0,0)`), `dxcam_factory() -> None`, валидация `shape/dtype/C-contiguous`, идемпотентный `release()`, отдельный `self._prev_bgra`, 64-битные GDI/user32 `argtypes/restype`. |
| `D-07` | `ACCEPTED` | Раздел 2.4 + Срез 4: `_live_glass_tick` завершает цикл `after(16)` при `self._worker is None or not self._worker.is_alive()`. |
| `D-08` | `USER_DECISION_NEEDED` | Раздел 0 («Вариант Б») + Раздел 2.2/2.4 + Срез 4: по умолчанию статичный откат при `apply_window_chrome -> False` + `warning`; раскрыто пользователю на Gate 1. |

---

## 4. Proof of Non-Patching (5/5 PASS)
- **Нет скрытых лимитов / магических чисел:** `16 мс` и `60 Гц` следуют из `REQ-1`; лимиты `250 мс`, `50 мс` и `100 мс` явно вынесены в раздел 0 («Вариант Б»).
- **Нет race-костылей (`sleep`, `setTimeout`):** синхронизация исключительно на `Lock`, `_rect_seq`, `_wake_event.wait(timeout=...)`, `session_ready: Event`.
- **Нет глушения симптомов:** `warning` на фатальном отказе DXGI, на отказе `WDA_EXCLUDEFROMCAPTURE` и на неожиданной смерти воркера; `0` рендеров на `ERROR` (без градиента-заглушки).
- **Нет пропущенных параллельных веток:** покрыты `on_drag_motion`, `on_drag_end` (`_refresh_backdrop_at_current_pos`), `_reopen()`, мёртвый воркер, `live_glass=False`, `platform is None`, отказ `WDA_EXCLUDEFROMCAPTURE`, внешние вызовы `render_liquid_glass_panel` и `draw_glass_card`.
- **Нет скрытой деградации визуала/данных:** `1/2-res` строго ограничен размытием и рефракцией ободка; `1px` блики, `cards_overlay` и скруглённая маска `outer_bg_rgb=(1,1,1)` идут в `1/1-res`; `self._prev_bgra` не алиасится с `DIBSection`.

---

## 5. Пошаговый вертикальный TDD-план реализации

### Срез 1 — Контракт системного захвата и изоляция Win32 (`REQ-3`, `REQ-5`)
- **RED:** `tests/test_win32_capture.py` (DI-фейки: `DxgiScreenCapturer` `output_idx=0` / `UNCHANGED` / `out_of_bounds` / `dxgi_no_frame_for_new_rect` / `dxcam_factory() -> None` / невалидный `shape/dtype` / идемпотентный `release()` / fatal fallback; `BitBltScreenCapturer` `UNCHANGED` / отдельный `self._prev_bgra` без алиасинга / reuse DIB / resize / BitBlt error / 64-битные `argtypes/restype` / close order; `PlatformAdapter` default `None`; `SetWindowDisplayAffinity` `argtypes/restype` + `BOOL == 0` → `warning` и возврат `False` из `apply_window_chrome`).
- **GREEN:** `dicto/platform/base.py`, `dicto/platform/win32_capture.py`, `dicto/platform/win32.py`.
- **VERIFY:** `.\venv\Scripts\python.exe -m pytest tests/test_win32_capture.py tests/test_platform_boundary.py -v`.

### Срез 2 — Гибридный предзапечённый `GlassSessionRenderer` (`REQ-1`, `REQ-5`)
- **RED:** `tests/test_liquid_glass_perf.py` (оптические слои: маска `(1,1,1)` в `1/1` без алиасинга, матовый центр, `1/2-res` преломление и хроматика ободка, `1/1-res` 1px блики и чёткие границы `cards_overlay`; отсутствие overflow `uint16` на белом `(255,255,255)`; медиана `render_frame(420×560) <= 16.0 мс`; обратная совместимость `render_liquid_glass_panel` и краевых размеров `3×3`).
- **GREEN:** `dicto/ui/liquid_glass.py`.
- **VERIFY:** `.\venv\Scripts\python.exe -m pytest tests/test_liquid_glass_perf.py tests/test_paste_and_dashboard.py -v`.

### Срез 3 — Фоновый воркер `_LiveGlassWorker` (`REQ-2`, `REQ-4`)
- **RED:** `tests/test_live_glass_worker.py` (без Tk API: `UNCHANGED` → `0` рендеров; `ERROR` → `0` рендеров и нет градиента; pacing `_wake_event.wait` на `DXGI` + `UNCHANGED` без busy-spin; `BitBlt` backoff до `0.25 с` и сброс на `update_rect`/`FRAME`; одноразовый `force` на `_rect_seq`; атомарный `configure_session` с очисткой `_mailbox`, новым `session_ready` и сбросом backoff; `create_screen_capturer() -> None` чисто завершает воркер; `stop()` закрывает capturer в `finally`).
- **GREEN:** `_LiveGlassWorker` в `dicto/ui/dashboard.py`.
- **VERIFY:** `.\venv\Scripts\python.exe -m pytest tests/test_live_glass_worker.py -v`.

### Срез 4 — Интеграция в `DashboardWindow` и Mirror-Flows (`REQ-1`, `REQ-2`, `REQ-4`, `REQ-5`)
- **RED:** Расширение `tests/test_paste_and_dashboard.py` (`PhotoImage.paste(img)` за `< 2 мс` и `0` вызовов при пустом mailbox; отбрасывание чужого `session_gen`/`(w, h)`; `on_drag_motion` и `on_drag_end` / `_refresh_backdrop_at_current_pos` вызывают `worker.update_rect` с `0` вызовов `ImageGrab`; `_reopen()` переиспользует только живой воркер и вызывает `configure_session`; `close(keep_worker=False)` сбрасывает `self._worker = None`; `apply_window_chrome(..., exclude_from_capture=True)` вызывается при `alpha=0.0` до шага 1 `_animate_in`, а `_live_glass_tick` стартует только после финального шага `_animate_in` и останавливается при мёртвом/отсутствующем воркере; при `apply_window_chrome -> False` (D-08) выполняется статичный откат без «зеркального тоннеля»; `apply_window_chrome -> None` не ломает live-режим; `live_glass=False` сохраняет `withdraw -> capture -> deiconify`).
- **GREEN:** Интеграция в `dicto/ui/dashboard.py`.
- **VERIFY:** `.\venv\Scripts\python.exe -m pytest tests/test_paste_and_dashboard.py tests/test_live_glass_worker.py -v`.

### Срез 5 — Установка `dxcam`, `pyproject.toml`, живой бенчмарк и полная верификация (`REQ-1`, `REQ-3`, `REQ-5`)
- **CHANGES:** Добавить опциональную зависимость `dxcam; sys_platform == 'win32'` в `pyproject.toml`; установить `dxcam` в `venv` (`.\venv\Scripts\pip.exe install dxcam`).
- **VERIFY:** Живой замер времени кадра (`DXGI` + `BitBlt` fallback + `GlassSessionRenderer` ориентир `<= 12 мс` + `PhotoImage.paste`) на текущей машине + полный прогон `.\venv\Scripts\python.exe -m pytest -q` (100% зелёный, включая `test_platform_boundary.py`).
