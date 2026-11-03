# Единый план реализации: Декоммиссия движка GigaAM и переход на чистый Whisper ASR (Single Living Implementation Plan)

## 1. Metadata & Status Header
- **Статус:** `[Hardened / Усилен после критики]`
- **Дата составления:** 2026-11-03
- **Фаза проекта (Slug):** `remove-gigaam`
- **Базовая ветка / Коммит:** `main` (Working Tree)
- **Архитектурный стандарт:** Two-Stroke Pipeline (TSP), Single Living Plan, Zero Quick-Patches
- **Роль:** Principal Systems Architect & Hardening Engineer
- **Опорные артефакты:**
  - Намерение: [`docs/intents/remove-gigaam.intent.md`](file:///c:/Projects/whisper-type/docs/intents/remove-gigaam.intent.md)
  - Аудит кодовой базы: [`docs/audits/remove-gigaam-audit.md`](file:///c:/Projects/whisper-type/docs/audits/remove-gigaam-audit.md)
  - Отчет критики: [`docs/critiques/remove-gigaam-critique.md`](file:///c:/Projects/whisper-type/docs/critiques/remove-gigaam-critique.md)
  - Промпт харденинга: [`docs/prompts/remove-gigaam-hardening-prompt.md`](file:///c:/Projects/whisper-type/docs/prompts/remove-gigaam-hardening-prompt.md)

---

## 2. Журнал изменений по результатам критики (Critique Remediation Log D-01..D-07)

В рамках Такта 4B в черновик плана интегрированы исправления всех 7 выявленных архитектурных рисков:
1. **D-01 (Контракты импортов `file_transcriber.py` и `ipc_server.py`):** Добавлен предварительный аудит импортов в Задачу 1.1 и Задача 1.4. В `asr_engines.py` гарантирован экспорт синглтона `engine = WhisperEngine()`, а класс сохраняет атрибут `name = "whisper"` для бесшовной интеграции с извлечением базовой модели `model.model`.
2. **D-02 (Аппаратный CUDA-to-CPU Fallback):** В Задачу 1.2 и раздел 3.2 включен дефенсивный блок `try...except` в `WhisperEngine.load()`: при блокировке CUDA-контекста, выходе ноутбука из сна или нехватке VRAM рантайм автоматически переключается на `device="cpu"`, `compute_type="int8"`.
3. **D-03 (Устранение зомби-кода `switch_engine` и `current_engine`):** В Задачи 2.1 и 2.3 явно добавлены физическое удаление функции `switch_engine()`, глобальной переменной `current_engine`, а также очистка тултипа трея (статический заголовок `Whisper-Type: Ready`).
4. **D-04 (Дефенсивная обработка `context=None`):** В метод `WhisperEngine.transcribe()` (Задача 1.2) добавлена гарантированная нормализация `context = context or {}` первой строкой метода для полного исключения `AttributeError`.
5. **D-05 (Рефакторинг `save_config()`):** В Задачу 2.4 включена хирургическая модификация функции `save_config()`: исключена сериализация ключа `"engine"` и ликвидированы любые обращения к `current_engine`.
6. **D-06 (Калибровка TDD-каркаса `verify_whisper_engine.py`):** В Задаче 0.1 ассерт обработки синусоиды скорректирован с учетом работы Silero VAD (`assert isinstance(text, str)`, пустая строка валидна). Добавлена поддержка легковесного CPU-запуска (`--model tiny --device cpu`) и обязательные тесты вызова с `context=None`.
7. **D-07 (Актуализация документации `README.md`):** В Фазу 3 включена новая Задача 3.3 по удалению упоминаний GigaAM, хоткея `ctrl+alt+e` и актуализации перечня горячих клавиш.

---

## 3. Technical Audit & Root Cause (Физический аудит и первопричины)

В ходе судебно-технического аудита кодовой базы `whisper-type` выявлено, что внедрение второго ASR-движка (Sber GigaAM v2_ctc) привело к формированию системного технического долга и деградации пользовательского опыта диктовки:

### 3.1. Физические первопричины (Root Causes)
1. **Функциональная непригодность для IT-домена (Лексический барьер):**
   - Модель `GigaAM v2_ctc` использует моноязычный русский словарь токенов CTC.
   - Английские ключевые слова (`def`, `async`, `SELECT`, `git commit`), названия библиотек и идентификаторы либо транслитерируются с искажениями («гит коммит», «деф»), либо проглатываются. Для рабочего инструмента разработчика это неприемлемо.
2. **Аппаратный барьер видеопамяти (VRAM Wall на GPU 4096 МБ):**
   - Целевое устройство пользователя оснащено видеокартой NVIDIA GeForce RTX 3050 Ti Laptop с жестким лимитом памяти в 4096 МБ.
   - Совместное размещение в окружении рантаймов PyTorch (`gigaam`, `torchaudio`, модель `models/silero_punc.pt` через `torch.package`) и CTranslate2 (`faster-whisper`) приводит к паразитной фрагментации CUDA-памяти и рискам неконтролируемого CUDA OOM при обработке длинных аудиосегментов.
3. **Паразитная сложность и гонки состояний (Accidental Architecture Complexity):**
   - Внедрение класса [`EngineManager`](file:///c:/Projects/whisper-type/asr_engines.py#L225-L313) породило искусственный слой абстракции с динамической выгрузкой/загрузкой моделей по хоткею [`ctrl+alt+e`](file:///c:/Projects/whisper-type/whisper-dictate.py#L80-L81).
   - Фоновый поток [`engine_switch_hotkey_loop`](file:///c:/Projects/whisper-type/whisper-dictate.py#L1373-L1385) создал гонку состояний (race condition): нажатие хоткея переключения во время записи аудио по `ctrl+alt+d` вызывает конфликт доступа к GPU и падение приложения.
   - Метод `transcribe` в `EngineManager` содержал антипаттерн скрытия симптомов (`try ... except ... fallback to whisper`), маскировавший сбои GigaAM вместо их устранения.

### 3.2. Затронутые физические файлы и линии кода
- [`asr_engines.py`](file:///c:/Projects/whisper-type/asr_engines.py#L4-L8): устаревшая документация модуля с упоминанием GigaAM.
- [`asr_engines.py`](file:///c:/Projects/whisper-type/asr_engines.py#L21-L40): абстрактный класс `BaseEngine` (избыточен при едином движке).
- [`asr_engines.py`](file:///c:/Projects/whisper-type/asr_engines.py#L107-L224): класс `GigaAMEngine` (~120 строк) со специфичным CTC-пайплайном, нарезкой на чанки по 22 с и Silero TE.
- [`asr_engines.py`](file:///c:/Projects/whisper-type/asr_engines.py#L225-L313): класс `EngineManager` с полиморфным управлением и аварийным fallback.
- [`whisper-dictate.py`](file:///c:/Projects/whisper-type/whisper-dictate.py#L80-L81): константы `ENGINE_SWITCH_HOTKEY = "ctrl+alt+e"` и `DEFAULT_ENGINE = "whisper"`.
- [`whisper-dictate.py`](file:///c:/Projects/whisper-type/whisper-dictate.py#L1373-L1385): функция `switch_engine()` и поток `engine_switch_hotkey_loop()`.
- [`whisper-dictate.py`](file:///c:/Projects/whisper-type/whisper-dictate.py): вызовы создания `EngineManager`, радиокнопки переключения в трее `pystray`, метод `save_config()`.
- [`post_processor.py`](file:///c:/Projects/whisper-type/post_processor.py): регулярные выражения очистки "гига ам" в `PROJECT_TERMS` и упоминания GigaAM в системном промпте.
- [`whisper-config.json`](file:///c:/Projects/whisper-type/whisper-config.json): устаревший ключ `"engine": "whisper"`.
- [`verify_dual_engine.py`](file:///c:/Projects/whisper-type/verify_dual_engine.py): тестовый стенд дуального режима (подлежит удалению).
- `models/silero_punc.pt`: чекпоинт Silero TE (~80 МБ, подлежит удалению).
- [`README.md`](file:///c:/Projects/whisper-type/README.md): устаревшие пользовательские инструкции по переключению движков.

---

## 4. Architecture Design & Proof of Non-Patching (Архитектурное решение)

Выбран **Сценарий 5 (Победитель анализа компромиссов)**: глубокая in-place вычистка с сохранением стабильного интерфейса `WhisperEngine`, дефенсивный fallback CUDA->CPU, защита от устаревших ключей конфигурации и полная ликвидация сопутствующих артефактов.

### 4.1. Архитектурная топология ДО и ПОСЛЕ

#### До декоммиссии (Dual Engine Monolith with Leaks):
```mermaid
graph TD
    UI[Tray / Hotkeys] -->|ctrl+alt+e| HKL[engine_switch_hotkey_loop]
    UI -->|ctrl+alt+d| Main[whisper-dictate.py]
    Main --> EM[EngineManager]
    EM -->|Fallback / Active| WE[WhisperEngine / CTranslate2]
    EM -->|Active / OOM Risk| GE[GigaAMEngine / PyTorch CTC]
    GE --> SP[Silero Punctuation: silero_punc.pt]
    FS[FileTranscriptionServer] --> EM
```

#### После декоммиссии (Pure Whisper Direct Pipeline):
```mermaid
graph TD
    UI[Tray Menu] -->|ctrl+alt+d| Main[whisper-dictate.py]
    Main -->|Прямой вызов| WE[asr_engines.WhisperEngine]
    FS[FileTranscriptionServer] -->|Прямой вызов| WE
    WE --> CT2[CTranslate2: large-v3-turbo / large-v3]
    WE --> VAD[Silero VAD встроен в faster-whisper]
```

### 4.2. Архитектурный контракт класса `WhisperEngine`
В модуле [`asr_engines.py`](file:///c:/Projects/whisper-type/asr_engines.py) устраняются классы `BaseEngine`, `GigaAMEngine` и `EngineManager`. Модуль становится компактным поставщиком класса `WhisperEngine`:

```python
import logging
from typing import Optional, List, Callable, Any
import numpy as np
from faster_whisper import WhisperModel

logger = logging.getLogger(__name__)

class WhisperEngine:
    """Чистый движок инференса OpenAI Whisper через CTranslate2 (faster-whisper)."""
    
    def __init__(self, model_size: str = "large-v3-turbo", device: str = "cuda", compute_type: str = "int8_float16"):
        self.name = "whisper"
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self.model: Optional[WhisperModel] = None
        self.is_loaded = False

    def load(self) -> None:
        """Инициализация модели WhisperModel с аппаратным CUDA fallback на CPU при сбоях."""
        if self.is_loaded and self.model is not None:
            return
        
        logger.info(f"Загрузка модели Whisper ({self.model_size}) на {self.device} [{self.compute_type}]...")
        try:
            self.model = WhisperModel(self.model_size, device=self.device, compute_type=self.compute_type)
            self.is_loaded = True
        except Exception as e:
            if self.device == "cuda":
                logger.warning(f"Сбой загрузки на CUDA ({e}). Аварийный fallback на CPU...")
                self.device = "cpu"
                self.compute_type = "int8"
                self.model = WhisperModel(self.model_size, device="cpu", compute_type="int8")
                self.is_loaded = True
            else:
                logger.error(f"Критическая ошибка инициализации модели Whisper: {e}")
                raise

    def unload(self) -> None:
        """Освобождение VRAM и деинициализация модели."""
        if self.model is not None:
            del self.model
            self.model = None
        self.is_loaded = False
        logger.info("Модель Whisper выгружена из памяти.")

    def transcribe(self, audio_data: np.ndarray, duration: float, context: Optional[dict] = None) -> str:
        """
        Транскрибация аудио-массива.
        Гарантирует дефенсивную обработку context=None (D-04).
        """
        if not self.is_loaded or self.model is None:
            self.load()

        context = context or {}
        initial_prompt = context.get("initial_prompt", "")
        filter_hallucinations = context.get("filter_hallucinations", None)
        process_segments = context.get("process_segments_and_punctuation", None)

        segments, info = self.model.transcribe(
            audio_data,
            beam_size=5,
            language="ru",
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=500),
            initial_prompt=initial_prompt
        )
        segment_list = list(segments)

        if filter_hallucinations:
            segment_list = filter_hallucinations(segment_list)

        if process_segments:
            return process_segments(segment_list, audio_data)

        return " ".join([s.text.strip() for s in segment_list if s.text.strip()])

# Экспорт синглтона по умолчанию для потребителей (D-01)
engine = WhisperEngine()
```

### 4.3. Доказательство отсутствия полумер (Proof of Non-Patching)
1. **Устранение причины, а не симптома:** Вместо добавления блокировок `threading.Lock` вокруг смены движка в памяти GPU, удален сам источник гонки — переключатель движков, функция `switch_engine()` и динамическая выгрузка модели.
2. **Нулевой оверхед по VRAM:** Вместо очистки кэша PyTorch через `torch.cuda.empty_cache()` после сбоев GigaAM, PyTorch исключен из горячего пути инференса диктовки. Вся VRAM (до 4096 МБ) отдана под легковесный CTranslate2.
3. **Безопасность внешних контрактов:** Сигнатура `transcribe(audio_data, duration, context)` и атрибут `name = "whisper"` сохранены без изменений, что гарантирует 100% стабильность сервиса фоновой транскрибации файлов из Проводника ([`ipc_server.py`](file:///c:/Projects/whisper-type/ipc_server.py) и [`file_transcriber.py`](file:///c:/Projects/whisper-type/file_transcriber.py)).
4. **Защита от устаревшего конфига и регрессий сохранения:** Логика парсинга конфигурации дефенсивно игнорирует ключ `"engine"`, а `save_config()` не записывает его повторно при изменении любых других настроек пользователем.
5. **Аппаратная отказоустойчивость:** Аппаратный fallback с CUDA на CPU в `load()` предотвращает аварийный краш демона при выходе мобильного ноутбука из сна или блокировке видеодрайвера.

---

## 5. Blast Radius & Edge Cases (Радиус поражения и граничные условия)

### 5.1. Матрица воздействия компонентов (Blast Radius Matrix)

| Компонент / Файл | Характер изменений | Степень риска | Защитный экран (Blast Shield) |
| :--- | :--- | :---: | :--- |
| **`asr_engines.py`** | Удаление `GigaAMEngine`, `EngineManager`, `BaseEngine`. Очистка импортов `gigaam`, `torch`. | **Средняя** | Сохранение публичного интерфейса `WhisperEngine.transcribe()`, атрибута `name` и экспорта синглтона `engine`. |
| **`whisper-dictate.py`** | Удаление хоткея `ctrl+alt+e`, функции `switch_engine()`, переменной `current_engine`, радиокнопок трея. | **Средняя** | Горячая клавиша диктовки `ctrl+alt+d` и логика кольцевого буфера звука не модифицируются. |
| **`post_processor.py`** | Удаление паттернов "гигаам" из `PROJECT_TERMS` и системного промпта. | **Низкая** | Базовые правила пунктуации и форматирования IT-терминов остаются нетронутыми. |
| **`whisper-config.json`** | Удаление ключа `"engine"`. | **Низкая** | Обратная совместимость при загрузке: дефолт на чистый Whisper без исключений. |
| **`file_transcriber.py`** | Использование `asr_engines.WhisperEngine`. | **Низкая** | Проверка свойства `hasattr(model, 'model')` и вызова `transcribe_file` через Ahead-of-Time тесты. |
| **`README.md`** | Удаление устаревших инструкций по GigaAM и `ctrl+alt+e`. | **Низкая** | Синхронизация пользовательской документации с кодом системы. |
| **`models/silero_punc.pt`** | Физическое удаление файла с диска. | **Нулевая** | Silero VAD встроен в `faster-whisper` и не зависит от чекпоинта Silero TE. |
| **`verify_dual_engine.py`**| Удаление устаревшего стенда. | **Нулевая** | Замена на новый Ahead-of-Time тест `verify_whisper_engine.py`. |

### 5.2. Граничные сценарии и обработка отказов (Failure Modes)
1. **Пользовательский файл конфигурации содержит `"engine": "gigaam"`:**
   - *Поведение:* В `whisper-dictate.py` при чтении конфигурации ключ `"engine"` отбрасывается без ошибок. Функция `save_config()` не сохраняет этот ключ обратно на диск.
2. **Сбой CUDA при выходе из сна или нехватке VRAM:**
   - *Поведение:* Метод `WhisperEngine.load()` перехватывает сбой и плавно переводит инференс на CPU (`compute_type="int8"`), выводя предупреждение в лог без падения процесса.
3. **Вызов `WhisperEngine.transcribe()` со значением `context=None`:**
   - *Поведение:* Нормализация `context = context or {}` исключает возникновение `AttributeError` при обращении к `.get()`.
4. **Параллельная транскрибация длинного файла из Проводника во время диктовки:**
   - Модель `WhisperEngine` разделяется между живой диктовкой и сервером `FileTranscriptionServer`. Существующий флаг `_live_dictation_active` гарантирует корректный приоритет микрофона без конфликтов на GPU.

---

## 6. Anti-Patch Verification Table (5/5 PASS)

| № | Критерий архитектурной чистоты | Статус | Физическое архитектурное обоснование |
| :-: | :--- | :---: | :--- |
| **1** | **No Magic Numbers** | **PASS** | Ликвидированы фиксированные константы CTC-нарезки аудио `max_chunk_samples = 22 * 16000` (22 сек) и эвристические задержки ожидания модели. Whisper работает на нативных 30-секундных окнах CTranslate2. |
| **2** | **No Race Hacks** | **PASS** | Физически удалены конкурирующий поток `engine_switch_hotkey_loop`, функция `switch_engine()` и переменная `current_engine`. Полностью исключена параллельная смена движка во время записи диктовки. |
| **3** | **No Symptom Muffling** | **PASS** | Ликвидирован антипаттерн `try...except fallback to whisper` внутри цикла транскрибации. Внедрен детерминированный системный fallback CUDA->CPU на уровне инициализации модели в `load()`. |
| **4** | **No Separation Breach** | **PASS** | Контекстное меню трея и процедура сохранения конфигурации `save_config()` очищены от логики выбора движка. `asr_engines.py` предоставляет чистый интерфейс `WhisperEngine`. |
| **5** | **No Partial Fixes** | **PASS** | Декоммиссия охватывает все слои: код, конфиг, трей, обработку граничных условий `context=None`, TDD-тесты, удаление устаревших весов на диске и обновление документации `README.md`. |

---

## 7. Step-by-Step TDD Implementation Plan (Пошаговый инженерный план)

### Фаза 0: Ahead-of-Time TDD Harness (Тестовый каркас)
- [ ] **Задача 0.1: Создание независимого верификационного теста `verify_whisper_engine.py` (D-04, D-06)**
  - **Файл:** `verify_whisper_engine.py`
  - **Действие:** Написать легковесный автономный тест, который:
    1. Проверяет отсутствие импортов `gigaam`, `torchaudio`, `torch.package` в проекте.
    2. Поддерживает запуск с параметрами (по умолчанию легковесный режим `--device cpu --model tiny`, либо `--device cuda --model large-v3-turbo` при явном флаге).
    3. Инициализирует `asr_engines.WhisperEngine`.
    4. Тестирует вызов `engine.transcribe(audio_data, duration, context=None)` на синусоидальном аудио (проверяет `assert isinstance(text, str)`, пустой результат VAD валиден и не вызывает сбоев).
    5. Тестирует вызов `engine.transcribe(audio_data, duration, context={"initial_prompt": "Тест"})`.
    6. Проверяет корректность работы механизма `unload()`.
  - **Верификация:** `python verify_whisper_engine.py --device cpu --model tiny`

### Фаза 1: Хирургический рефакторинг `asr_engines.py`
- [ ] **Задача 1.1: Аудит зависимостей и очистка секции импортов (D-01)**
  - **Файл:** [`asr_engines.py`](file:///c:/Projects/whisper-type/asr_engines.py#L1-L20)
  - **Действие:** Удалить неиспользуемые импорты (`import torch`, `import torchaudio`, условный `import gigaam`). Обновить docstring модуля, зафиксировав фокус исключительно на Whisper ASR.
- [ ] **Задача 1.2: Ликвидация классов `BaseEngine`, `GigaAMEngine`, `EngineManager` и внедрение дефенсивных контрактов (D-02, D-04)**
  - **Файл:** [`asr_engines.py`](file:///c:/Projects/whisper-type/asr_engines.py#L21-L313)
  - **Действие:** Удалить `BaseEngine`, `GigaAMEngine` и `EngineManager`.
  - **Действие:** В `WhisperEngine.load()` реализовать CUDA->CPU fallback при сбоях драйвера/OOM.
  - **Действие:** В `WhisperEngine.transcribe()` добавить `context = context or {}` первой строкой метода.
  - **Действие:** Сохранить атрибут `self.name = "whisper"` для совместимости с `file_transcriber.py`.
- [ ] **Задача 1.3: Очистка глобального экспорта инстанса (D-01)**
  - **Файл:** [`asr_engines.py`](file:///c:/Projects/whisper-type/asr_engines.py)
  - **Действие:** Обеспечить экспорт по умолчанию: `engine = WhisperEngine()`.
- [ ] **Задача 1.4: Аудит совместимости `file_transcriber.py` и `ipc_server.py` (D-01)**
  - **Файлы:** [`file_transcriber.py`](file:///c:/Projects/whisper-type/file_transcriber.py), [`ipc_server.py`](file:///c:/Projects/whisper-type/ipc_server.py)
  - **Действие:** Убедиться, что потребители получают инстанс `WhisperEngine` и корректно извлекают `model.model`. При необходимости скорректировать прямые обращения.
  - **Верификация:** `python -m py_compile asr_engines.py file_transcriber.py ipc_server.py`

### Фаза 2: Рефакторинг основного демона `whisper-dictate.py`
- [ ] **Задача 2.1: Удаление констант, потока переключения и функции `switch_engine` (D-03)**
  - **Файл:** [`whisper-dictate.py`](file:///c:/Projects/whisper-type/whisper-dictate.py#L80-L85), [`whisper-dictate.py`](file:///c:/Projects/whisper-type/whisper-dictate.py#L1373-L1385)
  - **Действие:** Удалить константы `ENGINE_SWITCH_HOTKEY = "ctrl+alt+e"` и `DEFAULT_ENGINE`.
  - **Действие:** Удалить функцию `engine_switch_hotkey_loop()`, функцию `switch_engine()` и строчку ее запуска в потоке демона внутри `main()`.
  - **Действие:** Удалить глобальную переменную `current_engine`.
- [ ] **Задача 2.2: Прямая инициализация движка вместо `EngineManager`**
  - **Файл:** [`whisper-dictate.py`](file:///c:/Projects/whisper-type/whisper-dictate.py)
  - **Действие:** Заменить вызов `engine_mgr = asr_engines.EngineManager(...)` на `engine = asr_engines.WhisperEngine(model_size=..., device=..., compute_type=...)`.
  - **Действие:** Привязать глобальную ссылку `model = engine`.
- [ ] **Задача 2.3: Очистка контекстного меню трея (`pystray`) и подсказки (D-03)**
  - **Файл:** [`whisper-dictate.py`](file:///c:/Projects/whisper-type/whisper-dictate.py)
  - **Действие:** Удалить пункты меню переключения движка (радиокнопки "ASR: Whisper", "ASR: GigaAM") и связанные коллбэки.
  - **Действие:** Установить статический заголовок подсказки трея (tooltip) `Whisper-Type: Ready` без упоминания текущего движка.
- [ ] **Задача 2.4: Дефенсивная загрузка и сохранение конфигурации (D-05)**
  - **Файл:** [`whisper-dictate.py`](file:///c:/Projects/whisper-type/whisper-dictate.py)
  - **Действие:** В `load_config()` игнорировать ключ `"engine"` без ошибок.
  - **Действие:** В `save_config()` полностью удалить сохранение ключа `"engine"` и любые зависимости от `current_engine`.
  - **Верификация:** `python -m py_compile whisper-dictate.py`

### Фаза 3: Синхронизация конфигурации, постпроцессора и документации
- [ ] **Задача 3.1: Удаление ключа `engine` из конфигурационного файла**
  - **Файл:** [`whisper-config.json`](file:///c:/Projects/whisper-type/whisper-config.json)
  - **Действие:** Удалить строку `"engine": "whisper"`. Оставить `"smart_post_processing": true`, `"calm_mode": false`.
- [ ] **Задача 3.2: Очистка терминологического словаря и промпта**
  - **Файл:** [`post_processor.py`](file:///c:/Projects/whisper-type/post_processor.py)
  - **Действие:** Удалить из словаря `PROJECT_TERMS` регулярные выражения для терминов "гига ам", "гигаам", "sber gigaam".
  - **Действие:** Удалить из `DEFAULT_SYSTEM_PROMPT` упоминания и примеры исправления ошибок GigaAM.
  - **Верификация:** `python -m py_compile post_processor.py`
- [ ] **Задача 3.3: Актуализация пользовательской документации (D-07)**
  - **Файл:** [`README.md`](file:///c:/Projects/whisper-type/README.md)
  - **Действие:** Удалить инструкции по переключению движков и хоткею `ctrl+alt+e`. Зафиксировать, что проект работает на чистом Whisper large-v3-turbo / CTranslate2. Обновить таблицу горячих клавиш.

### Фаза 4: Ликвидация устаревших артефактов и очистка окружения
- [ ] **Задача 4.1: Удаление устаревшего тестового скрипта**
  - **Файл:** [`verify_dual_engine.py`](file:///c:/Projects/whisper-type/verify_dual_engine.py)
  - **Действие:** Физически удалить файл `verify_dual_engine.py`.
- [ ] **Задача 4.2: Удаление чекпоинта Silero Punctuation**
  - **Файл:** `models/silero_punc.pt`
  - **Действие:** Удалить чекпоинт `models/silero_punc.pt` с диска (освобождение ~80-100 МБ).
- [ ] **Задача 4.3: Документирование команды очистки виртуального окружения**
  - **Действие:** Сформировать точную команду для пользователя на деинсталляцию неиспользуемых библиотек:
    ```bash
    pip uninstall gigaam torchaudio -y
    ```

### Фаза 5: Комплексная валидация и Quality Gates
- [ ] **Задача 5.1: Запуск автономного теста ASR-инференса**
  - **Команда:** `python verify_whisper_engine.py`
  - **Критерий успеха:** Инициализация WhisperModel выполнена, тестовый буфер транскрибирован с context=None и context=dict, зависимости от GigaAM отсутствуют.
- [ ] **Задача 5.2: Комплексная синтаксическая компиляция всего проекта**
  - **Команда:** `python -m py_compile asr_engines.py whisper-dictate.py post_processor.py file_transcriber.py ipc_server.py`
  - **Критерий успеха:** Код возврата 0, отсутствие синтаксических ошибок.
- [ ] **Задача 5.3: Аудит отсутствия ссылок на `gigaam` в рабочей директории**
  - **Команда:** Проверка grep по `asr_engines.py`, `whisper-dictate.py`, `post_processor.py`, `whisper-config.json`, `README.md`.
  - **Критерий успеха:** 0 вхождений `gigaam` в кодовой базе проекта.
- [ ] **Задача 5.4: Проверка статуса Git перед коммитом**
  - **Команда:** `git status --porcelain`
  - **Критерий успеха:** Отсутствие неконтролируемых файлов и артефактов.

---

## 8. Definition of Done (Критерии завершения)
1. В кодовой базе `whisper-type` полностью отсутствуют импорты и упоминания `gigaam`, `torchaudio` и `silero_punc.pt`.
2. Живая диктовка по `ctrl+alt+d` стартует и корректно распознает речь через `faster-whisper` (`large-v3-turbo` / `large-v3`).
3. Клавиша `ctrl+alt+e` не перехватывается, фоновый поток переключения и функция `switch_engine()` ликвидированы.
4. Контекстное меню трея лаконично, не содержит радиокнопок движка; `save_config()` не записывает устаревший ключ.
5. Интеграция фоновой транскрибации файлов из Проводника (`file_transcriber.py`) работает штатно.
6. Вызов `transcribe()` с `context=None` не вызывает `AttributeError`.
7. Аппаратный сбой CUDA в `load()` корректно перехватывается с fallback на CPU.
8. Документация `README.md` полностью синхронизирована с кодовой базой.
9. Тестовый каркас `verify_whisper_engine.py` проходит со статусом 100% PASS.
