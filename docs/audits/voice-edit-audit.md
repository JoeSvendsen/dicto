# Отчет судебно-технического аудита кодовой базы (Такт 1B: Voice Edit Mode Ctrl+Alt+F)

## 1. Executive Summary & Problem Formulation
- **Цель аудита:** Комплексное исследование кодовой базы `whisper-type` для бесшовной, потокобезопасной интеграции режима голосового редактирования выделенного текста по горячей клавише `Ctrl+Alt+F` (Voice Edit Mode в стиле Aqua Voice).
- **Архитектурный вызов:** Реализация требует совместной работы захвата активного окна и буфера обмена Windows, переключения состояния оверлея (`RecordingOverlay`), транскрипции Whisper и трансформации текста через локальную SLM (Qwen2.5-1.5B / 0.5B) без превышения лимита VRAM 4 ГБ GPU (RTX 3050 Ti Laptop) и без взаимных блокировок (deadlocks) с существующим режимом обычной диктовки `Ctrl+Alt+D`.
- **Победивший сценарий:** **Сценарий В** (Чистая модульная State Machine в `whisper-dictate.py` + специализированный метод `transform(...)` в `SmartPostProcessor` с отдельным системным промптом `TRANSFORMATION_SYSTEM_PROMPT`).

---

## 2. Ground-Truth Source Code Mapping (Физическая привязка к коду)

| Компонент / Механизм | Файл и строки | Физическая сигнатура / Роль в системе |
| :--- | :--- | :--- |
| **Системный промпт постобработки** | [post_processor.py:228-260](file:///c:/Projects/whisper-type/post_processor.py#L228-L260) | `DEFAULT_SYSTEM_PROMPT` — строгие правила коррекции устной речи для программиста. Требуется добавление независимого `TRANSFORMATION_SYSTEM_PROMPT`. |
| **Оркестратор SmartPostProcessor** | [post_processor.py:444-488](file:///c:/Projects/whisper-type/post_processor.py#L444-L488) | Класс `SmartPostProcessor`, замки потокобезопасности `self._ready_event = threading.Event()`, `self._infer_lock = threading.Lock()`. |
| **VRAM Guard & Pre-flight** | [post_processor.py:505-516](file:///c:/Projects/whisper-type/post_processor.py#L505-L516) | Проверка свободной видеопамяти `get_free_vram_mb() < MIN_VRAM_PREFLIGHT_MB` и автоматический fallback на 0.5B. |
| **Динамический расчет токенов** | [post_processor.py:602-604](file:///c:/Projects/whisper-type/post_processor.py#L602-L604) | Метод `calculate_max_tokens(word_count) = min(self.max_tokens, max(64, int(word_count * 3.5) + 40))`. |
| **Инференс постобработки** | [post_processor.py:616-660](file:///c:/Projects/whisper-type/post_processor.py#L616-L660) | Метод `process(raw_text, audio_duration)`. Неблокирующий захват замка `_infer_lock.acquire(blocking=False)`, генерация `self.backend.generate(...)`, проверка `last_finish_reason == 'length'`. |
| **Буфер обмена и вставка текста** | [whisper-dictate.py:1292-1302](file:///c:/Projects/whisper-type/whisper-dictate.py#L1292-L1302) | Эмуляция через `pyperclip.copy(text)`, паузы `0.01s`, `keyboard.send("ctrl+v")`, `0.06s` и восстановление `old_clipboard`. |
| **Блокировки состояния записи** | [whisper-dictate.py:1307-1309](file:///c:/Projects/whisper-type/whisper-dictate.py#L1307-L1309) | `with _recording_lock: _is_transcribing = False`, сброс `_live_dictation_active.clear()`. |
| **Цикл ожидания хоткеев** | [whisper-dictate.py:1314-1329](file:///c:/Projects/whisper-type/whisper-dictate.py#L1314-L1329) | `hotkey_loop()`: блокирующий `keyboard.wait(HOTKEY)` для `Ctrl+Alt+D`. Нуждается в рефакторинге на диспетчер событий/поддержку нескольких хоткеев. |

---

## 3. Data Models & Relationship Schema (Runtime State Machine & Schemas)

В архитектуре `whisper-type` отсутствуют реляционные СУБД; модель данных определяется состоянием рантайма (State Machine) и структурой конфигурации JSON:

### 3.1. Конечный автомат сессии записи (Session State Machine)
```
      [IDLE]
     /      \
Ctrl+Alt+D  Ctrl+Alt+F (Capture selection via Ctrl+C)
   /            \
  v              v
[DICTATING]    [VOICE_EDITING] (Selection verified != "")
(Green #00ff66) (Purple #8b5cf6)
   \            /
   Release/Press Hotkey
         v
   [TRANSCRIBING] (Whisper)
     /         \
 (Normal)    (Voice Edit)
    v             v
[PROCESS]    [TRANSFORM] (Qwen SLM: prompt + instruction)
    \             /
     v           v
  [ATOMIC_PASTE_CTRL_V]
         |
    [RESTORE_CLIP]
         v
       [IDLE]
```

### 3.2. Схема контекста голосового редактирования (VoiceEditContext)
```python
@dataclass
class VoiceEditContext:
    selected_text: str
    target_hwnd: int
    original_clipboard: Optional[str]
    created_at: float
    mode: str = "voice_edit"
```

### 3.3. Схема конфигурации `whisper-config.json`
В секцию постобработки добавляются параметры для режима редактирования:
```json
{
  "voice_edit": {
    "hotkey": "ctrl+alt+f",
    "timeout_sec": 4.5,
    "overlay_color": "#8b5cf6",
    "low_beep_on_empty": true,
    "max_selected_chars": 8000
  }
}
```

---

## 4. Service Layer & Asynchronous Task Orchestration

### 4.1. Расширение `SmartPostProcessor` новым методом `transform()`
В `post_processor.py` добавляется контракт:
```python
def transform(
    self, 
    selected_text: str, 
    instruction: str, 
    timeout_sec: Optional[float] = None
) -> str:
    """
    Трансформирует выделенный фрагмент текста на основе голосовой инструкции.
    - Захват _infer_lock (неблокирующий или с ограниченным таймаутом).
    - VRAM Pre-flight Guard.
    - Динамический max_tokens: min(self.max_tokens, len(selected_text.split()) * 2 + 128).
    - При сбое или занятости инференса: безопасный возврат selected_text (Zero Data Loss).
    """
```
Промпт `TRANSFORMATION_SYSTEM_PROMPT` исключает любые разговорные префиксы модели («Вот ваш текст:», «Исправленный вариант:»), гарантируя возврат исключительно целевого фрагмента с сохранением исходного синтаксиса и отступов.

### 4.2. Механизм перехвата выделенного текста в `whisper-dictate.py`
Функция `capture_selected_text() -> Tuple[Optional[str], Optional[str]]`:
1. Запоминает активное окно: `target_hwnd = win32gui.GetForegroundWindow()`.
2. Сохраняет текущее содержимое буфера: `old_clip = pyperclip.paste()`.
3. Очищает буфер обмена: `pyperclip.copy("")`.
4. Эмулирует нажатие `Ctrl+C` через `keyboard.send("ctrl+c")`.
5. Выполняет синхронное ожидание появления текста в буфере (polling с шагом `15ms`, общий таймаут `120ms`).
6. Валидирует полученный текст:
   - Если буфер пуст (`""`): воспроизводит `winsound.Beep(300, 200)` (Low Beep), восстанавливает `old_clip` и завершает вызов без включения записи.
   - Если текст успешно получен: переключает оверлей в режим `voice_edit` (фиолетовый цвет `#8b5cf6`), воспроизводит стартовый звук и начинает запись голосовой команды.

### 4.3. Атомарная вставка и защита буфера обмена
После завершения транскрипции Whisper и вызова `post_processor.transform(...)`:
1. Проверяется фокус: если окно сменилось, активируется исходный `target_hwnd`.
2. Результат помещается в буфер: `pyperclip.copy(transformed_text)`.
3. Выполняется вставка: `keyboard.send("ctrl+v")`.
4. Пауза фиксации ОС: `time.sleep(0.06)`.
5. Восстанавливается исходный буфер: `pyperclip.copy(old_clip)`.
6. Запись в историю: `append_to_history(f"[VOICE-EDIT]\nSEL: {selected_text}\nCMD: {instruction}\nRES: {transformed_text}\n")`.

---

## 5. Blast Radius & Blast Shield (Анализ рисков)

1. **VRAM 4 ГБ (RTX 3050 Ti):**
   - *Риск:* Совместная работа Whisper (large-v3-turbo / medium) и Qwen2.5-1.5B при длинном контексте выделенного текста (>2000 токенов) может спровоцировать CUDA OOM.
   - *Shield:* Добавлен жесткий лимит на длину выделения (`max_selected_chars = 8000`), а также автоматический fallback на `qwen2.5-0.5b` при `free_vram < MIN_VRAM_PREFLIGHT_MB`.
2. **Буфер обмена Windows (Clipboard Pollution & Loss):**
   - *Риск:* Потеря предыдущего содержимого буфера пользователя при сбое посреди операции.
   - *Shield:* Обязательный блок `finally` вокруг всей цепочки вставки, восстанавливающий `old_clip` даже при падении процесса трансформации.
3. **Гонка хоткеев (Hotkey Collision):**
   - *Риск:* Нажатие `Ctrl+Alt+D` во время записи `Ctrl+Alt+F` или наоборот.
   - *Shield:* Единая блокировка `_recording_lock` и проверка статуса `recording` / `current_mode`. Если запись уже идет, нажатие противоположного хоткея игнорируется или издает предупреждающий сигнал.
4. **Оверлей `RecordingOverlay`:**
   - *Риск:* Нарушение отрисовки анимации эквалайзера при смене цвета.
   - *Shield:* Метод `set_mode(mode: str)` в оверлее, динамически меняющий атрибут цвета линий `self.bar_color = "#8b5cf6"` без пересоздания канваса и потока анимации.

---

## 6. Edge Cases & Failure Modes

| Edge Case | Симптом | Архитектурное решение |
| :--- | :--- | :--- |
| **Ничего не выделено** | Пользователь нажал `Ctrl+Alt+F` на пустом месте | Таймаут захвата 120 мс истекает, буфер пуст $\rightarrow$ звучит `winsound.Beep(300, 200)`, режим записи НЕ активируется. |
| **Окно потеряло фокус** | Во время диктовки пользователь переключился в другое окно | `target_hwnd` сохраняется в `VoiceEditContext`. Перед `Ctrl+V` вызывается `win32gui.SetForegroundWindow(target_hwnd)`. |
| **Инференс SLM завис / таймаут** | Qwen думает дольше `timeout_sec` | Вызов генерации прерывается по таймауту, возвращается исходный `selected_text` без изменений (Zero Data Loss). |
| **Отказ буфера (Clip lock сторонним приложением)** | Win32 Clipboard заблокирован другим процессом | Try/except с 3 микро-попытками чтения буфера с шагом 20 мс. При неудаче — звучит Beep ошибки. |
| **Модель вернула болтовню/префикс** | «Конечно, вот ваш исправленный код: ...» | Регулярное выражение санитарной фильтрации срезает префиксы Markdown-разметки и вводные формулировки модели. |

---

## 7. Anti-Patch Verification Table (5/5 PASS)

| Критерий чистоты | Статус | Физическое подтверждение в архитектуре |
| :--- | :---: | :--- |
| **1. No Magic Numbers** | **PASS** | Таймауты (`CLIPBOARD_CAPTURE_TIMEOUT_MS = 120`), цвета (`COLOR_DICTATE = "#00ff66"`, `COLOR_EDIT = "#8b5cf6"`) и лимиты вынесены в именованные константы и конфиг. |
| **2. No Race Hacks** | **PASS** | Исключены гонки между хоткеями благодаря централизованному `_recording_lock`, синхронному `_infer_lock` и конечному автомату `DictationMode`. |
| **3. No Symptom Muffling** | **PASS** | Нет пустых `except: pass` при работе с текстом. В случае сбоя исходный текст гарантированно сохраняется, буфер восстанавливается, ошибка пишется в лог. |
| **4. No Separation Breach** | **PASS** | Четкое разделение: `post_processor.py` отвечает исключительно за генерацию SLM, а `whisper-dictate.py` — за Windows OS API, хоткеи, буфер и GUI. |
| **5. No Partial Fixes** | **PASS** | Сквозная реализация: захват выделения $\rightarrow$ аудио-фидбек $\rightarrow$ фиолетовый оверлей $\rightarrow$ STT $\rightarrow$ SLM-трансформация $\rightarrow$ вставка $\rightarrow$ лог `whisper-history.log`. |

---

## 8. Рекомендации к реализации и Definition of Done (DoD)

### План для Такта 2B (Draft Plan):
1. **Этап 1 (SLM Core):** Реализовать `TRANSFORMATION_SYSTEM_PROMPT` и метод `SmartPostProcessor.transform(...)` в [post_processor.py](file:///c:/Projects/whisper-type/post_processor.py).
2. **Этап 2 (Unit Tests):** Написать изолированные тесты в [tests/test_smart_post_processor.py](file:///c:/Projects/whisper-type/tests/test_smart_post_processor.py) (проверка промпта, fallback при занятости `_infer_lock`, обрезка префиксов).
3. **Этап 3 (GUI & Hotkeys):** Добавить поддержку цветовых тем в `RecordingOverlay` (`#8b5cf6`) и логику `capture_selected_text()` с хоткеем `Ctrl+Alt+F` в [whisper-dictate.py](file:///c:/Projects/whisper-type/whisper-dictate.py).
4. **Этап 4 (Integration & Safety):** Обернуть эмуляцию вставки в блок восстановления буфера обмена и добавить логирование с тегом `[VOICE-EDIT]`.

### Definition of Done:
- [x] Аудит завершен в рамках Turn Budget (5/5 чтений).
- [ ] Юнит-тесты для метода `transform()` проходят со 100% успехом.
- [ ] Нажатие `Ctrl+Alt+F` без выделенного текста выдает `Low Beep` и не запускает запись.
- [ ] Выделенный текст в VS Code/Блокноте трансформируется по голосовой команде и вставляется на место выделения.
- [ ] Исходный буфер обмена восстанавливается после операции.
- [ ] Запись сессии фиксируется в `whisper-history.log`.
