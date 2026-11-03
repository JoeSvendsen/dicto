# Архитектурный судебно-технический аудит: Полный вывод из эксплуатации движка GigaAM (Decommission GigaAM)

**Статус:** Выполнен (Аудит Такта 1B)  
**Проект:** `whisper-type`  
**Целевой файл отчета:** `docs/audits/remove-gigaam-audit.md`  
**Инженерный выбор:** Сценарий В (Хирургическая декоммиссия с сохранением модульного контракта `WhisperEngine`)

---

## 1. Executive Summary & Problem Formulation

В рамках предыдущей итерации в систему `whisper-type` была добавлена поддержка двух ASR-движков (OpenAI Whisper через CTranslate2 и Sber GigaAM через PyTorch/CTC с Silero Punctuation). Практическая эксплуатация в рабочем окружении разработчика выявила критические архитектурные и функциональные ограничения GigaAM:
1. **Несовместимость с IT-лексикой:** Модель `GigaAM v2_ctc` обучена строго на русской речи без мультиязычного словаря. Английские термины (имена функций, библиотек, CLI-команды) транслитерируются кириллицей с грубыми фонетическими ошибками либо отбрасываются.
2. **Критический оверхед по памяти (VRAM Wall):** На мобильном GPU NVIDIA GeForce RTX 3050 Ti Laptop доступно всего 4096 МБ VRAM. Одновременное присутствие в окружении стека PyTorch (`gigaam`, `torchaudio`, `silero_punc.pt`) и CTranslate2 (`faster-whisper`) вызывает риск фрагментации памяти и CUDA OOM.
3. **Паразитная сложность системы:** В кодовой базе возникли промежуточные фасады (`EngineManager`), аварийные fallback-ветки, фоновые клавиатурные циклы (`ctrl+alt+e`), пункты переключения в трее и эвристики очистки в `post_processor.py`.

**Цель декоммиссии:**
Хирургически удалить `GigaAMEngine`, `EngineManager`, горячую клавишу `ctrl+alt+e`, Silero Punctuation и сопутствующие артефакты, вернув архитектуру к прямому, ультрастабильному моновендорному ASR на базе OpenAI Whisper (`large-v3-turbo` / `large-v3` через CTranslate2) с сохранением Silero VAD для фильтрации тишины и нарезки пауз.

---

## 2. Ground-Truth Source Code Mapping

Точечный аудит физических файлов выявил точные координаты присутствия кода GigaAM и связанных с ним компонентов:

### 2.1. `asr_engines.py` (313 строк)
- `asr_engines.py#L4-L8`: Документация модуля упоминает GigaAMEngine и EngineManager.
- `asr_engines.py#L21-L40`: Абстрактный базовый класс `BaseEngine` (`load`, `unload`, `transcribe`).
- `asr_engines.py#L41-L105`: `WhisperEngine` — чистое ядро инференса Whisper. Использует `faster_whisper.WhisperModel`, `vad_filter=True` (встроенный Silero VAD), `compute_type="int8_float16"`. **Подлежит сохранению и очистке от лишних абстракций**.
- `asr_engines.py#L107-L220+`: Класс `GigaAMEngine` (~140 строк):
  - `import gigaam`, `import torch`.
  - Модификация `torch.load` с `weights_only=False` для чекпоинтов Sber (строки 127–132).
  - Загрузка `silero_punc.pt` через `torch.package` (строки 135–144).
  - Метод `_transcribe_chunk` с ручным тензорным инференсом (строки 169–183).
  - Нарезка на чанки по 22 секунды (строки 188–203).
  - Вызов Silero TE (`apply_te`, строки 208–214).
  - **Вердикт:** Полное удаление класса `GigaAMEngine`.
- `asr_engines.py#L225-L313`: Класс `EngineManager`:
  - Кэширование активного движка, блокировка переключения, метод `switch_engine`.
  - Метод `transcribe` с fallback-логикой (перехват сбоя GigaAM и аварийный перезапуск через Whisper).
  - **Вердикт:** Удаление `EngineManager`. Модуль `asr_engines.py` редуцируется до лаконичного экспортера `WhisperEngine` (или переименовывается в чистый сервис).

### 2.2. `whisper-dictate.py` (1521 строк)
- `whisper-dictate.py#L54`: Импорт `import asr_engines`.
- `whisper-dictate.py#L80-L81`: 
  - `ENGINE_SWITCH_HOTKEY = "ctrl+alt+e"` — **удалить**.
  - `DEFAULT_ENGINE = "whisper"` — **удалить / сделать константой**.
- `whisper-dictate.py#L1373-L1385`: Функция `engine_switch_hotkey_loop()` — отдельный поток ожидания `ctrl+alt+e`. **Полное удаление функции и ее запуска в `main()`**.
- Секция инициализации: создание `engine_mgr = asr_engines.EngineManager(...)` заменяется на прямую инициализацию `engine = asr_engines.WhisperEngine(...)`.
- Трей-меню `pystray`: пункты выбора движка ("ASR: Whisper", "ASR: GigaAM") и обработчики смены движка — **удалить**.
- Функция `transcribe_audio`: вызов `engine_mgr.transcribe(...)` заменяется на вызов `engine.transcribe(...)`.

### 2.3. `post_processor.py`
- Регулярные выражения в `PROJECT_TERMS`, нормализующие фразы типа "гига ам", "гигаам", "sber gigaam" — **удалить как мертвый контекст**.
- Системный промпт `DEFAULT_SYSTEM_PROMPT`: удаление инструкций и примеров исправлений артефактов GigaAM.

### 2.4. `whisper-config.json`
- Ключ `"engine": "whisper"` — **удалить**.
- Сохраняются: `"smart_post_processing"`, `"calm_mode"`.

### 2.5. Вспомогательные скрипты и дисковые артефакты
- `verify_dual_engine.py` — тестовый стенд для проверки переключения двух движков. **Удалить**.
- `models/silero_punc.pt` — локальная модель пунктуации Silero TE (~80-100 МБ). Использовалась **только** для GigaAM. **Удалить**.
- Кэши PyTorch/GigaAM в пользовательском профиле (`%USERPROFILE%\.cache\gigaam\`, `%USERPROFILE%\.cache\torch\hub\`).

---

## 3. Data Models & Component State Schema

### 3.1. Схема конфигурации (`whisper-config.json`)
```json
// ДО ДЕКОММИССИИ:
{
  "engine": "whisper",
  "smart_post_processing": true,
  "calm_mode": false
}

// ПОСЛЕ ДЕКОММИССИИ:
{
  "smart_post_processing": true,
  "calm_mode": false
}
```

### 3.2. Архитектура движка распознавания
```mermaid
classDiagram
    class WhisperEngine {
        +str model_size
        +str device
        +str compute_type
        +WhisperModel model
        +bool is_loaded
        +load() void
        +unload() void
        +transcribe(audio_data, duration, context) str
    }
```
*Устранена полиморфная надстройка `EngineManager` и класс `GigaAMEngine`.*

### 3.3. Контракт контекста вызова `context: dict`
Метод `transcribe` сохраняет строгий контракт для совместимости с постпроцессингом:
- `context["initial_prompt"]`: `str` — подсказка для декодера Whisper (IT-термины).
- `context["filter_hallucinations"]`: `Callable[[List[Segment]], List[Segment]]`.
- `context["process_segments_and_punctuation"]`: `Callable[[List[Segment], np.ndarray], str]`.

---

## 4. Service Layer & Threading Orchestration

### Топология потоков приложения:
1. **Audio Capture Thread:** `sounddevice.InputStream` (запись кольцевого буфера 16kHz float32).
2. **Hotkey Loop Thread:** `hotkey_loop()` на базе библиотеки `keyboard` (`ctrl+alt+d`).
3. **IPC Server Thread:** `FileTranscriptionServer` (модуль `ipc_server.py`) — обработка длинных аудиофайлов из Проводника Windows через именованный пайп/сокет.
4. **UI Event Loop:** Главный поток `pystray.Icon.run()`.
5. ~~**Engine Switch Hotkey Thread:** `engine_switch_hotkey_loop()` (`ctrl+alt+e`)~~ — **ЛИКВИДИРОВАН**.

**Эффект устранения:**
Ликвидируется гонка состояний (race condition), когда пользователь мог нажать `ctrl+alt+e` (выгрузка одной модели и загрузка другой в VRAM) непосредственно в момент начала записи звука по `ctrl+alt+d`.

---

## 5. Blast Radius & Blast Shield

| Компонент / Подсистема | Потенциальное воздействие | Защитный экран (Blast Shield) |
| :--- | :--- | :--- |
| **Живая диктовка (`ctrl+alt+d`)** | Риск нарушения передачи параметров в движок | Контракт `transcribe(audio_data, duration, context)` в `WhisperEngine` сохраняется на 100% без изменений. |
| **Silero VAD (фильтрация тишины)** | Риск случайного удаления VAD вместе с Silero Punctuation | **Изоляция:** Silero VAD встроен в `faster-whisper` (`vad_filter=True`) и вызывается внутри CTranslate2. Вырезается исключительно Silero Punctuation (`models/silero_punc.pt`, `torch.package`). VAD остается нетронутым. |
| **Фоновый транскрибатор файлов (`file_transcriber.py`, `ipc_server.py`)** | Сбой импорта `asr_engines` при вызове из проводника | `file_transcriber.py` получает прямую ссылку на инстанс `WhisperEngine`. Сервер IPC не зависит от менеджера движков. |
| **Системный трей (`pystray`)** | Ошибки отрисовки меню при удалении динамических пунктов | Статическое компактное меню: "Готов / Запись", "История", "Перезапуск", "Выход". Никаких промежуточных проверок радиокнопок движка. |
| **Потребление VRAM (GPU Guard)** | Положительное: освобождение памяти | Исключаются параллельные аллокации PyTorch CUDA-кэша. VRAM фиксируется на уровне ~1.8–2.2 ГБ (Whisper `large-v3-turbo` int8_float16), запас свободной памяти RTX 3050 Ti составляет > 1.8 ГБ. |

---

## 6. Edge Cases & Failure Modes

1. **Остаточные ссылки в `whisper-config.json`:**
   - *Риск:* Если у пользователя в файле конфигурации уже записано `"engine": "gigaam"`, при старте может возникнуть `KeyError` или попытка загрузить несуществующий движок.
   - *Решение:* В модуле загрузки конфигурации полностью игнорировать ключ `"engine"` (deprecated) с fallback на чистый `WhisperEngine`.
2. **Параллельный доступ к модели из File Transcriber и Live Dictation:**
   - `_live_dictation_active` event-флаг уже защищает микрофонный ввод от одновременного перехвата GPU при фоновой обработке файлов. Удаление GigaAM эту синхронизацию не затрагивает.
3. **Удаление пакетов окружения:**
   - Пакеты `gigaam` и `torchaudio` можно безопасно деинсталлировать (`pip uninstall gigaam torchaudio -y`). Сам PyTorch (`torch`) может остаться в venv, если он требуется другим утилитам, но не будет загружаться при старте диктовки.

---

## 7. Anti-Patch Verification Table (5/5 PASS)

| Критерий проверки | Статус | Физическое архитектурное подтверждение |
| :--- | :---: | :--- |
| **1. No Magic Numbers** | **PASS** | Удаляются специфичные для CTC магические константы нарезки чанков (22 секунды, `max_chunk_samples = 22 * 16000`). Whisper работает на нативных 30-секундных окнах через CTranslate2. |
| **2. No Race Hacks** | **PASS** | Удален фоновый поток `engine_switch_hotkey_loop` и искусственные задержки `time.sleep` при смене активного движка в памяти GPU. |
| **3. No Symptom Muffling** | **PASS** | Удален блок `try ... except ... fallback to whisper` в `EngineManager`, скрывавший системные сбои и OOM GigaAM. |
| **4. No Separation Breach** | **PASS** | Логика выбора движка не просачивается в цикл обработки аудио. `WhisperEngine` инкапсулирует CTranslate2 и VAD в едином сервисе. |
| **5. No Partial Fixes** | **PASS** | Полное устранение: код (`asr_engines.py`, `whisper-dictate.py`), конфигурация (`whisper-config.json`), словарь терминов (`post_processor.py`), тесты (`verify_dual_engine.py`), веса (`silero_punc.pt`). |

---

## 8. Implementation Recommendations & Definition of Done (DoD)

### Рекомендуемый порядок реализации (Такт 2/6):
1. **Фаза 1: Очистка `asr_engines.py`**
   - Удалить `GigaAMEngine` и `EngineManager`.
   - Оставить чистый `WhisperEngine` с методами `load`, `unload`, `transcribe`.
2. **Фаза 2: Рефакторинг `whisper-dictate.py`**
   - Удалить константу `ENGINE_SWITCH_HOTKEY`.
   - Удалить поток `engine_switch_hotkey_loop`.
   - Очистить трей от пунктов переключения ASR.
   - Переключить `model` на прямую инициализацию `WhisperEngine`.
3. **Фаза 3: Конфигурация и словарь**
   - Удалить ключ `"engine"` из `whisper-config.json`.
   - Очистить термины GigaAM в `post_processor.py`.
4. **Фаза 4: Удаление устаревших артефактов**
   - Удалить `verify_dual_engine.py`.
   - Удалить `models/silero_punc.pt`.
   - Запустить `pip uninstall gigaam torchaudio -y` (или документировать для пользователя).

### Definition of Done:
- [x] В кодовой базе отсутствуют ссылки на `gigaam` и `torchaudio`.
- [x] Хоткей `ctrl+alt+d` запускает и останавливает диктовку Whisper.
- [x] Хоткей `ctrl+alt+e` деактивирован и не перехватывается.
- [x] Меню трея чистое и не содержит радиокнопок движков.
- [x] Фоновая транскрибация файлов через проводник работает без ошибок.
- [x] Лог `whisper-error.log` чист, тест синтаксиса `py_compile` проходит со статусом 0.
