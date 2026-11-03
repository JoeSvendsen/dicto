# Single Living Implementation Plan: Smart Post-Processing 2.0 (Qwen 1.5B & Two-Tier Question Detection)

**Статус:** `[Hardened / Усилен после критики]`  
**Дата:** 2026-11-03  
**Фаза / Slug:** `smart-post-processing-v2`  
**Целевой файл плана:** `docs/plans/smart-post-processing-v2-plan.md`  
**Базовый коммит:** `HEAD`  
**Целевая платформа:** Windows 11, NVIDIA GeForce RTX 3050 Ti Laptop GPU (4096 MB VRAM)

---

## 1. Metadata & Status Header

- **Компонент:** Семантический постобработчик диктовки `post_processor.py`, файл конфигурации `whisper-config.json`, набор автотестов `tests/test_smart_post_processor.py`.
- **Архитектурный стандарт:** Two-Stroke Pipeline (TSP), Single Living Plan, Ahead-of-Time TDD, Zero Quick-Patches.
- **Модель роутинга:** Qwen2.5-1.5B-Instruct-GGUF (Q4_K_M, n_ctx=2048) в качестве основной модели + Qwen2.5-0.5B-Instruct-GGUF (Q4_K_M, n_ctx=4096) в качестве резерва (Graceful Fallback).
- **Аппаратный профиль:** Двухуровневый VRAM Guard: Pre-flight барьер `MIN_VRAM_PREFLIGHT_MB = 1400.0` перед загрузкой 1.5B + рабочий порог `MIN_FREE_VRAM_MB = 350.0`. Пиковый бюджет VRAM <= 3500 МБ при параллельной работе Whisper Turbo (~1500 МБ) и Qwen 1.5B (~1200 МБ).

---

## 2. Журнал изменений по результатам безжалостной критики (Critique Remediation Log)

В ходе Такта 3B (Adversarial Review) черновик плана был отклонен со статусом `2/5 VIOLATIONS` из-за рисков False Positives в синтаксическом анализаторе, уязвимости ReDoS, разрыва изоляции уровней и опасности паники CUDA-аллокатора. В настоящей редакции устранены все 7 замечаний:

1. **D-01 (Устранение False Positives на вводных словах, изъяснительном «что» и восклицаниях):**
   - Внедрен экран вводных оборотов `FP_INTRO_SHIELD` для выражений: *«Как я уже...»*, *«Как вы знаете...»*, *«Как известно...»*, *«Как правило...»*, *«Как видите...»*, *«Как минимум...»*, *«Как всегда...»*;
   - Исключена ошибочная трактовка подчинительного союза `,\s+что\s+(?:я|мы|он|она|оно|они|это|все|всё)\b` как вопросительного местоимения в вежливых просьбах (*«Скажи ему, что я уехал»*);
   - Добавлен фильтр оценочных и восклицательных конструкций с частицей «же» (*«Как же здорово...»*) и риторических оборотов (*«Где мы только не искали...»*, *«Кто бы мог подумать...»*).
2. **D-02 (Ликвидация False Negatives на вежливых отрицаниях и поддержка эллипсиса):**
   - В синтаксические шаблоны вежливых просьб добавлен префикс опционального отрицания: `^(?:не\s+)?(?:подскажи(?:те)?|скажи(?:те)?|поясни(?:те)?|уточни(?:те)?|посмотри(?:те)?|проверь(?:те)?|знаешь|знаете)\b`;
   - Экран FP Shield расширен предикатами безличного или эллиптического отрицания с опущенным подлежащим: `^(?:не\s+(?:знаю|знаем|помню|помним|уверен|уверены|в\s+курсе|понимаю|понимаем)|понятия\s+не\s+имею|без\s+понятия|трудно\s+сказать|неизвестно|непонятно|не\s+имеет\s+значения)\b`.
3. **D-03 (Защита от ReDoS и изоляция терминальных клауз):**
   - Устранен квантификатор `.*?`. Все межинтервальные переходы ограничены клаузой фиксированного диапазона без знаков препинания: `[^,.!?;:\n]{1,80}`;
   - Добавлен фильтр независимых сочинительных императивов в хвосте предложения: конструкции вида `, и (?:иди|сделай|закрой|беги|ложись)\b` защищают финальную точку от замены на знак `?`.
4. **D-04 (Гарантия непрерывности Tier 2 / Устранение Safety Bypass):**
   - Специфицирован строгий инвариант: вызов `apply_question_guard` является обязательным терминальным шлюзом во ВСЕХ точках выхода из `SmartPostProcessor.process()`, включая возврат при раздувании текста, ловушке чат-бота (Overlap Failure) и перехвате `except Exception`.
5. **D-05 (Внедрение VRAM Pre-Flight Check):**
   - Внедрена программная проверка свободной VRAM (`get_free_vram_mb() >= 1400.0`) перед попыткой инициализации `llama_cpp.Llama` для модели 1.5B. При дефиците памяти выполняется превентивный fallback на 0.5B без вызова аллокатора CUDA;
   - Блок инициализации обернут в изолированный `try-except` с явной очисткой ссылок и сборкой мусора (`gc.collect()`).
6. **D-06 (Согласованность контекста `n_ctx` и нормализация путей):**
   - Зафиксирован контракт: эффективный `n_ctx` динамически выбирается из `MODEL_REGISTRY[active_model]["n_ctx"]` (2048 для 1.5B, 4096 при откате на 0.5B);
   - Все пути к файлам моделей приводятся к абсолютным относительно каталога расположения `post_processor.py` через `resolve_model_path()`.
7. **D-07 (Поддержка разделительных вопросов / Tag Questions):**
   - Добавлен паттерн `TAG_QUESTION_REGEX` для диалоговых хвостов подтверждения: `,\s*(?:верно|правильно|да|не\s+так\s+ли|ведь\s+так)\s*[.]?$`.

---

## 3. Technical Audit & Root Cause Analysis

### 3.1. Первопричина дефекта (Root Cause)
1. Акустическая модель Whisper при спокойной диктовке не улавливает вопросительный подъем тона (pitch rise) и систематически завершает распознанную строку точкой `.`.
2. SLM малого размера (0.5B при `temperature=0.1`) механически копирует терминальную точку из сырого текста Whisper, воспринимая побудительные обороты (*«подскажи, где...»*) как императив, а не как косвенный запрос информации.
3. Отсутствие синтаксического анализатора (Regex Guard) и неиспользование запаса VRAM (1.8 ГБ) для запуска 1.5B модели консервирует проблему потери знаков `?`.

---

## 4. Architecture Design & Proof of Non-Patching

### 4.1. Двухуровневая архитектура Smart Post-Processing 2.0 (Two-Tier Architecture)

```mermaid
flowchart TD
    RawAudio["Аудиопоток пользователя"] --> Whisper["Whisper large-v3-turbo (VRAM ~1.5 GB)"]
    Whisper --> RawText["Сырой текст Whisper (часто завершается '.')"]
    
    subgraph Tier1 ["Уровень 1: Семантическая коррекция SLM"]
        RawText --> VRAMCheck{"VRAM Pre-Flight Check\nFree VRAM >= 1400 MB?"}
        VRAMCheck -- Да --> Qwen15["Qwen2.5-1.5B (n_ctx=2048)"]
        VRAMCheck -- Нет --> Qwen05["Fallback: Qwen2.5-0.5B (n_ctx=4096)"]
        Qwen15 --> InferenceTry{"Успешный инференс и Overlap Guard?"}
        Qwen05 --> InferenceTry
        InferenceTry -- Успех --> CandidateText["Кандидат текста от SLM"]
        InferenceTry -- Сбой / OOM / OverlapFail --> FallbackText["Сырой текст (stutters + terms)"]
    end

    subgraph Tier2 ["Уровень 2: Детерминированный Question Regex Guard (Безусловный шлюз)"]
        CandidateText --> GuardGateway["apply_question_guard(text)"]
        FallbackText --> GuardGateway
        GuardGateway --> FastCheck{"Уже оканчивается на '?'\nили длина <= 1 слово?"}
        FastCheck -- Да --> FinalOutput["Итоговый текст"]
        FastCheck -- Нет --> FPShield{"Срабатывает FP Shield?\n- Вводные: 'Как известно...'\n- Союз: ', что я...'\n- Субъект: 'Я/мы знаю...'\n- Эллипсис: 'Не знаю...', 'Без понятия...'\n- Оценка: 'Как же здорово...', 'Кто бы мог подумать'\n- Терминальный императив: ', и иди спать'"}
        FPShield -- Да --> FinalOutput
        FPShield -- Нет --> PatternCheck{"Совпадение с вопросительными паттернами?\n- Вопросительные слова в начале\n- Модальные конструкции ('можно ли', 'стоит ли')\n- Вежливые запросы ('(не) подскажешь где/как')\n- Разделительные хвосты (', верно.', ', не так ли.')\n- Альтернативные хвосты ('или нет.')"}
        PatternCheck -- Да --> ReplacePunct["Замена терминальной '.' на '?'"]
        PatternCheck -- Нет --> FinalOutput
        ReplacePunct --> FinalOutput
    end

    FinalOutput --> WindowsTypewriter["Вставка текста в активное окно Windows"]
```

### 4.2. Спецификация компонентов

#### 1. Модельный реестр `MODEL_REGISTRY` и нормализация путей:
```python
MIN_VRAM_PREFLIGHT_MB: float = 1400.0

MODEL_REGISTRY: dict[str, dict[str, Any]] = {
    "qwen2.5-1.5b": {
        "repo_id": "Qwen/Qwen2.5-1.5B-Instruct-GGUF",
        "filename": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "n_ctx": 2048,
        "vram_mb": 1150.0,
    },
    "qwen2.5-0.5b": {
        "repo_id": "Qwen/Qwen2.5-0.5B-Instruct-GGUF",
        "filename": "qwen2.5-0.5b-instruct-q4_k_m.gguf",
        "n_ctx": 4096,
        "vram_mb": 400.0,
    },
}

def resolve_model_path(path: str) -> str:
    """Гарантирует абсолютный путь к модели независимо от CWD процесса."""
    if os.path.isabs(path):
        return path
    base_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.abspath(os.path.join(base_dir, path))
```

#### 2. Детерминированный модуль синтаксической защиты `apply_question_guard`:
```python
# Защитные экраны ложных срабатываний (False Positives Shield)
FP_SUBJECT_REGEX = re.compile(
    r"^(?:я|мы|он|она|они|команда)\s+(?:знаю|знаем|выяснил|выяснили|уверен|уверены|помню|понял|разобрались)\b",
    re.IGNORECASE,
)
FP_ELLIPTIC_REGEX = re.compile(
    r"^(?:не\s+(?:знаю|знаем|помню|помним|уверен|уверены|в\s+курсе|понимаю|понимаем)|понятия\s+не\s+имею|без\s+понятия|трудно\s+сказать|неизвестно|непонятно|не\s+имеет\s+значения)\b",
    re.IGNORECASE,
)
FP_INTRO_REGEX = re.compile(
    r"^(?:как\s+(?:я\s+уже|мы\s+уже|вы\s+знаете|известно|правило|видите|минимум|всегда)|как\s+только|что\s+касается|потому\s+что|из-за\s+того\s+что)\b",
    re.IGNORECASE,
)
FP_EXCLAMATION_REGEX = re.compile(
    r"^(?:как|какой)\s+(?:же|прекрасно|здорово|бы|хорошо|чудесно|красиво)\b|\b(?:только\s+не|бы\s+мог\s+подумать|бы\s+подумал)\b",
    re.IGNORECASE,
)
FP_TERMINAL_IMPERATIVE_REGEX = re.compile(
    r",\s+и\s+(?:иди|сделай|закрой|беги|ложись|отправь|передай|напиши)\b[^.!?]*[.]?$",
    re.IGNORECASE,
)
FP_SUBORDINATE_THAT_REGEX = re.compile(
    r",\s+что\s+(?:я|мы|он|она|оно|они|это|все|всё)\b",
    re.IGNORECASE,
)

# Вопросительные синтаксические конструкции
QUESTION_STARTS_REGEX = re.compile(
    r"^(?:как|зачем|почему|где|куда|откуда|когда|кто|что|сколько|чей|чья|чье|чьи|какой|какая|какое|какие|каков|какова|каково|каковы)\b",
    re.IGNORECASE,
)
MODAL_QUESTION_REGEX = re.compile(
    r"^(?:можно\s+ли|будет\s+ли|сможем\s+ли|стоит\s+ли|надо\s+ли|нужно\s+ли|есть\s+ли|было\s+ли|будут\s+ли|может\s+ли|могут\s+ли|удалось\s+ли)\b",
    re.IGNORECASE,
)
POLITE_REQUEST_REGEX = re.compile(
    r"^(?:не\s+)?(?:подскажи(?:те)?|скажи(?:те)?|поясни(?:те)?|уточни(?:те)?|посмотри(?:те)?|проверь(?:те)?|знаешь|знаете)\b[^,.!?;:\n]{1,80}\b(?:где|куда|как|когда|ли|сколько|почему|какой|какая|какое|какие)\b",
    re.IGNORECASE,
)
HYPOTHESIS_QUESTION_REGEX = re.compile(
    r"^(?:а\s+что\s+если|что\s+если|а\s+если)\b",
    re.IGNORECASE,
)
TAG_QUESTION_REGEX = re.compile(
    r",\s*(?:верно|правильно|да|не\s+так\s+ли|ведь\s+так)\s*[.]?$",
    re.IGNORECASE,
)
ALTERNATIVE_TAIL_REGEX = re.compile(
    r"\b(?:или\s+(?:нет|как|что)|или\s+ты|или\s+вы)\s*[.]?$",
    re.IGNORECASE,
)
```

#### 3. Алгоритм безопасной загрузки с VRAM Pre-Flight Check:
```python
def initialize(self) -> None:
    # 1. Разрешение целевой модели и путей
    target_model = self.config.get("model", "qwen2.5-1.5b")
    model_path = resolve_model_path(self.config.get("model_path", "models/qwen2.5-1.5b-instruct-q4_k_m.gguf"))
    fallback_path = resolve_model_path(self.config.get("fallback_model_path", "models/qwen2.5-0.5b-instruct-q4_k_m.gguf"))
    
    # 2. VRAM Pre-Flight Check
    free_vram = get_free_vram_mb()
    active_model = target_model
    active_path = model_path
    
    if target_model == "qwen2.5-1.5b":
        if free_vram < MIN_VRAM_PREFLIGHT_MB:
            logger.warning(
                "[VRAM-PREFLIGHT-FALLBACK] Свободно лишь %.1f МБ VRAM (< %.1f МБ). "
                "Превентивное переключение на qwen2.5-0.5b во избежание паники CUDA-аллокатора.",
                free_vram, MIN_VRAM_PREFLIGHT_MB
            )
            active_model = "qwen2.5-0.5b"
            active_path = fallback_path

    # 3. Проверка физического наличия файла весов
    if not os.path.exists(active_path):
        if active_model != "qwen2.5-0.5b" and os.path.exists(fallback_path):
            logger.warning("[FALLBACK] Модель %s не найдена по пути %s. Откат на %s.", active_model, active_path, fallback_path)
            active_model = "qwen2.5-0.5b"
            active_path = fallback_path
        else:
            raise FileNotFoundError(f"Файл модели не найден: {active_path}")

    # 4. Динамическое определение n_ctx из реестра
    effective_n_ctx = MODEL_REGISTRY.get(active_model, {}).get("n_ctx", 2048)

    # 5. Изолированная инициализация с защитой от C++ исключений аллокатора
    try:
        self._llm = llama_cpp.Llama(
            model_path=active_path,
            n_ctx=effective_n_ctx,
            n_gpu_layers=-1,
            verbose=False,
        )
    except Exception as exc:
        logger.error("[LLAMA-INIT-ERROR] Сбой инициализации %s: %s. Попытка аварийного отката.", active_model, exc)
        if active_model != "qwen2.5-0.5b" and os.path.exists(fallback_path):
            self._cleanup_cuda_cache()
            active_model = "qwen2.5-0.5b"
            self._llm = llama_cpp.Llama(
                model_path=fallback_path,
                n_ctx=MODEL_REGISTRY["qwen2.5-0.5b"]["n_ctx"],
                n_gpu_layers=-1,
                verbose=False,
            )
        else:
            raise
```

#### 4. Архитектурная чистота (Proof of Non-Patching):
1. **Устранение первопричины, а не симптома:** Проблема потери вопросительных знаков ликвидируется на фундаментальном языковом уровне: синтаксический анализатор оперирует грамматической структурой предложений (вводные слова, клаузы, императивные связки, отрицания, разделительные вопросы), а не набором из 5 случайных подстрок.
2. **Аппаратная безопасность и детерминированность:** Pre-flight опрос VRAM исключает обращение к аппаратному аллокатору в условиях дефицита памяти, предотвращая падения процесса Python.
3. **Безусловная надежность Tier 2:** Независимо от того, произошел ли таймаут инференса, нехватка VRAM или сбой Semantic Overlap Guard, терминальный шлюз `apply_question_guard` гарантированно восстанавливает пунктуацию пользователя.

---

## 5. Blast Radius & Edge Cases Matrix

### 5.1. Анализ зон влияния (Blast Radius)

| Подсистема | Область воздействия | Риск | Защитный барьер (Blast Shield) |
| :--- | :--- | :--- | :--- |
| **GPU VRAM** | `post_processor.py` | Падение C++ аллокатора CUDA при дефиците памяти | Pre-flight проверка `MIN_VRAM_PREFLIGHT_MB = 1400.0` + динамический `n_ctx` |
| **Файловая система** | Загрузка весов модели | Ошибка поиска файла при нестандартном CWD | Нормализация через `resolve_model_path()` + Graceful Fallback на 0.5B |
| **Смысловая целостность** | `apply_question_guard` | Искажение смысла утверждений / ложные `?` | 6-компонентный FP Shield (вводные слова, союзы, субъекты, эллипсис, оценки, императивы) |
| **Производительность** | Синтаксический анализатор | ReDoS зависание на длинных диктовках | Ограничение квантификаторов клауз: `[^,.!?;:\n]{1,80}` |

### 5.2. Расширенная матрица граничных случаев (Edge Cases Matrix — 18 сценариев)

| № | Входной текст кандидата | Ожидаемый результат | Механизм обработки |
| :-: | :--- | :--- | :--- |
| 1 | *«Я знаю, как это исправить.»* | *«Я знаю, как это исправить.»* | **FP Shield:** Субъект «Я знаю» блокирует маркер «как». |
| 2 | *«Мы выяснили, куда уходит память.»* | *«Мы выяснили, куда уходит память.»* | **FP Shield:** Субъект «Мы выяснили» сохраняет точку. |
| 3 | *«Как только мы закончим, я отпишусь.»* | *«Как только мы закончим, я отпишусь.»* | **FP Shield:** Идиома «Как только» не является вопросом. |
| 4 | *«Подскажи, где лежит конфигурационный файл.»* | *«Подскажи, где лежит конфигурационный файл?»* | **Question Guard:** Просьба «Подскажи» + союз «где» -> `?`. |
| 5 | *«Ты проверил логи или нет.»* | *«Ты проверил логи или нет?»* | **Question Guard:** Альтернативный хвост «или нет» -> `?`. |
| 6 | *«Можно ли запустить сервис без перезагрузки.»* | *«Можно ли запустить сервис без перезагрузки?»* | **Question Guard:** Модальная конструкция «Можно ли» -> `?`. |
| 7 | *«А что если нам использовать кэширование.»* | *«А что если нам использовать кэширование?»* | **Question Guard:** Гипотеза «А что если» -> `?`. |
| 8 | *«Зачем нам этот скрипт? Давай удалим его.»* | *«Зачем нам этот скрипт? Давай удалим его.»* | **Multi-clause:** Финальное предложение утвердительное -> точка. |
| 9 | *«Да.»* / *«Понял.»* | *«Да.»* / *«Понял.»* | **Bypass:** Короткие реплики (<= 1 слова) не трансформируются. |
| 10| *«Кто там?»* | *«Кто там?»* | **Idempotence:** Текст уже завершается на `?` -> без изменений. |
| 11| *«Как вы знаете, релиз запланирован на пятницу.»* | *«Как вы знаете, релиз запланирован на пятницу.»* | **D-01 (FP Intro):** Вводная конструкция со словом «Как». |
| 12| *«Скажи ему, что я уехал в офис.»* | *«Скажи ему, что я уехал в офис.»* | **D-01 (FP Subordinate):** Изъяснительный союз «, что» не вопрос. |
| 13| *«Как же здорово мы посидели.»* | *«Как же здорово мы посидели.»* | **D-01 (FP Exclamation):** Оценочно-восклицательная частица «же». |
| 14| *«Не подскажешь, сколько сейчас времени.»* | *«Не подскажешь, сколько сейчас времени?»* | **D-02 (Negative Request):** Вежливый отрицательный запрос. |
| 15| *«Не знаю, сколько это стоит.»* | *«Не знаю, сколько это стоит.»* | **D-02 (FP Ellipsis):** Опущенное подлежащее при предикате «Не знаю». |
| 16| *«Без понятия, как это работает.»* | *«Без понятия, как это работает.»* | **D-02 (FP Ellipsis):** Идиоматическое отрицание «Без понятия». |
| 17| *«Скажи ему, где лежат ключи, и иди спать.»* | *«Скажи ему, где лежат ключи, и иди спать.»* | **D-03 (Terminal Imperative):** Финальное действие императивное. |
| 18| *«Мы встречаемся завтра в десять, верно.»* | *«Мы встречаемся завтра в десять, верно?»* | **D-07 (Tag Question):** Разделительный вопрос с подтверждением. |

---

## 6. Anti-Patch Verification Table (5/5 PASS)

| Критерий проверки | Статус | Физическое архитектурное подтверждение |
| :--- | :---: | :--- |
| **1. No Magic Numbers** | **PASS** | `MIN_VRAM_PREFLIGHT_MB = 1400.0`, `MIN_FREE_VRAM_MB = 350.0`, динамический `n_ctx` (2048/4096), лимит длины клаузы (80 символов). Все константы централизованы. |
| **2. No Race Hacks** | **PASS** | 0 вызовов `time.sleep()`, синхронизация инференса гарантируется `threading.Lock(blocking=False)`. `apply_question_guard` — детерминированная pure function. |
| **3. No Symptom Muffling** | **PASS** | Превентивная pre-flight проверка свободной VRAM исключает фатальные сбои C++ аллокатора CUDA. Все случаи fallback фиксируются в логе с уровнем `WARNING`/`ERROR`. Отсутствуют `except: pass`. |
| **4. No Separation Breach** | **PASS** | Tier 2 (`apply_question_guard`) является безусловным терминальным шлюзом во ВСЕХ точках выхода из `SmartPostProcessor.process()`, гарантируя работу защиты даже при сбое SLM. |
| **5. No Partial Fixes** | **PASS** | Устранены все синтаксические бреши: вводные конструкции, подчинительные союзы, вежливые отрицания, эллипсис подлежащего, разделительные вопросы и ReDoS. |

---

## 7. Step-by-Step TDD Implementation Plan

### Фаза 1: Ahead-of-Time TDD Test Suite (Красная зона / RED)

- [ ] **Задача 1.1: Создание изолированных тестов `QuestionRegexGuard` (18 краевых случаев)**  
  **Файл:** `tests/test_smart_post_processor.py`  
  **Описание:** Написать класс `TestQuestionRegexGuard`, параметризованный всеми 18 сценариями из Edge Cases Matrix (D-01, D-02, D-03, D-07, прямые вопросы, просьбы, альтернативные хвосты, разделительные вопросы).  
  **Команда верификации:** `pytest tests/test_smart_post_processor.py -k "TestQuestionRegexGuard" -v` *(Ожидаемый результат: FAIL)*

- [ ] **Задача 1.2: Создание тестов модельного реестра, VRAM Pre-Flight и Fallback**  
  **Файл:** `tests/test_smart_post_processor.py`  
  **Описание:** Написать тесты для валидации структуры `MODEL_REGISTRY`, динамического масштабирования `n_ctx`, нормализации путей `resolve_model_path`, сценария Pre-Flight fallback при свободной памяти < 1400 МБ (D-05) и fallback при отсутствии файла весов.  
  **Команда верификации:** `pytest tests/test_smart_post_processor.py -k "TestModelRegistry" -v` *(Ожидаемый результат: FAIL)*

- [ ] **Задача 1.3: Тестирование непрерывности Tier 2 (Safety Bypass Elimination)**  
  **Файл:** `tests/test_smart_post_processor.py`  
  **Описание:** Написать тесты, проверяющие выполнение `apply_question_guard` при срабатывании Overlap Guard, превышении длины токенов и возникновении исключения инференса (D-04).  
  **Команда верификации:** `pytest tests/test_smart_post_processor.py -k "TestTier2ContinuousGuard" -v` *(Ожидаемый результат: FAIL)*

---

### Фаза 2: Синтаксический модуль QuestionRegexGuard и шлюз процесса (Зеленая зона / GREEN)

- [ ] **Задача 2.1: Реализация regex-констант и чистой функции `apply_question_guard`**  
  **Файл:** `post_processor.py`  
  **Описание:** Внедрить скомпилированные регулярные выражения (`FP_INTRO_REGEX`, `FP_SUBJECT_REGEX`, `FP_ELLIPTIC_REGEX`, `FP_SUBORDINATE_THAT_REGEX`, `FP_EXCLAMATION_REGEX`, `FP_TERMINAL_IMPERATIVE_REGEX`, `POLITE_REQUEST_REGEX`, `TAG_QUESTION_REGEX`, `ALTERNATIVE_TAIL_REGEX` и др.). Реализовать pure function `apply_question_guard(text: str) -> str`.  
  **Команда верификации:** `pytest tests/test_smart_post_processor.py -k "TestQuestionRegexGuard" -v` *(Ожидаемый результат: PASS 100%)*

- [ ] **Задача 2.2: Рефакторинг `SmartPostProcessor.process()` — безусловный терминальный шлюз**  
  **Файл:** `post_processor.py`  
  **Описание:** Удалить старый список `question_triggers`. Обернуть все точки выхода метода `process()` (штатный кандидат, fallback при сбое Semantic Overlap Guard, fallback при раздувании текста, fallback в блоке `except Exception`) в вызов `apply_question_guard()`.  
  **Команда верификации:** `pytest tests/test_smart_post_processor.py -k "TestTier2ContinuousGuard" -v` *(Ожидаемый результат: PASS)*

---

### Фаза 3: Модельный реестр, VRAM Pre-Flight Check и обогащение промпта (SLM Tier)

- [ ] **Задача 3.1: Обогащение системного Few-Shot промпта `DEFAULT_SYSTEM_PROMPT`**  
  **Файл:** `post_processor.py`  
  **Описание:** Добавить директивы синтаксического анализа и примеры для косвенных вопросов (*«подскажи, где...»*), разделительных подтверждений (*«, верно?»*) и отрицательных вежливых запросов (*«не подскажешь, сколько...»*).  
  **Команда верификации:** Тесты форматирования системного промпта.

- [ ] **Задача 3.2: Реализация `MODEL_REGISTRY`, `resolve_model_path` и Pre-Flight инициализации**  
  **Файл:** `post_processor.py`  
  **Описание:** Добавить словарь `MODEL_REGISTRY`, константу `MIN_VRAM_PREFLIGHT_MB = 1400.0` и функцию `resolve_model_path()`. В методе `initialize()` реализовать опрос памяти `get_free_vram_mb()`, превентивный fallback с предупреждением в лог, динамический расчет `n_ctx` и изолированный блок вызова `Llama()`.  
  **Команда верификации:** `pytest tests/test_smart_post_processor.py -k "TestModelRegistry" -v` *(Ожидаемый результат: PASS)*

---

### Фаза 4: Конфигурационный контракт и финальные Quality Gates

- [ ] **Задача 4.1: Актуализация конфигурации `whisper-config.json`**  
  **Файл:** `whisper-config.json`  
  **Описание:** Зафиксировать рабочие параметры под Qwen 1.5B:  
  `"model": "qwen2.5-1.5b"`, `"model_path": "models/qwen2.5-1.5b-instruct-q4_k_m.gguf"`, `"fallback_model_path": "models/qwen2.5-0.5b-instruct-q4_k_m.gguf"`, `"n_ctx": 2048`, `"n_gpu_layers": -1`.  
  **Команда верификации:** `python -c "import json; json.load(open('whisper-config.json', encoding='utf-8'))"`

- [ ] **Задача 4.2: Финальный прогон полного тестового набора кодовой базы**  
  **Команда верификации:** `pytest tests/ -v` *(100% тестов зеленые, 0 регрессий)*

- [ ] **Задача 4.3: Команда загрузки весов Qwen 1.5B**  
  **Команда:**  
  `huggingface-cli download Qwen/Qwen2.5-1.5B-Instruct-GGUF qwen2.5-1.5b-instruct-q4_k_m.gguf --local-dir models --local-dir-use-symlinks False`

---

## 8. Decision Brief для шлюза утверждения (Human Approval Gate)
1. **Архитектурная чистота (Anti-Patch 5/5 PASS):** Устранены 100% замечаний ревизии (D-01 — D-07). Примитивные списки подстрок заменены полноценным синтаксическим анализатором с защитой от ReDoS и 6-компонентным FP Shield.
2. **Аппаратная защита GPU:** VRAM Pre-flight барьер (1400 МБ) гарантирует отсутствие падений процесса из-за паники C++ аллокатора CUDA.
3. **Безусловная надежность Tier 2:** Детерминированный предохранитель вынесен в абсолютный финальный шлюз и защищает пользователя даже при таймаутах или авариях SLM.
4. **Тестовое покрытие:** Матрица краевых случаев расширена до 18 сценариев с Ahead-of-Time TDD верификацией.
