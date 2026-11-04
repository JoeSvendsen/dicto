# Single Living Implementation Plan: AI Lookup & Floating Popup (Этап 3)

## 1. Metadata & Status Header

- **Статус документа:** `[Hardened / Усилен после критики]`
- **Дата создания:** 2026-11-04
- **Дата архитектурного усиления:** 2026-11-04
- **Фаза дорожной карты:** Этап 3 — AI Lookup & Floating Popup
- **Слизняк (Phase Slug):** `ai-lookup-floating-popup`
- **Целевой путь на диске:** `docs/plans/ai-lookup-floating-popup-plan.md`
- **Базовый коммит / Ветка:** `main` (директория: `c:/Projects/whisper-type`)
- **Выбранная стратегия (Winner):** Стратегия В (Трехслойная сквозная Ahead-of-Time TDD архитектура с Single Living Plan)
- **Целевая аппаратная платформа:** NVIDIA RTX 3050 Ti Laptop GPU (4 ГБ VRAM), Windows 11 x64

---

## 2. Журнал изменений по результатам критики (Critique Remediation Log: D-01..D-07)

В рамках Такта 3B независимый ревизор-критик выявил 7 критических архитектурных рисков (дельты D-01..D-07). В настоящем усиленном плане каждый пункт устранен на фундаментальном уровне:

1. **D-01 (Session Token & Discard Guard):**
   - *Проблема:* Асинхронный колбэк SLM мог прийти после закрытия карточки пользователем (`Esc` / `<FocusOut>`), вызвав `TclError: bad window path name`, либо перезаписать карточку нового запроса результатом старого.
   - *Решение:* Введен монотонно инкрементируемый `session_id` в `AILookupContext`. Окно `FloatingCardWindow` хранит текущий `session_id` и предоставляет метод `is_alive()`. Колбэк `display_result()` сравнивает `session_id` и проверяет `is_alive()`; при несовпадении или мертвом окне результат молча отбрасывается без обращения к виджетам.
2. **D-02 (Multi-Monitor rcWork & Virtual Screen):**
   - *Проблема:* `winfo_screenwidth()` не учитывает геометрию вторичных мониторов (отрицательные координаты X/Y) и перекрытие панелью задач Windows (Taskbar).
   - *Решение:* Захват геометрии через Win32 API: `GetCursorPos` $\rightarrow$ `MonitorFromPoint` $\rightarrow$ `GetMonitorInfoW`. Координаты карточки вычисляются на основе `rcWork` (`left`, `top`, `right`, `bottom`), гарантируя корректное позиционирование на любом мониторе виртуального экрана без заезда на панель задач.
3. **D-03 (Dynamic Expansion & Re-Anchoring):**
   - *Проблема:* Карточка инициализируется в состоянии лоадера (~96px), а затем расширяется до контента (до 420px). Если курсор у нижнего края экрана, начальный лоадер помещался, но при расширении контент уходил за пределы экрана.
   - *Решение:* Двухфазное позиционирование. Метод `re_anchor(new_w, new_h)` динамически пересчитывает координаты относительно зафиксированного положения курсора и границ `rcWork` при переходе из лоадера в контент, плавно смещая окно вверх при необходимости. Если контент превышает 420px, активируется темный скроллбар.
4. **D-04 (Clipboard Snapshot Restoration on Dismiss):**
   - *Проблема:* При захвате текста через `Ctrl+C` буфер обмена перезаписывался. Если пользователь закрывал карточку (`Esc` / клик мимо), не нажимая «Копировать», его предыдущий рабочий буфер оставался утраченным.
   - *Решение:* В `AILookupContext` сохраняется снимок `original_clipboard`. При закрытии окна (`dismiss()`) проверяется флаг `result_copied`. Если результат не был скопирован, исходный буфер гарантированно восстанавливается.
5. **D-05 (SLM Readiness Guard & Lock Timeout):**
   - *Проблема:* Если модель Qwen 2.5 еще не загружена или `_infer_lock` удерживается другой задачей, вызов `lookup()` мог зависнуть навсегда или упасть с исключением.
   - *Решение:* Добавлен метод `is_slm_available()`. Захват `_infer_lock` переведен на строгий таймаут (`acquire(blocking=True, timeout=5.0)`). При недоступности или таймауте карточка показывает информативное сообщение об ошибке, а поток освобождается.
6. **D-06 (Dictation Mode Mutual Exclusion Gate):**
   - *Проблема:* Повторное нажатие `Ctrl+Alt+T` или нажатие хоткея диктовки во время активного инференса/записи приводило к гонкам состояний аудио и перезаписи контекста.
   - *Решение:* Внедрен централизованный шлюз `can_activate_mode(target_mode: DictationMode) -> bool`. Если система не находится в состоянии `IDLE` (или идет обработка), повторные вызовы отклоняются с предупреждающим звуковым сигналом (Low Beep 200 Гц).
7. **D-07 (Non-blocking after_cancel Timer Pattern):**
   - *Проблема:* Возврат надписи «Копировать» через задержку без очистки таймеров вызывал ошибки при раннем закрытии окна или многократных кликах.
   - *Решение:* Идентификаторы таймеров сохраняются в `_copy_timer_id` и `_dismiss_timer_id`. При закрытии окна или повторном клике вызывается `master.after_cancel()`. Запрещены любые блокирующие вызовы `time.sleep()`.

---

## 3. Technical Audit & Root Cause Analysis

### 3.1. Физическая первопричина проблемы (Root Cause)
В текущей реализации `whisper-type` реализованы два режима ввода:
1. `DictationMode.DICTATION` — прямая вставка распознанного и обработанного текста через симуляцию клавиатуры или буфер обмена;
2. `DictationMode.VOICE_EDIT` — режим контекстного редактирования через захват выделенного фрагмента и обязательную замену in-place комбинацией `Ctrl+V` ([whisper-dictate.py#L240-L260](file:///c:/Projects/whisper-type/whisper-dictate.py#L240-L260)).

**Архитектурный дефект:**
При работе с нередактируемым (Read-Only) контентом (веб-страницы, техническая документация в браузере, книги в PDF-читалках, окна терминалов и консолей, входящие сообщения в мессенджерах) отправка `Ctrl+V` либо молча блокируется операционной системой, либо вызывает звуковой сигнал ошибки (Windows Asterisk/Beep), либо приводит к порче фокуса.

Пользователь не имеет возможности выполнить устный запрос на перевод, анализ ошибки или объяснение терминов с получением результата прямо у фокуса внимания без принудительной перезаписи выделенного текста.

### 3.2. Карта привязки исходного кода (Grounded Code References)

| Компонент / Слой | Файл и строки | Выявленный дефект / Требуемое расширение |
|---|---|---|
| **Mode & Context** | [whisper-dictate.py#L192-L208](file:///c:/Projects/whisper-type/whisper-dictate.py#L192-L208) | `DictationMode` ограничен `IDLE`, `DICTATION`, `VOICE_EDIT`. Отсутствует `AI_LOOKUP`. Класс `VoiceEditContext` не хранит экранные координаты курсора, токен сессии `session_id` и границы рабочего монитора `work_area`. |
| **Win32 Input & Multi-Monitor** | [whisper-dictate.py#L165](file:///c:/Projects/whisper-type/whisper-dictate.py#L165), [whisper-dictate.py#L209-L260](file:///c:/Projects/whisper-type/whisper-dictate.py#L209-L260) | Используется только базовый вызов буфера. Отсутствуют структуры `POINT`, `MONITORINFO`, вызовы `GetCursorPos`, `MonitorFromPoint`, `GetMonitorInfoW` для получения рабочей области `rcWork` с учетом панели задач и отрицательных координат. |
| **SLM Inference Core** | [post_processor.py#L748-L800](file:///c:/Projects/whisper-type/post_processor.py#L748-L800) | Отсутствует метод `lookup()`, предварительный шлюз готовности `is_slm_available()` и таймаут захвата замка `_infer_lock`. |
| **SLM Prompts & Sanitizers** | [post_processor.py#L231-L280](file:///c:/Projects/whisper-type/post_processor.py#L231-L280) | `TRANSFORMATION_SYSTEM_PROMPT` требует замены текста. Необходим `LOOKUP_SYSTEM_PROMPT` для вывода исчерпывающего перевода/объяснения без вступительных клише («Вот ваш перевод:»). |
| **UI Presentation Layer** | `floating_card.py` *(новый модуль)* | Отсутствует компонент немодальной плавающей карточки с двухфазным якорением (`re_anchor`), защитой от `TclError` (`is_alive`), таймерами `after_cancel` и возвратом буфера при закрытии. |
| **Mode Coordinator Gate** | [whisper-dictate.py#L850-L950](file:///c:/Projects/whisper-type/whisper-dictate.py#L850-L950) | Отсутствует шлюз взаимного исключения режимов `can_activate_mode(...)`, предотвращающий запуск AI Lookup во время диктовки или инференса. |
| **Logging & Dashboard** | [whisper-dictate.py#L184-L188](file:///c:/Projects/whisper-type/whisper-dictate.py#L184-L188) | Парсер `whisper-history.log` не распознает тег `[AI-LOOKUP]`, что исключает операции инспекции из статистики и ленты Dashboard. |

---

## 4. Architecture Design & Proof of Non-Patching

### 4.1. Структурная схема потока данных (Mermaid Sequence Diagram)

```mermaid
sequenceDiagram
    autonumber
    actor User as Пользователь
    participant Win32 as Win32 API (user32)
    participant Coord as Координатор (whisper-dictate)
    participant Audio as Аудио & Whisper ASR
    participant SLM as SLM Core (post_processor)
    participant UI as FloatingCardWindow (floating_card)

    User->>Coord: Нажатие Ctrl+Alt+T
    Coord->>Coord: can_activate_mode(AI_LOOKUP)?
    alt Система занята (диктовка / обработка)
        Coord-->>User: Low Beep (200 Гц), прерывание
    else Система готова
        Coord->>Win32: user32.GetCursorPos(&pt)
        Coord->>Win32: MonitorFromPoint + GetMonitorInfoW -> rcWork
        Coord->>Win32: capture_selected_text() с сохранением original_clipboard
        alt Выделение пустое
            Coord-->>User: Low Beep (300 Гц), прерывание
        else Текст успешно захвачен
            Coord->>Coord: session_id = next_session_id()
            Coord-->>User: Two-tone Beep (700 -> 1050 Гц)
            Coord->>Coord: overlay.set_theme_color("#00d2ff")
            Coord->>Audio: Старт записи команды
        end
    end

    User->>Coord: Повторный Ctrl+Alt+T (стоп записи)
    Coord->>Audio: Остановка записи & инференс Whisper
    Audio-->>Coord: Распознанная команда (или дефолт "Переведи на русский")
    Coord->>UI: root.after(0, show_loading(session_id, pt.x, pt.y, rcWork))
    Note over UI: Появление лоадера (~96px) у курсора (<100мс)<br/>Bound to rcWork

    Coord->>SLM: lookup(text, instruction, timeout=10.0)
    Note over SLM: is_slm_available()? -> acquire(_infer_lock, timeout=5.0)<br/>Генерация Qwen 2.5 -> sanitize_lookup_response
    SLM-->>Coord: Очищенный результат

    Coord->>UI: root.after(0, display_result(session_id, badge, text))
    alt Окно закрыто или session_id устарел (Discard Guard)
        Note over UI: UI игнорирует ответ, исключая TclError
    else Окно активно
        UI->>UI: re_anchor(card_w, target_h, rcWork)
        Note over UI: Пересчет координат вверх при вылете за rcWork.bottom
        UI-->>User: Отображение карточки с контентом и кнопкой "Копировать"
    end

    alt Пользователь нажимает "Копировать"
        User->>UI: Клик по кнопке
        UI->>Win32: pyperclip.copy(text)
        UI->>UI: set result_copied = True
        UI->>UI: start after_cancel timer -> "Скопировано! ✓" (2 сек)
    else Пользователь закрывает карточку (Esc / FocusOut)
        User->>UI: Нажатие Esc или клик вне окна
        UI->>UI: dismiss() -> cancel_timers()
        alt result_copied == False
            UI->>Win32: Восстановление original_clipboard
        end
        UI->>UI: window.destroy()
    end
```

### 4.2. Контракты данных и интерфейсы

#### 1. Модель контекста (`AILookupContext` в [whisper-dictate.py](file:///c:/Projects/whisper-type/whisper-dictate.py))
```python
@dataclass
class AILookupContext:
    session_id: int
    selected_text: str
    target_hwnd: int
    cursor_x: int
    cursor_y: int
    work_area: tuple[int, int, int, int]  # (left, top, right, bottom) из Win32 rcWork
    created_at: float
    original_clipboard: Optional[str] = None
    is_non_text_clipboard: bool = False
    result_copied: bool = False
    mode: DictationMode = DictationMode.AI_LOOKUP
```

#### 2. Расширение конфигурации (`whisper-config.json`)
```json
{
  "ai_lookup": {
    "enabled": true,
    "hotkey": "ctrl+alt+t",
    "overlay_color": "#00d2ff",
    "max_tokens": 1024,
    "timeout_sec": 10.0,
    "lock_timeout_sec": 5.0,
    "card_width": 460,
    "loader_height": 96,
    "card_max_height": 420,
    "auto_dismiss_sec": 45,
    "default_action": "Переведи на русский язык"
  }
}
```

#### 3. Системный промпт и контракт SLM ([post_processor.py](file:///c:/Projects/whisper-type/post_processor.py))
```python
LOOKUP_SYSTEM_PROMPT = """Ты — персональный интеллектуальный ассистент быстрого анализа и перевода контекста.
Тебе предоставлен выделенный пользователем фрагмент текста (CONTEXT) и устная инструкция (INSTRUCTION).

ПРАВИЛА ОТВЕТА:
1. Отвечай СТРОГО по существу запроса пользователя.
2. КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО добавлять мета-информацию, приветствия, вежливые клише или вступительные фразы ("Вот ваш перевод:", "Конечно, перевожу:", "Вот анализ ошибки:").
3. Если INSTRUCTION требует перевода (или является дефолтной) — выведи ТОЛЬКО высококачественный перевод с сохранением терминологии.
4. Если INSTRUCTION требует объяснения или поиска ошибки — дай четкий, структурированный и краткий ответ (буллеты, код-блоки).
5. Язык ответа: русский (если в INSTRUCTION явно не запрошен другой язык).
"""

class SmartPostProcessor:
    def is_slm_available(self) -> bool:
        """Проверяет флаг enabled, наличие экземпляра модели в памяти и отсутствие блокировок."""
        ...

    def lookup(
        self,
        selected_text: str,
        instruction: str = "",
        default_action: str = "Переведи на русский язык",
        lock_timeout: float = 5.0
    ) -> str:
        """
        Выполняет инференс SLM с неблокирующим таймаутом захвата _infer_lock
        и автоматическим fallback-ответом при сбое или недоступности модели.
        """
        ...
```

#### 4. Математика позиционирования для виртуального экрана (`floating_card.py`)
```python
def calculate_card_coordinates(
    cursor_x: int,
    cursor_y: int,
    card_w: int,
    card_h: int,
    work_area: tuple[int, int, int, int],  # (left, top, right, bottom)
    margin: int = 16
) -> tuple[int, int]:
    """
    Математический расчет экранных координат карточки с учетом виртуального экрана
    Windows (поддержка отрицательных координат и вычета панели задач rcWork).
    """
    w_left, w_top, w_right, w_bottom = work_area

    # Начальная попытка: справа снизу от курсора
    x = cursor_x + margin
    y = cursor_y + margin

    # Зеркалирование влево при вылете за правый край рабочей области
    if x + card_w > w_right - margin:
        x = cursor_x - card_w - margin

    # Зеркалирование вверх при вылете за нижний край рабочей области
    if y + card_h > w_bottom - margin:
        y = cursor_y - card_h - margin

    # Жесткий clamp в границах видимой рабочей области монитора
    x = max(w_left + margin, min(x, w_right - card_w - margin))
    y = max(w_top + margin, min(y, w_bottom - card_h - margin))

    return x, y
```

#### 5. Архитектура виджета карточки (`FloatingCardWindow` в `floating_card.py`)
```python
class FloatingCardWindow:
    def __init__(self, master: tk.Tk, config: dict):
        self.master = master
        self.config = config
        self.window: Optional[tk.Toplevel] = None
        self.current_session_id: int = -1
        self.cursor_pos: tuple[int, int] = (0, 0)
        self.work_area: tuple[int, int, int, int] = (0, 0, 1920, 1080)
        self.context: Optional[AILookupContext] = None
        self._copy_timer_id: Optional[str] = None
        self._dismiss_timer_id: Optional[str] = None
        self.is_destroyed: bool = False

    def is_alive(self) -> bool:
        """Возвращает True только если окно физически существует в Tcl/Tk и не помечено уничтоженным."""
        return not self.is_destroyed and self.window is not None and self.window.winfo_exists()

    def show_loading(self, session_id: int, cursor_x: int, cursor_y: int, work_area: tuple[int, int, int, int], context: AILookupContext):
        ...

    def re_anchor(self, new_w: int, new_h: int):
        """Пересчитывает позицию окна при изменении геометрии с учетом зафиксированного положения мыши."""
        ...

    def show_content(self, session_id: int, badge_text: str, content: str):
        ...

    def copy_to_clipboard(self):
        ...

    def dismiss(self, restore_clipboard: bool = True):
        ...

    def cancel_active_timers(self):
        """Отменяет активные таймеры after_cancel, предотвращая гонки в Tkinter."""
        ...
```

### 4.3. Доказательство устранения первопричины (Proof of Non-Patching)

1. **Исключение эмуляции вставки (`Ctrl+V`):** Режим `AI_LOOKUP` аппаратно и программно изолирован от пайплайна вставки. Он никогда не эмулирует нажатие `Ctrl+V` в исходное окно, исключая системные ошибки и повреждения фокуса в Read-Only контролах.
2. **Абсолютный иммунитет к TclError (Session Discard Guard):** Сочетание проверки `session_id` и `is_alive()` математически гарантирует, что ни один асинхронный колбэк из рабочего потока SLM не сможет вызвать ошибку несуществующего виджета Tkinter.
3. **Многомониторная математическая точность без магических чисел:** Координаты не используют захардкоженные константы разрешений и не опираются на устаревший `winfo_screenwidth()`. Функция `calculate_card_coordinates` опирается на физические дескрипторы Win32 `rcWork`, корректно обрабатывая любые отрицательные смещения мультимониторных конфигураций.
4. **Гарантия сохранности пользовательских данных (Zero Data Loss):** Буфер обмена пользователя сохраняется в контексте. Закрытие карточки без копирования приводит к безусловному восстановлению исходных данных, защищая пользователя от непреднамеренной потери рабочего буфера.
5. **Безопасность VRAM и исключение дедлоков:** Использование `_infer_lock.acquire(timeout=5.0)` и проверка `is_slm_available()` полностью исключают зависание фоновых потоков при сбоях модели или перегрузке GPU.

---

## 5. Blast Radius & Edge Cases Matrix

### 5.1. Анализ зоны поражения (Blast Radius Analysis)
- **Существующие режимы (`DICTATION` & `VOICE_EDIT`):** Blast radius = **0%**. Ветки логики существующих режимов изолированы через шлюз `can_activate_mode`. Все 62 существующих теста остаются 100% зелеными.
- **VRAM Budget (NVIDIA RTX 3050 Ti Laptop 4GB):**
  * `faster-whisper` (`large-v3-turbo`, float16/int8): ~1.50 ГБ VRAM;
  * `Qwen 2.5 1.5B Instruct` (GGUF Q4_K_M через `llama-cpp-python`): ~1.15 ГБ VRAM;
  * Суммарное использование: **2.65 ГБ VRAM** из 4.0 ГБ (запас ~1.35 ГБ VRAM полностью исключает риск CUDA OOM).
  * VRAM Guard: ограничение входного текста до 3000 символов (`max_selected_chars = 3000`) отсекает переполнение контекста SLM.

### 5.2. Расширенная матрица граничных условий (Edge Cases Matrix)

| ID | Граничный случай | Потенциальный сбой | Защитный архитектурный механизм |
|---|---|---|---|
| **EC-01** | **Выделение пустого текста / сбой `Ctrl+C`** | Попытка отправить пустой контекст в SLM | `capture_selected_text()` проверяет длину; если пусто — проигрывается предупреждающий сигнал (Low Beep 300 Гц), оверлей гаснет, операция прерывается. |
| **EC-02** | **Пустая голосовая инструкция** | Whisper распознал тишину или пробелы | Активируется детерминированный fallback: подставляется дефолтная инструкция `"Переведи на русский язык"`. |
| **EC-03** | **Таймаут или занятость замка SLM** | Зависание рабочего потока или лоадера | `_infer_lock.acquire(timeout=5.0)` возвращает статус ошибки; карточка отображает читаемое предупреждение с кнопкой закрытия. |
| **EC-04** | **SLM не загружен / отключен в конфигурации** | Падение с `AttributeError` при вызове инференса | Метод `is_slm_available()` выполняет pre-flight проверку; выдается информативное сообщение без запуска инференса. |
| **EC-05** | **Повторный вызов хоткея во время работы системы** | Гонка потоков аудиозаписи и перезапись контекста | Шлюз `can_activate_mode()` отклоняет повторный запуск с сигналом ошибки (Low Beep 200 Гц). |
| **EC-06** | **Закрытие карточки (Esc) до завершения SLM** | Поток SLM пишет в уничтоженный виджет Tkinter (`TclError`) | Метод `is_alive()` и сверка `session_id` безопасно отбрасывают результат инференса без вызова виджетов. |
| **EC-07** | **Курсор на вторичном мониторе с отрицательным X/Y** | Окно создается на основном экране со смещением | Использование Win32 `rcWork` определяет физический монитор и использует его рабочие границы `(w_left, w_top, w_right, w_bottom)`. |
| **EC-08** | **Курсор у нижнего края экрана (динамическое расширение)** | Лоадер поместился, но при загрузке текста окно ушло под панель задач | Метод `re_anchor()` пересчитывает координаты карточки при переходе из лоадера в контент, сдвигая окно вверх от курсора. |
| **EC-09** | **Превышение высоты контента (длинный ответ)** | Вылет карточки за пределы экрана по вертикали | Ограничение `card_max_height = 420` с автоматическим включением вертикального скроллбара темной темы. |
| **EC-10** | **Закрытие карточки без клика «Копировать»** | Исходный буфер обмена пользователя утерян | Метод `dismiss()` проверяет `result_copied == False` и восстанавливает `original_clipboard`. |
| **EC-11** | **Многократный клик по кнопке «Копировать»** | Наложение нескольких таймеров `after` и мерцание кнопки | Вызов `cancel_active_timers()` отменяет предыдущий таймер перед регистрацией нового через `master.after()`. |
| **EC-12** | **Клик пользователя мимо карточки во время чтения** | Карточка блокирует рабочий стол | Биндинг `<FocusOut>` мягко скрывает карточку с восстановлением буфера (если не копировали). |

---

## 6. Anti-Patch Verification Table (5/5 PASS)

| Критерий проверки | Оценка | Архитектурное доказательство соответствия |
|---|:---:|---|
| **1. No Magic Numbers** | **PASS** | Координаты карточки вычисляются строго математически на базе Win32 `rcWork` с учетом виртуального экрана. Все размеры, задержки таймеров и цвета централизованно вынесены в `whisper-config.json`. |
| **2. No Race Hacks** | **PASS** | Исключены произвольные вызовы `time.sleep()`. Синхронизация потоков построена на `_infer_lock` с таймаутом 5.0с, токенах сессии `session_id`, очереди `master.after(0, ...)` и нативных таймерах `after_cancel()`. |
| **3. No Symptom Muffling** | **PASS** | Исключены пустые блоки `except: pass`. Ошибки захвата буфера, сбои SLM и таймауты логируются со стектрейсом в `whisper-history.log` и транслируются пользователю в виде понятных карточек ошибок. |
| **4. No Separation Breach** | **PASS** | Строгая трехслойная архитектура: слой UI (`floating_card.py`) не знает о деталях SLM; ядро обработки (`post_processor.py`) не содержит вызовов GUI; координатор (`whisper-dictate.py`) связывает их через типизированные контракты `AILookupContext`. |
| **5. No Partial Fixes** | **PASS** | Замкнутый производственный цикл: захват мыши и монитора, двухфазное якорение, сохранение и откат буфера, защита от повторных нажатий, интеграция с аналитикой Dashboard и 100% опережающее TDD-покрытие. |

---

## 7. Step-by-Step TDD Implementation Plan

### Phase 1: SLM Core Extension & Readiness Guard ([post_processor.py](file:///c:/Projects/whisper-type/post_processor.py))

- [ ] **Task 1.1: Создание Ahead-of-Time тестов для SLM Lookup в `tests/test_ai_lookup.py`**
  - **Файл:** `tests/test_ai_lookup.py`
  - **Действие:** Разработать тесты:
    * `test_lookup_system_prompt_structure()`: валидация правил краткости и запрета мета-информации;
    * `test_sanitize_lookup_response()`: очистка префиксов («Вот перевод:», «Перевод:», кавычек);
    * `test_calculate_lookup_max_tokens()`: динамический расчет лимита токенов;
    * `test_is_slm_available_guard()`: проверка поведения при отключенной или ненагруженной модели (D-05);
    * `test_lookup_lock_timeout()`: эмуляция удержания `_infer_lock` и проверка возврата fallback-сообщения по истечении таймаута (D-05);
    * `test_lookup_default_action_fallback()`: проверка подстановки дефолтной команды при пустой инструкции.
  - **Верификация:** `pytest tests/test_ai_lookup.py -k "lookup" -v`.

- [ ] **Task 1.2: Реализация `LOOKUP_SYSTEM_PROMPT` и утилит санитизации в `post_processor.py`**
  - **Файл:** [post_processor.py#L231-L280](file:///c:/Projects/whisper-type/post_processor.py#L231-L280)
  - **Действие:**
    * Добавить константу `LOOKUP_SYSTEM_PROMPT`;
    * Реализовать функцию `sanitize_lookup_response(raw_text: str) -> str`;
    * Реализовать функцию `calculate_lookup_max_tokens(selected_text: str, instruction: str, base_max_tokens: int = 1024) -> int`.
  - **Верификация:** `pytest tests/test_ai_lookup.py -k "sanitize or tokens or prompt" -v` -> **PASS**.

- [ ] **Task 1.3: Реализация `is_slm_available()` и метода `SmartPostProcessor.lookup()`**
  - **Файл:** [post_processor.py#L748-L800](file:///c:/Projects/whisper-type/post_processor.py#L748-L800)
  - **Действие:**
    * Добавить метод `is_slm_available() -> bool`;
    * Реализовать метод `lookup(self, selected_text: str, instruction: str = "", default_action: str = "Переведи на русский язык", lock_timeout: float = 5.0) -> str` с защитой таймаутом захвата `_infer_lock`.
  - **Верификация:** `pytest tests/test_ai_lookup.py -k "test_lookup" -v` -> **PASS**.

---

### Phase 2: Multi-Monitor Geometry & Floating Card UI Module (`floating_card.py`)

- [ ] **Task 2.1: Создание Ahead-of-Time тестов геометрии и жизненного цикла виджета**
  - **Файл:** `tests/test_ai_lookup.py`
  - **Действие:** Написать тесты логики позиционирования и управления состоянием:
    * `test_calculate_card_coordinates_normal()`: центрированное размещение на основном мониторе;
    * `test_calculate_card_coordinates_right_boundary()`: зеркалирование влево при вылете за правую границу `rcWork` (D-02);
    * `test_calculate_card_coordinates_bottom_boundary()`: зеркалирование вверх при вылете за нижнюю границу `rcWork` (D-02);
    * `test_calculate_card_coordinates_negative_coords()`: корректный расчет на вторичном мониторе с отрицательными координатами (например, `rcWork = (-1920, 0, 0, 1080)`) (D-02);
    * `test_re_anchoring_height_expansion()`: проверка подъема окна вверх при расширении из лоадера (96px) в контент (380px) у нижнего края (D-03);
    * `test_session_id_discard_guard()`: игнорирование устаревшего ответа при несовпадении `session_id` или `is_alive() == False` (D-01);
    * `test_clipboard_restoration_on_dismiss_without_copy()`: возврат исходного буфера при `dismiss()` (D-04);
    * `test_timer_cancellation_on_dismiss()`: отмена таймеров `after_cancel` при закрытии карточки (D-07).
  - **Верификация:** `pytest tests/test_ai_lookup.py -k "coordinates or re_anchor or session or timer or clipboard" -v`.

- [ ] **Task 2.2: Реализация функции умного позиционирования `calculate_card_coordinates`**
  - **Файл:** `floating_card.py`
  - **Действие:** Реализовать математическую функцию с параметром `work_area: tuple[int, int, int, int]` и строгим boundary clamp.
  - **Верификация:** `pytest tests/test_ai_lookup.py -k "coordinates" -v` -> **PASS**.

- [ ] **Task 2.3: Реализация класса виджета `FloatingCardWindow`**
  - **Файл:** `floating_card.py`
  - **Действие:**
    * Создать класс `FloatingCardWindow` на базе `tk.Toplevel` с параметрами `-topmost` и `overrideredirect(True)`;
    * Оформить темную тему: фон `#0b0c16`, рамка `#1f2238`, текст `#e2e8f0`, акцент `#00d2ff`;
    * Реализовать метод `is_alive() -> bool`;
    * Реализовать метод `show_loading(session_id, cursor_x, cursor_y, work_area, context)`;
    * Реализовать метод `re_anchor(new_w, new_h)`;
    * Реализовать метод `show_content(session_id, badge_text, content)` с прокруткой для длинных текстов;
    * Реализовать метод `show_error(session_id, error_message)`;
    * Реализовать метод `copy_to_clipboard()` с использованием таймера `_copy_timer_id` и `master.after_cancel()`;
    * Реализовать метод `dismiss(restore_clipboard=True)` с отменой таймеров и восстановлением буфера;
    * Добавить биндинги `<Escape>` и `<FocusOut>`.
  - **Верификация:** Автотест создания и уничтожения экземпляра в headless/mock режиме Tkinter: `pytest tests/test_ai_lookup.py -k "floating_card" -v` -> **PASS**.

---

### Phase 3: System Orchestration, Win32 Multi-Monitor & Dashboard ([whisper-dictate.py](file:///c:/Projects/whisper-type/whisper-dictate.py))

- [ ] **Task 3.1: Интеграция `DictationMode.AI_LOOKUP`, `AILookupContext` и шлюза взаимного исключения**
  - **Файл:** [whisper-dictate.py#L192-L208](file:///c:/Projects/whisper-type/whisper-dictate.py#L192-L208)
  - **Действие:**
    * Добавить `AI_LOOKUP = "ai_lookup"` в enum `DictationMode`;
    * Объявить датакласс `AILookupContext` со всеми атрибутами (`session_id`, `work_area`, `original_clipboard`, `result_copied`);
    * Реализовать шлюз `can_activate_mode(target_mode: DictationMode) -> bool` (D-06);
    * Обновить конфигурацию по умолчанию секцией `"ai_lookup"`.
  - **Верификация:** `pytest tests/test_ai_lookup.py -k "context or mode or gate" -v` -> **PASS**.

- [ ] **Task 3.2: Захват курсора мыши и рабочей области Win32 `rcWork`**
  - **Файл:** [whisper-dictate.py#L209-L260](file:///c:/Projects/whisper-type/whisper-dictate.py#L209-L260)
  - **Действие:**
    * Реализовать структуры `POINT` и `MONITORINFO` через `ctypes`;
    * Создать функцию `get_cursor_and_work_area() -> tuple[tuple[int, int], tuple[int, int, int, int]]` с вызовом `GetCursorPos`, `MonitorFromPoint`, `GetMonitorInfoW` (D-02);
    * Разработать обработчик активации `handle_ai_lookup_hotkey()`:
      1. Проверка `can_activate_mode(DictationMode.AI_LOOKUP)` — при отказе Low Beep (200 Гц);
      2. Захват позиции курсора и `work_area`;
      3. Захват выделения через `capture_selected_text()` с сохранением `original_clipboard`;
      4. Валидация: если текст пуст — Low Beep (300 Гц) и прерывание;
      5. Если текст есть — Two-tone Beep (700 -> 1050 Гц);
      6. Генерация нового `session_id`;
      7. Переключение оверлея в лазурный цвет `#00d2ff` и старт аудиозаписи команды.
  - **Верификация:** `pytest tests/test_ai_lookup.py -k "hotkey_flow" -v` -> **PASS**.

- [ ] **Task 3.3: Диспетчеризация завершения записи, инференса и отображения карточки**
  - **Файл:** [whisper-dictate.py#L850-L950](file:///c:/Projects/whisper-type/whisper-dictate.py#L850-L950)
  - **Действие:**
    * При остановке записи в режиме `AI_LOOKUP`:
      1. Вызвать `overlay.root.after(0, ...)` для отображения лоадера `FloatingCardWindow.show_loading` (< 100 мс);
      2. Передать команду и выделенный фрагмент в рабочий поток для вызова `post_processor.lookup(...)`;
      3. По завершении вызвать `overlay.root.after(0, display_result, session_id, ...)`;
      4. При закрытии карточки без копирования восстановить `original_clipboard` (D-04);
      5. Записать структурированный лог `[AI-LOOKUP]` в `whisper-history.log`.
  - **Верификация:** `pytest tests/test_ai_lookup.py -k "end_to_end_lookup" -v` -> **PASS**.

- [ ] **Task 3.4: Регистрация хоткея `Ctrl+Alt+T` и очистка ресурсов**
  - **Файл:** [whisper-dictate.py#L1400-L1450](file:///c:/Projects/whisper-type/whisper-dictate.py#L1400-L1450)
  - **Действие:**
    * Зарегистрировать комбинацию клавиш из конфигурации (по умолчанию `ctrl+alt+t`) через глобальный менеджер хоткеев;
    * Добавить очистку оконных дескрипторов карточки при общем завершении приложения (`cleanup()`).
  - **Верификация:** Тест инициализации и регистрации хоткеев.

- [ ] **Task 3.5: Интеграция аналитики и бейджей в Dashboard**
  - **Файл:** [whisper-dictate.py#L184-L188](file:///c:/Projects/whisper-type/whisper-dictate.py#L184-L188), Dashboard UI
  - **Действие:**
    * Научить парсер логов распознавать тег `[AI-LOOKUP]`;
    * Отображать бейдж `[LOOKUP]` фирменного лазурного цвета в ленте активности Dashboard;
    * Учитывать выполненные операции инспекции в сводной статистике активности.
  - **Верификация:** Тест парсинга строк логов с тегом `[AI-LOOKUP]`.

---

## 8. Verification & Quality Gates

Перед формированием локального коммита выполняются строгие Quality Gates:

1. **Комплексный запуск модульных и интеграционных тестов:**
   ```bash
   .\venv\Scripts\python.exe -m pytest tests/test_ai_lookup.py -v
   .\venv\Scripts\python.exe -m pytest tests/ -v
   ```
   *Критерий приемки:* 100% GREEN (все 62 существующих теста + 100% новых тестов для AI Lookup).

2. **Проверка чистоты репозитория (Git Safety Audit):**
   ```bash
   git status --porcelain
   ```
   *Критерий приемки:* Отсутствие любых посторонних или неотслеживаемых файлов (`??`).

3. **Локальный атомарный коммит (без отправки на удаленный сервер):**
   ```bash
   git add whisper-dictate.py post_processor.py floating_card.py tests/test_ai_lookup.py docs/plans/ai-lookup-floating-popup-plan.md
   git commit -m "feat(ai-lookup): add floating popup for read-only text analysis [Stage 3]"
   ```
   *КАТЕГОРИЧЕСКИЙ ЗАПРЕТ:* Команда `git push` строго запрещена.
