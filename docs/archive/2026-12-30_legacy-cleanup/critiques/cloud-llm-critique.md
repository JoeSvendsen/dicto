# Отчет безжалостной архитектурной ревизии (Adversarial Critique Report)
**Этап:** Такт 3B (Безжалостная критика / Ruthless Adversarial Review)  
**Объект ревизии:** `docs/plans/cloud-llm-and-model-switcher-plan.md` [Draft]  
**Стандарт:** Bo.o.mi Enterprise / Two-Stroke Pipeline Zero Quick-Patches Standard  
**Ревизор:** Ruthless Staff Reliability Engineer & Zero-Bias Adversarial Reviewer (Gemini 4 Argon)

---

## 1. Executive Verdict (Общий вердикт)

### **REJECTED / BLOCKED (ТРЕБУЕТСЯ ОБЯЗАТЕЛЬНОЕ УСИЛЕНИЕ)**

Черновик плана (`cloud-llm-and-model-switcher-plan.md`) содержит ряд удачных базовых решений (отказ от тяжелых SDK в пользу стандартной `urllib.request`, сохранение детерминированного пайплайна очистки), однако в текущем виде план **категорически непригоден к промышленной реализации**. В нем содержатся 7 критических системных уязвимостей, способных вызвать:
1. Зависание (deadlock/freeze) графического интерфейса Windows-трея на 4.5 секунды при клике;
2. Фатальный крах приложения (`SIGSEGV` / `Access Violation` в C-рантайме `llama.cpp` либо `RuntimeError: Calling Tcl from different apartment` в Tkinter);
3. Деструктивную потерю работоспособности при сбое переключения (выгрузка локальной модели до проверки облачного бэкенда);
4. Нарушение REST-контрактов Anthropic и Gemini из-за склейки системного промпта;
5. Неустранимую деградацию UX (задержка в 4.5 секунды на каждое высказывание при обрыве сети из-за отсутствия Circuit Breaker).

Реализация блокируется до устранения дельт **D-01 – D-07** сабагентом `hardening-architect`.

---

## 2. Adversarial Findings (Детальный разбор дефектов D-01..D-07)

### **D-01: Гонка инференса и зависание Win32-трея при `reconfigure()`**
- **Координаты:** `docs/plans/cloud-llm-and-model-switcher-plan.md` (Раздел 3.4), `post_processor.py`.
- **Суть дефекта:**
  В плане предлагается наивная синхронизация через `with self._lock:` внутри `reconfigure()`.
  Возникает неустранимая дилемма блокировок:
  - *Сценарий А:* Если метод `generate()` удерживает `self._lock` на все время сетевого запроса к облаку (до 4.5 секунд), то клик пользователя в трее вызывает `reconfigure()`, который блокируется на `self._lock.acquire()`. Так как обработчик меню выполняется в Win32 message loop Pystray, **системный трей Windows намертво зависает на 4.5 секунды**.
  - *Сценарий Б:* Если `generate()` НЕ держит `self._lock` на время инференса, то вызов `reconfigure()` параллельно выполняет `prev_backend.unload()`, уничтожая инстанс `llama_cpp.Llama`, в то время как рабочий C++ поток читает веса модели. Результат — мгновенный **`Access Violation / SIGSEGV`**.
- **Требование к устранению:**
  Внедрить паттерн **Drain & Atomic Swap**:
  1. Вызов `reconfigure()` должен переключаться в фоновом воркере (`threading.Thread(target=..., daemon=True)`).
  2. Ввести атомарный счетчик активных запросов (`_active_requests = threading.Semaphore` или счетчик под замком).
  3. Горячая замена бэкенда (`self.backend = new_backend`) производится атомарно одной ссылочной операцией.
  4. Старый бэкенд отправляется на выгрузку (`unload()`) только после завершения всех активных запросов `generate()`.

---

### **D-02: Деструктивный откат (Destructive Rollback Pattern) при ошибке инициализации**
- **Координаты:** `docs/plans/cloud-llm-and-model-switcher-plan.md` (Раздел 3.4).
- **Суть дефекта:**
  Предыдущий рабочий бэкенд уничтожается ДО того, как новый бэкенд проверен и загружен. При сетевой ошибке или опечатке в ключе приложение остается без работающей модели.
- **Требование к устранению:**
  Архитектура **Two-Phase Commit / Prepare-then-Commit**:
  1. Создать и валидировать `new_backend` в изолированном состоянии.
  2. Только при успехе переключить `self.backend = new_backend`.
  3. И только после успешного переключения вызывать деструктор и `unload()` у `prev_backend`.
  4. При ошибке `prev_backend` остается нетронутым.

---

### **D-03: Архитектурное нарушение контракта ролей (Role Separation Breach) в Cloud LLM**
- **Координаты:** `post_processor.py`, `cloud-llm-and-model-switcher-plan.md` (Раздел 3.2).
- **Суть дефекта:**
  В Anthropic Messages API системная инструкция передается строго в корневом поле `"system": str`. Попытка положить системный промпт внутрь массива `messages` с ролью `system` приводит к **HTTP 400 Bad Request**. В Google Gemini API требуется `"systemInstruction": {"parts": [{"text": ...}]}`.
- **Требование к устранению:**
  Расширить контракт `BaseLLMBackend`:
  `def generate(self, prompt: str, system_prompt: Optional[str] = None) -> str:`
  В `cloud_backends.py` каждый адаптер формирует родную структуру.

---

### **D-04: Межпоточный крах Tkinter (Tcl/Tk Apartment Crash) из обработчика Pystray**
- **Координаты:** `whisper-dictate.py`, `cloud-llm-and-model-switcher-plan.md` (Раздел 3.6).
- **Суть дефекта:**
  Вызов `ApiKeysDialog(tk.Toplevel)` напрямую из потока Pystray приводит к `RuntimeError: Calling Tcl from different apartment`.
- **Требование к устранению:**
  Вся коммуникация из Pystray в GUI Tkinter строго через `root.after(0, ...)`.

---

### **D-05: Отсутствие Circuit Breaker и 4.5-секундный лаг при сбое сети**
- **Координаты:** `cloud-llm-and-model-switcher-plan.md` (Раздел 4.1).
- **Суть дефекта:**
  При пропаже интернета или 429 ошибке каждая фраза диктовки зависает на 4.5 секунды в ожидании таймаута сокета.
- **Требование к устранению:**
  Внедрить **Circuit Breaker** (`CLOSED` / `OPEN` / `HALF_OPEN`) в `BaseCloudBackend`. При 2 ошибках подряд предохранитель размыкается на 60 сек, и fallback отдается мгновенно (0 мс).

---

### **D-06: Утечка C-указателей и неполная выгрузка VRAM в `LlamaCppBackend`**
- **Координаты:** `cloud-llm-and-model-switcher-plan.md` (Раздел 3.4).
- **Суть дефекта:**
  В `llama-cpp-python` `torch.cuda.empty_cache()` не очищает память cuBLAS, пока инстанс `self._llm` держит C-указатели.
- **Требование к устранению:**
  В методе `LlamaCppBackend.unload()` вызывать явный `close()`, `del self._llm`, `gc.collect()`, затем `torch.cuda.empty_cache()`.

---

### **D-07: Уязвимость хранения открытых API-ключей и риск коммита в Git**
- **Координаты:** `cloud-llm-and-model-switcher-plan.md` (Раздел 3.5).
- **Суть дефекта:**
  Сохранение открытых ключей в `whisper-config.json` грозит утечкой в Git, если файл не в `.gitignore`.
- **Требование к устранению:**
  Проверить `.gitignore`, создать `whisper-config.example.json`, в GUI маскировать символы `show="*"`.

---

## 3. Mandatory Hardening Directives (Директивы усиления для Такта 4B)
1. **Директива HD-01:** Асинхронный Drain & Atomic Swap и Two-Phase Commit.
2. **Директива HD-02:** Контракт структурированных ролей (`prompt`, `system_prompt`).
3. **Директива HD-03:** Предохранитель Circuit Breaker (мгновенный откат 0 мс при сбое).
4. **Директива HD-04:** Диспетчеризация Tkinter GUI строго через `root.after(0, ...)`.
5. **Директива HD-05:** Глубокая очистка C-памяти в `LlamaCppBackend.unload()`.
6. **Директива HD-06:** Защита `.gitignore` и `whisper-config.example.json`.
