# Отчет по Такту 3B: Безжалостная архитектурная критика черновика плана (Zero-Bias Adversarial Review)

**Целевой документ:** [docs/critiques/voice-edit-critique.md](file:///c:/Projects/whisper-type/docs/critiques/voice-edit-critique.md)  
**Ревизуемый план:** [docs/plans/voice-edit-plan.md](file:///c:/Projects/whisper-type/docs/plans/voice-edit-plan.md)  
**Аудитор:** Lead Staff Reliability Engineer & Zero-Bias Adversarial Reviewer (Gemini 4 Argon / Pro)  
**Статус проверки:** `REJECTED / BLOCKED` (Требуется обязательное устранение критических дельт D-01..D-06 в Такте 4B перед допуском к кодированию).

---

## 1. Executive Verdict (Общий вердикт)

### **СТАТУС: REJECTED / BLOCKED (ТРЕБУЕТСЯ АРХИТЕКТУРНОЕ УСИЛЕНИЕ)**

Черновик плана [docs/plans/voice-edit-plan.md](file:///c:/Projects/whisper-type/docs/plans/voice-edit-plan.md) предлагает верную концептуальную модель (перехват выделения через `Ctrl+C`, фиолетовый оверлей `#8b5cf6`, отдельный системный промпт для SLM, звуковая сигнализация пустого выделения). 

Однако детальный судебно-технический анализ выявил **6 критических уязвимостей системного уровня**, делающих предложенную реализацию непригодной для промышленной эксплуатации:
1. **Focus Hijacking & Blind Paste:** При потере или смене фокуса окна во время записи голосовой инструкции код слепо вставляет результат через `Ctrl+V` в произвольное активное окно (браузер, мессенджер, системную консоль).
2. **Clipboard Data Destruction & Race Conditions:** Жестко зашитая задержка 60 мс (`time.sleep(0.06)`) перед восстановлением пользовательского буфера гарантированно приведет к гонкам в тяжелых приложениях (VS Code, Word). Кроме того, полностью уничтожаются нетекстовые данные (изображения, файлы) из буфера обмена.
3. **Context Overflow & VRAM Thrashing:** Заявленный лимит `max_selected_chars = 8000` при контексте Qwen `n_ctx = 2048` приведет к вылету SLM или срезу промпта, а формула `calculate_transform_max_tokens` берет `min(self.max_tokens, ...)`, где `self.max_tokens` (256 токенов от диктовки) срежет отредактированный код на середине.
4. **Win32 Low-Level Hook Freezing:** Выполнение синхронного цикла polling буфера (120 мс) внутри обработчика `keyboard` заблокирует очередь Windows Low-Level Keyboard Hook (`WH_KEYBOARD_LL`), провоцируя сброс хука операционной системой по `LowLevelHooksTimeout`.
5. **Markdown Fences Code Corruption:** Ненадежная санитизация вывода SLM приведет к инъекции парных тройных кавычек ````python ... ```` прямо в исходный код редактора при точечном редактировании.
6. **Нарушение стандарта Anti-Patch:** В коде плана присутствуют магические паузы (`0.01s`, `0.02s`, `0.06s`) и подавление исключений (`except: pass`), при декларации в таблице 5/5 PASS.

---

## 2. Adversarial Findings (Детальный разбор дельт D-01 .. D-06)

### `D-01`: Небезопасный возврат фокуса окна и слепая вставка (Arbitrary Window Injection)
- **Физические координаты:** [docs/plans/voice-edit-plan.md:251-265](file:///c:/Projects/whisper-type/docs/plans/voice-edit-plan.md#L251-L265)
- **Суть дефекта:**
  В функции `paste_transformed_text` реализован следующий блок:
  ```python
  if context.target_hwnd and win32gui.IsWindow(context.target_hwnd):
      try:
          win32gui.SetForegroundWindow(context.target_hwnd)
          time.sleep(0.02)
      except Exception:
          pass
  pyperclip.copy(transformed_text)
  time.sleep(0.01)
  keyboard.send("ctrl+v")
  ```
  В Windows API функция `SetForegroundWindow` строго ограничена: фоновый поток (рабочий воркер) не имеет безусловного права переключать активное окно, если его поток не присоединен через `AttachThreadInput` к текущему потоку переднего плана.
  Если пользователь во время записи длинной команды (3–7 секунд) кликнул по другому окну (например, перешел в Telegram или окно терминала), `win32gui.SetForegroundWindow` выбросит исключение или вернет `False`, что будет заглушено блоком `except: pass`. 
  После этого код **слепо отправляет `Ctrl+V` в чужое окно**! Если же исходное окно было закрыто пользователем во время записи (`IsWindow == False`), условие `if` просто пропускается, и `Ctrl+V` опять же посылается в текущее случайное окно.
- **Обязательное предписание (Hardening Directive):**
  1. Перед эмуляцией вставки проверять `current_hwnd = win32gui.GetForegroundWindow()`.
  2. Если `current_hwnd != context.target_hwnd`, выполнять попытку безопасного захвата через `AttachThreadInput` + `SetForegroundWindow` с валидацией результата.
  3. Если восстановить фокус на `target_hwnd` невозможно (окно закрыто, зависло или минимизировано): **КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО эмулировать нажатие клавиш `Ctrl+V`**. Трансформированный текст должен быть помещен в буфер обмена, сессия прервана с предупреждающим звуковым сигналом `winsound.Beep(250, 300)` и записью в лог.

---

### `D-02`: Гонка очистки буфера и затирание нетекстовых данных (Clipboard Race & Data Loss)
- **Физические координаты:** [docs/plans/voice-edit-plan.md:185-196, 260-272](file:///c:/Projects/whisper-type/docs/plans/voice-edit-plan.md#L185-L196), [whisper-dictate.py:1292-1300](file:///c:/Projects/whisper-type/whisper-dictate.py#L1292-L1300)
- **Суть дефекта:**
  1. **Race Condition при вставке:** В плане заложена пауза `time.sleep(0.06)` между `keyboard.send("ctrl+v")` и `pyperclip.copy(context.original_clipboard)`. В тяжелых IDE (VS Code с плагинами, IntelliJ, Word) диспетчеризация сообщения `WM_PASTE` и считывание буфера занимает от 80 до 200 мс. Восстановление исходного буфера через 60 мс приводит к тому, что целевое приложение считывает уже *восстановленный* старый буфер пользователя вместо результата SLM!
  2. **Уничтожение нетекстовых данных:** Исходный буфер сохраняется через `pyperclip.paste()`, который читает только `CF_UNICODETEXT`. Если в буфере пользователя находилось скопированное изображение (скриншот), файл из Проводника или RTF-разметка, вызов `pyperclip.copy("")` уничтожает эти данные, а блок `finally` восстанавливает пустую строку или старый текстовый мусор.
  3. **Отсутствие Retry-механизма:** Ошибки захвата буфера сторонними утилитами (Ditto, Windows History `Win+V`) вызывают `pyperclip.PyperclipWindowsException: OpenClipboard Failed`. В коде плана retry-обертка отсутствует.
- **Обязательное предписание (Hardening Directive):**
  1. Реализовать функции `safe_clipboard_copy(text, retries=5, delay=0.02)` и `safe_clipboard_paste(...)` с экспоненциальным backoff.
  2. Проверять тип данных в буфере перед захватом: если `win32clipboard.IsClipboardFormatAvailable(win32clipboard.CF_UNICODETEXT) == False`, устанавливать флаг `is_non_text_clipboard = True` и НЕ пытаться восстанавливать текст в `finally`, чтобы не затирать системные форматы, либо явно уведомлять пользователя.
  3. Заменить жесткую задержку `0.06s` на конфигурируемый параметр `clipboard_restore_delay_ms` (рекомендуемый дефолт: 180–200 мс).

---

### `D-03`: Переполнение контекста Qwen (n_ctx OOM) и обрезание ответа SLM
- **Физические координаты:** [docs/plans/voice-edit-plan.md:153-159, 301, 314](file:///c:/Projects/whisper-type/docs/plans/voice-edit-plan.md#L153-L159), [post_processor.py:602-604](file:///c:/Projects/whisper-type/post_processor.py#L602-L604)
- **Суть дефекта:**
  1. Лимит `max_selected_chars = 8000` соответствует ~2200–3000 BPE-токенам для русскоязычного текста и форматированного кода. Базовый контекст легковесных моделей на RTX 3050 Ti (4 ГБ) составляет `n_ctx = 2048` токенов. Передача 8000 символов плюс системный промпт (250 токенов) плюс инструкция гарантированно вызовет аварийный выброс исключения `llama_context_overflow` или молчаливое обрезание системного промпта.
  2. В методе расчета токенов плана:
     ```python
     return min(self.max_tokens, max(128, estimated_tokens))
     ```
     Значение `self.max_tokens` инициализируется из конфигурации диктовки (где по умолчанию стоит 256–512 токенов). Если пользователь выделил функцию на 150 строк (~600 токенов) и попросил «добавь логирование», `min(self.max_tokens, ...)` вернет 256! Модель остановит генерацию на середине функции с `finish_reason == 'length'`.
- **Обязательное предписание (Hardening Directive):**
  1. Установить безопасный порог `max_selected_chars = 3500` (что гарантированно укладывается в 1200 токенов, оставляя запас в 800 токенов под генерацию и промпт при `n_ctx = 2048`).
  2. Ввести в `whisper-config.json` отдельный параметр `voice_edit.max_tokens = 1200` (независимый от диктовки).
  3. Формула `calculate_transform_max_tokens` должна использовать `self.voice_edit_max_tokens` и рассчитывать выходной лимит как `min(self.voice_edit_max_tokens, max(128, int(sel_words * 1.5) + int(inst_words * 2.0) + 128))`.

---

### `D-04`: Зависание Win32 Keyboard Hook при синхронном Polling буфера
- **Физические координаты:** [docs/plans/voice-edit-plan.md:201-213, 401-415](file:///c:/Projects/whisper-type/docs/plans/voice-edit-plan.md#L201-L213), [whisper-dictate.py:1314-1329](file:///c:/Projects/whisper-type/whisper-dictate.py#L1314-L1329)
- **Суть дефекта:**
  При переводе обработки хоткеев на `keyboard.add_hotkey("ctrl+alt+f", on_voice_edit)` функция обратного вызова исполняется в потоке хука Windows (`WH_KEYBOARD_LL`).
  Внутри `capture_selected_text()` выполняется цикл:
  ```python
  while (time.time() - start_time) < 0.120:
      time.sleep(0.015)
  ```
  Удержание потока хука клавиатуры на 120 мс приводит к превышению тайм-аута `LowLevelHooksTimeout` в Windows (по умолчанию 200–300 мс, но при нагрузке на CPU задержка суммируется). ОС принудительно удаляет приложение из цепочки хуков клавиатуры, после чего горячие клавиши перестают работать вообще до перезапуска приложения.
- **Обязательное предписание (Hardening Directive):**
  Обработчики горячих клавиш `Ctrl+Alt+D` и `Ctrl+Alt+F` обязаны быть строго неблокирующими:
  1. Коллбэк хоткея должен лишь передавать сигнал в рабочий поток (через `queue.Queue` или мгновенный запуск `threading.Thread(target=..., daemon=True).start()`).
  2. Никаких `time.sleep()`, эмуляций `Ctrl+C` и сетевых/дисковых операций внутри контекста низкоуровневого хука.

---

### `D-05`: Разрушение синтаксиса кода парными Markdown Fences и концевыми переносами
- **Физические координаты:** [docs/plans/voice-edit-plan.md:161-164](file:///c:/Projects/whisper-type/docs/plans/voice-edit-plan.md#L161-L164), [post_processor.py](file:///c:/Projects/whisper-type/post_processor.py)
- **Суть дефекта:**
  1. Инструктивные модели Qwen практически всегда обрамляют сгенерированный код в парные Markdown-блоки:
     ````markdown
     ```python
     def updated_function():
         ...
     ```
     ````
     План утверждает: *"удаляет непарные внешние Markdown-блоки ```"*. Однако парные блоки останутся нетронутыми! В результате при замене фрагмента кода в редакторе в код будут вставлены символы ```python и ```, что сломает синтаксис файла.
  2. **Whitespace Mismatch:** При замене инлайн-фрагментов (например, имени переменной `camel_case` $\rightarrow$ `camelCase`) модели часто добавляют завершающий символ переноса строки `\n`. Вставка перевода строки в середину выражения разорвет код.
- **Обязательное предписание (Hardening Directive):**
  1. Реализовать строгую двухфазную зачистку Markdown в `sanitize_transformation_response`:
     Если исходный текст `original_text` не начинался с ```` ``` ````, а сгенерированный ответ обрамлен тройными обратными кавычками, срезать открывающий блок с языковым тегом `^```[a-zA-Z0-9_-]*\s*\n` и закрывающий `\n```\s*$`.
  2. Реализовать сохранение концевых пробелов: если `selected_text` не имел в конце `\n`, то к результату применяется `.rstrip('\r\n')`. Если же оригинал завершался переносом строки, гарантировать сохранение ровно одного завершающего `\n`.

---

### `D-06`: Нарушение стандарта Anti-Patch: Магические паузы и подавление исключений
- **Физические координаты:** [docs/plans/voice-edit-plan.md:251-272, 324-333](file:///c:/Projects/whisper-type/docs/plans/voice-edit-plan.md#L251-L272)
- **Суть дефекта:**
  В разделе 5 плана заявлено соответствие `5/5 PASS`, однако непосредственно в кодовой спецификации раздела 3.2 обнаружены грубейшие нарушения:
  - **Магические числа и Race Hacks:** `time.sleep(0.02)` (строка 256), `time.sleep(0.01)` (строка 262), `time.sleep(0.06)` (строка 264) жестко зашиты в код без выноса в константы.
  - **Symptom Muffling:** Строки 195–196, 224–225, 257–258 содержат голые `except Exception: pass`, подавляющие системные ошибки ОС.
- **Обязательное предписание (Hardening Directive):**
  1. Все тайминги задержек должны быть вынесены в секцию `voice_edit` файла `whisper-config.json` и сопоставлены с именованными константами.
  2. Никаких `pass` в обработчиках ошибок буфера и фокуса: каждая ошибка обязана фиксироваться через `logger.warning` / `logger.error` с сохранением диагностического следа.

---

## 3. Anti-Patch Verification Table (Strict Audit)

| Критерий стандарта Anti-Patch | Статус в плане | Вердикт Ревизора | Доказательство и физические координаты |
| :--- | :---: | :---: | :--- |
| **1. No Magic Numbers** | PASS *(заявлен)* | ❌ **VIOLATION** | Строки [256, 262, 264](file:///c:/Projects/whisper-type/docs/plans/voice-edit-plan.md#L256-L264): жестко зашитые `time.sleep(0.02)`, `time.sleep(0.01)`, `time.sleep(0.06)`. |
| **2. No Race Hacks** | PASS *(заявлен)* | ❌ **VIOLATION** | Строка [264](file:///c:/Projects/whisper-type/docs/plans/voice-edit-plan.md#L264): слепая задержка 60 мс для ожидания завершения системного события вставки. |
| **3. No Symptom Muffling** | PASS *(заявлен)* | ❌ **VIOLATION** | Строки [224, 257](file:///c:/Projects/whisper-type/docs/plans/voice-edit-plan.md#L224-L257): слепое подавление `except Exception: pass` при сбое фокуса окна и буфера. |
| **4. No Separation Breach** | PASS *(заявлен)* | ⚠️ **PARTIAL** | В `VoiceEditContext` режим передан сырой строкой `"voice_edit"` вместо единого типизированного Enum `DictationMode`. |
| **5. No Partial Fixes** | PASS *(заявлен)* | ❌ **VIOLATION** | Не обработан сценарий закрытия окна во время записи (`IsWindow == False`), приводящий к инъекции текста в случайное активное приложение. |

**Итог ревизии Anti-Patch:** **1/5 PASS, 4 VIOLATIONS**. Черновик плана не соответствует стандарту качества Bo.o.mi Enterprise.

---

## 4. Mandatory Hardening Directives для Такта 4B (`hardening-architect`)

Для перевода плана в статус `[Hardened / Усилен после критики]` сабагент Такта 4B обязан внести следующие исправления в [docs/plans/voice-edit-plan.md](file:///c:/Projects/whisper-type/docs/plans/voice-edit-plan.md):

1. **По дельте D-01 (Защита от Focus Hijacking):**
   - Добавить в спецификацию `paste_transformed_text` строгую валидацию: если `win32gui.GetForegroundWindow() != context.target_hwnd` и безопасный перехват фокуса не удался, операцию `Ctrl+V` отменять, результат помещать в буфер, выдавать предупреждающий `Beep(250, 300)`.
2. **По дельте D-02 (Надежность буфера и предотвращение гонок):**
   - Добавить спецификацию хелперов `safe_clipboard_copy` и `safe_clipboard_paste` с экспоненциальными повторами (до 5 попыток).
   - Заменить задержку `0.06s` на параметр конфигурации `clipboard_restore_delay_ms = 180`.
   - Ввести проверку текстового формата перед затиранием буфера.
3. **По дельте D-03 (Защита VRAM 4 ГБ и расчет токенов):**
   - Снизить `max_selected_chars` с 8000 до 3500 символов.
   - Добавить в `whisper-config.json` параметр `voice_edit.max_tokens = 1200` и переписать метод `calculate_transform_max_tokens` на использование этого лимита вместо `self.max_tokens` диктовки.
4. **По дельте D-04 (Изоляция потока Keyboard Hook):**
   - Архитектурно зафиксировать запуск логики захвата выделения `capture_selected_text()` в отдельном `worker thread`, полностью разгрузив поток хука клавиатуры.
5. **По дельте D-05 (Санитизация вывода и сохранение форматирования):**
   - Сформулировать алгоритм удаления парных Markdown-блоков ```` ```lang ... ``` ```` и синхронизации концевых переносов строк (`\n`) и пробелов.
6. **По дельте D-06 (Устранение Anti-Patch нарушений):**
   - Вынести все тайминги в конфигурационный файл и заменить `except: pass` на структурированное логирование.
   - Обновить статус в таблице Anti-Patch на честный и обоснованный 5/5 PASS после устранения замечаний.

---

*Отчет сформирован автономным агентом-ревизором в рамках протокола Bounded CoT Two-Stroke Pipeline.*
