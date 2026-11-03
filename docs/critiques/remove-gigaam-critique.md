# Отчет Такта 3B: Безжалостная архитектурная критика черновика плана декоммиссии GigaAM

## 1. Executive Verdict (Общий вердикт)
**СТАТУС: APPROVED WITH DELTAS (Утверждено с обязательными инженерными доработками)**

Черновик плана [`docs/plans/remove-gigaam-plan.md`](file:///c:/Projects/whisper-type/docs/plans/remove-gigaam-plan.md) устраняет физическую первопричину деградации системы (VRAM Wall на 4096 МБ GPU, лексический барьер CTC и конфликт потоков переключения движков). Архитектурный выбор радикального демонтажа GigaAM без временных заплат полностью соответствует стандарту Zero Quick-Patches.

Тем не менее, в ходе бескомпромиссной ревизии выявлены **7 критических инженерных дельт (D-01 — D-07)**: контрактные расхождения с `file_transcriber.py`, риск фатального `AttributeError` при `context=None`, упущение метода `save_config()` (грозящее реинъекцией удаленного ключа или падением трея), отсутствие аппаратного CUDA-to-CPU fallback в `load()` и пробелы в тестовом каркасе TDD.

---

## 2. Adversarial Findings (Дискретные замечания D-01 — D-07)

### D-01: Рассинхронизация контракта импортов и интерфейса с `file_transcriber.py` и `ipc_server.py`
- **Координаты:** `docs/plans/remove-gigaam-plan.md#L112`, `asr_engines.py#L225-L313`, `file_transcriber.py`
- **Уязвимость / Риск:** План предусматривает полное удаление `EngineManager` и `BaseEngine` из `asr_engines.py`. Однако внешние потребители (фоновый транскрибатор файлов из контекстного меню Проводника `file_transcriber.py` и `ipc_server.py`) могут напрямую импортировать `engine_mgr` либо вызывать методы управления движком (`get_engine()`, `active_engine_name`). В плане отсутствует предварительный аудит импортов этих модулей. При удалении `EngineManager` транскрибация длинных файлов из Проводника упадет с `ImportError` или `AttributeError`.
- **Архитектурное предписание:** В Фазу 1 плана добавить явную задачу по аудиту всех импортов из `asr_engines` во всей кодовой базе (`grep_search`). В `asr_engines.py` предоставить стандартный синглтон-экземпляр `engine = WhisperEngine()` или фабричную функцию, а вызовы в `file_transcriber.py` и `ipc_server.py` перевести на прямой вызов `WhisperEngine`.

### D-02: Отсутствие аппаратного CUDA-to-CPU Fallback в `WhisperEngine.load()` при наличии обещания в плане
- **Координаты:** `docs/plans/remove-gigaam-plan.md#L91`, `asr_engines.py#L51-L64`
- **Уязвимость / Риск:** В плане docstring метода декларирует: *"Инициализация модели WhisperModel с проверкой CUDA fallback на CPU"*. Однако в коде `WhisperEngine.load()` инстанцирование `WhisperModel(..., device=self.device)` происходит без блока `try...except`. На целевой мобильной видеокарте RTX 3050 Ti при выходе ноутбука из сна, временной блокировке CUDA-контекста или нехватке VRAM произойдет необработанное исключение CTranslate2/CUDA, и процесс упадет без попытки запуститься на CPU.
- **Архитектурное предписание:** В Задачу 1.2 включить реализацию дефенсивного механизма инициализации:
  ```python
  try:
      self.model = WhisperModel(self.model_size, device=self.device, compute_type=self.compute_type)
  except Exception as e:
      if self.device == "cuda":
          logger.warning(f"Сбой загрузки CUDA ({e}). Аварийный fallback на CPU...")
          self.device = "cpu"
          self.compute_type = "int8"
          self.model = WhisperModel(self.model_size, device="cpu", compute_type="int8")
      else:
          raise
  ```

### D-03: Утечка зомби-кода `switch_engine` и висячих ссылок `current_engine` в `whisper-dictate.py`
- **Координаты:** `docs/plans/remove-gigaam-plan.md#L180-L189`, `whisper-dictate.py#L1373-L1385`
- **Уязвимость / Риск:** В Задаче 2.1 запланировано удаление потока `engine_switch_hotkey_loop`, а в Задаче 2.3 — удаление пунктов контекстного меню трея. Однако функция `switch_engine(new_eng)` и глобальная переменная `current_engine` не указаны к удалению. Если подсказка трея (tooltip), логирование или звуковые уведомления обращаются к `current_engine`, удаление переменной без очистки этих мест приведет к `NameError`, а оставление функции `switch_engine` оставит мертвый нетестируемый код.
- **Архитектурное предписание:** В Задачу 2.1 и 2.3 явно добавить удаление функции `switch_engine()`, удаление глобальной переменной `current_engine`, а также очистку всплывающей подсказки трея (установить статический заголовок `Whisper-Type: Ready`).

### D-04: Фатальный `AttributeError` при вызове `WhisperEngine.transcribe()` с `context=None`
- **Координаты:** `docs/plans/remove-gigaam-plan.md#L98-L106`, `asr_engines.py#L80-L86`
- **Уязвимость / Риск:** В плане сигнатура метода указана как `transcribe(self, audio_data, duration, context: Optional[dict] = None)`. Но в текущем коде `asr_engines.py#L84` первой строкой идет:
  `initial_prompt = context.get("initial_prompt", "")`.
  Если внешний сервис (`file_transcriber.py`, интеграционный тест или CLI-скрипт) вызывает `transcribe(audio, dur)` без `context` или передает `context=None`, выполнение немедленно аварийно завершится: `AttributeError: 'NoneType' object has no attribute 'get'`.
- **Архитектурное предписание:** В Задачу 1.2 добавить строгое дефенсивное приведение контекста:
  `context = context or {}` до первого обращения к ключам словаря.

### D-05: Регрессия сохранения конфигурации в `save_config()` (`whisper-dictate.py`)
- **Координаты:** `docs/plans/remove-gigaam-plan.md#L190-L198`, `whisper-config.json`
- **Уязвимость / Риск:** В плане предусмотрена дефенсивная загрузка (`load_config`) и удаление ключа `"engine": "whisper"` из JSON-файла. Однако функция `save_config()` в `whisper-dictate.py`, которая вызывается при переключении пользователем любых настроек в трее (например, `smart_post_processing` или `calm_mode`), не упоминается. Если `save_config()` содержит сохранение `"engine": current_engine`, то либо возникнет `NameError` при удалении `current_engine`, либо при первом же клике в меню ключ `"engine": "whisper"` будет автоматически перезаписан обратно в файл конфигурации, нарушая декоммиссию.
- **Архитектурное предписание:** В Задачу 2.4 включить явный рефакторинг `save_config()`: удалить сериализацию поля `engine` и исключить любые зависимости от `current_engine`.

### D-06: Ложное срабатывание и тяжеловесность тестового каркаса TDD (`verify_whisper_engine.py`)
- **Координаты:** `docs/plans/remove-gigaam-plan.md#L156-L164`
- **Уязвимость / Риск:** Задача 0.1 предписывает подать 2-секундный синусоидальный буфер в `WhisperModel` с `vad_filter=True`. Встроенный в `faster-whisper` фильтр Silero VAD детектирует чистую синусоиду как шум/тишину и вернет пустой список сегментов (`segments = []`), что даст `text = ""`. Если тестовый ассерт проверяет непустую строку, тест ложно упадет. Если проверяет только тип, не тестируется декодер. Кроме того, безусловная загрузка `large-v3-turbo` (1.5 ГБ VRAM) при каждом запуске теста замедляет прогон до 10-15 секунд и может вызвать OOM, если запущен основной демон.
- **Архитектурное предписание:** 
  1. В `verify_whisper_engine.py` четко зафиксировать критерий валидации для тишины/синусоиды: `assert isinstance(text, str)` (пустая строка допустима, исключений нет).
  2. Добавить синтетический тест с реальным фрагментом речи (или поддержку флага `--model tiny --device cpu` для легковесной юнит-проверки без аллокации 1.5 ГБ GPU VRAM).
  3. Обязательно протестировать вызовы с `context=None` и с валидным словарем `context`.

### D-07: Отсутствие синхронизации пользовательской документации (`README.md`)
- **Координаты:** `docs/plans/remove-gigaam-plan.md#L195-L217`
- **Уязвимость / Риск:** Из системы полностью удаляется хоткей `ctrl+alt+e`, движок GigaAM и чекпоинт `silero_punc.pt`. Если в `README.md` остаются инструкции по переключению движков или требования к весам GigaAM, пользователь получит неработающие сценарии. План не содержит задачи по обновлению документации.
- **Архитектурное предписание:** Включить в Фазу 3 задачу 3.3: аудит и актуализация `README.md` (удаление упоминаний GigaAM, хоткея `ctrl+alt+e` и обновление перечня горячих клавиш).

---

## 3. Anti-Patch Verification Table (Оценка по стандарту Zero Quick-Patches)

| № | Критерий стандарта Anti-Patch | Статус | Аналитическое обоснование и физические доказательства |
| :-: | :--- | :---: | :--- |
| **1** | **No Magic Numbers** | **PASS** | Ликвидация фиксированных 22-секундных чанков CTC (`max_chunk_samples = 22 * 16000`). Использование нативного 30-секундного окна CTranslate2. |
| **2** | **No Race Hacks** | **PASS WITH DELTA** | Физическое удаление потока `engine_switch_hotkey_loop` ликвидирует главную гонку с `hotkey_loop`. Требуется доработка D-03 по удалению функции `switch_engine`. |
| **3** | **No Symptom Muffling** | **PASS WITH DELTA** | Ликвидирован антипаттерн скрытия сбоев `try...except fallback to whisper`. Требуется детерминированный fallback CUDA->CPU в методе `load()` (D-02). |
| **4** | **No Separation Breach** | **PASS WITH DELTA** | Меню трея очищается от логики выбора бэкенда. Требуется исправление `save_config()` для предотвращения повторной записи устаревшего ключа (D-05). |
| **5** | **No Partial Fixes** | **VIOLATION (Fix via Deltas)** | В черновике упущены: метод `save_config()`, обработка `context=None`, аудит импортов `file_transcriber.py` и документация `README.md`. Закрывается применением D-01 — D-07. |

---

## 4. Mandatory Hardening Directives (Директивы для `hardening-architect`)

Сабагенту усиления плана (`hardening-architect`) в Такте 4B необходимо внести следующие правки непосредственно в файл [`docs/plans/remove-gigaam-plan.md`](file:///c:/Projects/whisper-type/docs/plans/remove-gigaam-plan.md):

1. **В раздел 3.2 и Задачу 1.2:**
   - В метод `WhisperEngine.transcribe` добавить гарантированную нормализацию: `context = context or {}` (D-04).
   - В метод `WhisperEngine.load` включить автоматический дефенсивный fallback с CUDA на CPU при сбоях драйвера/OOM (D-02).
2. **В Задачу 1.3:**
   - Специфицировать аудит импортов в `file_transcriber.py` и `ipc_server.py`, гарантировать экспорт синглтона `engine = WhisperEngine()` для предотвращения `ImportError` (D-01).
3. **В Задачи 2.1, 2.3 и 2.4:**
   - Явно включить удаление функции `switch_engine()` и переменной `current_engine` (D-03).
   - Зафиксировать очистку всплывающей подсказки трея (tooltip) (D-03).
   - Добавить модификацию функции `save_config()`, удалив сохранение ключа `engine` (D-05).
4. **В Фазу 0 (Задача 0.1):**
   - Уточнить условия прохождения теста `verify_whisper_engine.py`: обработка синусоиды через VAD возвращает пустой текст без исключений, добавить флаг легковесного CPU-запуска и тест вызова с `context=None` (D-06).
5. **В Фазу 3 (Задача 3.3):**
   - Добавить задачу актуализации `README.md` (D-07).
6. **Обновить статус плана:** перевести из `[Draft / Черновик]` в статус `[Hardened / Усилен после критики]`.
