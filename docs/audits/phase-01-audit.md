# Диагностический аудит архитектуры whisper-type и готовности инференса MiniCPM-1B

**Дата:** 2026-10-20  
**Роль:** Solution Auditor (Такт 1B TSP)  
**Режим:** Strict READ-ONLY  
**Целевой проект:** `C:\Projects\whisper-type`  
**Оборудование:** NVIDIA GeForce RTX 3050 Laptop GPU (4096 MiB VRAM), драйвер CUDA 12.4  

---

## 1. Резюме аудита кодовой базы

Проект [whisper-dictate.py](file:///C:/Projects/whisper-type/whisper-dictate.py) представляет собой зрелый, высокооптимизированный фоновый инструмент голосовой диктовки для Windows (GUI в System Tray на `pystray`, оверлей на `tkinter`, глобальные хуки `keyboard`).

### Текущий пайплайн обработки аудио и текста:
1. **Захват звука:** `sounddevice.InputStream` (16 kHz, float32, моно, chunked).
2. **Маршрутизация ASR:** `EngineManager` в [asr_engines.py](file:///C:/Projects/whisper-type/asr_engines.py) поддерживает два движка:
   * **Whisper (`WhisperEngine`):** `faster-whisper` (`large-v3-turbo`, `int8_float16`), beam_size=1, VAD-фильтр.
   * **GigaAM (`GigaAMEngine`):** Sber `GigaAM v2_ctc` + локальный чекпоинт `Silero Punctuation` ([models/silero_punc.pt](file:///C:/Projects/whisper-type/models/silero_punc.pt)).
3. **Эвристическая постобработка:**
   * Регулярные выражения голосовых команд (`SPOKEN_PUNCTUATION`, строки 90–100 `whisper-dictate.py`).
   * Замена частых опечаток (`WORD_CORRECTIONS`, строки 103–110).
   * Удаление точки в коротких фразах (`remove_trailing_period`, строки 396–400).
4. **Вставка в целевое окно:** Сохранение буфера -> `pyperclip.copy(text)` -> Win32 `SetForegroundWindow` -> `keyboard.send("ctrl+v")` -> Восстановление буфера обмена.

### Проблематика текущего решения:
По логам реальной эксплуатации пользователя в `whisper-history.log` зафиксированы 4 критических дефекта связки GigaAM + Silero TE:
1. **Заикания и механические повторы:** «усилить усилить», «то то», «в в ну в».
2. **Ложные старты и речевые оговорки:** переформулирование мысли на полуслове без удаления брошенной фразы.
3. **Отсутствие вопросительных знаков:** Silero TE обучен преимущественно на повествовательном корпусе и почти всегда заменяет '?' на точку '.'.
4. **Фонетическая транслитерация IT-терминов кириллицей:** GigaAM CTC не знает латинских названий инструментов и команд («по иплайны» вместо «pipelines / пайплайны», «митинг энелист» вместо «Meeting Analyst», «тиэспи» вместо «TSP», «гит коммит» вместо «git commit»).

---

## 2. Точки встраивания в whisper-dictate.py и asr_engines.py

### 2.1. Исследование asr_engines.py
* В классе `GigaAMEngine` метод `transcribe` ([asr_engines.py#L184-L233](file:///C:/Projects/whisper-type/asr_engines.py#L184-L233)) выполняет:
  ```python
  # Чанкование и акустическое CTC-распознавание
  raw_text = self._transcribe_chunk(audio_data)  # Без знаков препинания, только строчные буквы
  
  # Первичная расстановка пунктуации Silero TE
  punctuated_text = self.apply_te(raw_text, lan="ru")
  
  # Применение контекстных функций (spoken punctuation, word corrections)
  text = apply_spoken(text)
  text = apply_words(text)
  text = remove_period(text)
  ```
* В классе `EngineManager` метод `transcribe_with_fallback` ([asr_engines.py#L285-L313](file:///C:/Projects/whisper-type/asr_engines.py#L285-L313)) обеспечивает отказоустойчивость: при любом падении GigaAM происходит выгрузка из VRAM и мгновенный перезапуск Whisper.

### 2.2. Точка перехвата (Interception Point)
Рекомендуется **двухуровневая архитектура с изолированным модулем** `SmartPostProcessor` (`post_processor.py`):
* **Точка перехвата:** [whisper-dictate.py#L1224](file:///C:/Projects/whisper-type/whisper-dictate.py#L1224) в функции `stop_recording_and_transcribe()`.
* **Листинг интеграции:**
  ```python
  # whisper-dictate.py, строка 1224
  text = engine_mgr.transcribe_with_fallback(
      audio, duration, context, log_fn=append_to_history, notify_fn=on_fallback_notify
  )
  t_transcribe = time.time() - t_start

  # === ВСТРАИВАНИЕ SMART POST-PROCESSOR ===
  if post_processor and post_processor.is_enabled and text:
      t_llm_start = time.time()
      try:
          processed_text = post_processor.process(text, raw_audio_duration=duration)
          if processed_text:
              t_llm = time.time() - t_llm_start
              append_to_history(f"[POST-PROC] {t_llm:.2f}s: '{text}' -> '{processed_text}'")
              text = processed_text
      except Exception as pp_err:
          append_to_history(f"[POST-PROC-ERROR] Fallback на сырой текст: {pp_err}")
  # ========================================
  ```
* **Преимущество:** Полная изоляция от ASR-движка. Если постобработка отключена, упала по таймауту или не смогла отработать — пользователь **гарантированно получает исходный текст** без задержек и сбоев буфера обмена (Zero Crash Principle).

---

## 3. Анализ окружения и готовности инференс-стека MiniCPM-1B

### 3.1. Инвентаризация venv (`C:\Projects\whisper-type\venv`)
* **Python:** 3.10.x / 3.13 (`C:\Python310\python.exe`)
* **PyTorch:** `2.6.0+cu124` (установлен, скомпилирован с CUDA 12.4, cuBLAS/cuDNN прилинкованы в `whisper-dictate.py` строки 26–37).
* **ONNX Runtime:** `1.27.0` (установлен).
* **Hugging Face Hub:** `huggingface_hub` (установлен).
* **HTTP Client:** `httpx` (установлен).
* **CTranslate2:** `ctranslate2` (установлен, обслуживает faster-whisper).
* **ОТСУТСТВУЮТ в окружении:**
  * `transformers` — **НЕ установлен**.
  * `llama_cpp` (`llama-cpp-python`) — **НЕ установлен**.
  * `bitsandbytes` — **НЕ установлен**.
  * `accelerate` — **НЕ установлен**.

### 3.2. Аудит модели MiniCPM-1B и лингвистическая специфика
* **HF Репозиторий:** `openbmb/MiniCPM-1B-sft-bf16` (~2.4 GB).
* **Архитектура:** 1.2 млрд параметров (Non-embedding ~1.0B).
* **Критический факт аудита:** Официальная модель `MiniCPM-1B` изначально оптимизировалась авторами (Tsinghua / ModelBest) под **китайский и английский языки**. Токенизатор и обучающая выборка содержат минимальное количество русскоязычного параллельного корпуса.
* **Рекомендация для Такт 2 (План):**
  Архитектуру `SmartPostProcessor` необходимо спроектировать **модельно-агностической** (Model-Agnostic Interface):
  1. Основной кандидат: `MiniCPM-1B` (GGUF Q4_K_M, ~750 МБ).
  2. Эталонный резервный кандидат с нативным глубоким знанием русского языка: `Qwen/Qwen2.5-0.5B-Instruct` (~350 МБ VRAM) или `Qwen/Qwen2.5-1.5B-Instruct` (~950 МБ VRAM в 4-bit).

---

## 4. Моделирование VRAM и задержек (Latency Budget)

### 4.1. Аппаратный баланс VRAM на RTX 3050 Laptop (4096 MiB)
```
+---------------------------------------------------------------+
| Всего VRAM: 4096 MiB                                          |
+---------------------------------------------------------------+
| [DWM + Windows Shell + IDE]:       ~900 MiB (базовый оверхед) |
| [GigaAM v2_ctc + Silero TE]:       ~850 MiB (активный ASR)    |
| [MiniCPM-1B Q4_K_M / INT4]:        ~800 MiB (LLM веса + KV)   |
+---------------------------------------------------------------+
| Занято суммарно:                  ~2550 MiB                   |
| СВОБОДНЫЙ БУФЕР БЕЗОПАСНОСТИ:     ~1546 MiB (37.7% резерв)    |
+---------------------------------------------------------------+
```

* **Опасность FP16:** В FP16 модель весит ~2.4 ГБ + активации = ~2.8 ГБ. Суммарно с GigaAM (850 МБ) и Windows (900 МБ) = **4550 MiB > 4096 MiB** $\rightarrow$ **ГАРАНТИРОВАННЫЙ CUDA OOM CRASH!**
* **Вердикт:** Запуск модели на GPU 4 ГБ допустим **СТРОГО в 4-битном квантовании (GGUF Q4_K_M или bitsandbytes 4-bit / GPTQ)**.

### 4.2. Latency Budget (Бюджет времени отклика)
* **Аудио-сегмент:** 30–60 секунд речи.
* **GigaAM v2_ctc:** 0.3–0.6 сек (показатель из логов whisper-history: до 180x реального времени).
* **Silero TE pre-pass:** ~0.05 сек.
* **MiniCPM-1B (INT4) инференс:**
  * Входной промпт: ~120 токенов (инструкция + текст).
  * Выходной текст: ~40–80 токенов.
  * Скорость генерации на RTX 3050: ~55–75 токенов/сек.
  * Время LLM-шага: **~350–550 мс**.
* **Итоговая общая задержка:** `~0.4s (ASR) + ~0.45s (LLM) = ~0.85s`.
* Вставка текста происходит менее чем за 1 секунду после отпускания хоткея.

---

## 5. Спецификация контракта SmartPostProcessor и системного промпта

### 5.1. Контракт интерфейса класса
```python
class SmartPostProcessor:
    def __init__(self, model_path: str, device: str = "cuda", enabled: bool = True):
        ...
    def load(self) -> None:
        """Ленивая загрузка весов LLM без блокировки старта приложения."""
        ...
    def process(self, raw_text: str, timeout_sec: float = 2.0) -> str:
        """Очистка сырого текста от оговорок, повторов и восстановление IT-терминов."""
        ...
```

### 5.2. Архитектура системного промпта (Zero-Slop, Strict Rewrite)
```text
Ты — специализированный модуль коррекции устной речи для программиста.
Твоя единственная задача — превратить черновой распознанный текст в чистый, грамотный русский текст.

ПРАВИЛА ТРАНСФОРМАЦИИ:
1. Удали заикания, повторы слов («усилить усилить» -> «усилить») и слова-паразиты («ну вот», «э-э»).
2. Устрани оговорки и ложные старты: если автор начал фразу, сбился и начал заново — оставь только финальную мысль.
3. Расставь смысловую пунктуацию: обязательно ставь знак вопроса '?', если во фразе есть вопрос или вопросительная интонация.
4. Восстанови общепринятые английские названия IT-терминов, инструментов и скиллов:
   - «по иплайны» / «пайплайны» -> «пайплайны / pipelines»
   - «митинг энелист» -> «Meeting Analyst»
   - «тиэспи» -> «TSP»
   - «гит коммит» / «комид» -> «git commit»
   - «пуш в ветку мэйн» -> «push в ветку main»
   - «джемини четыре аргон» -> «Gemini 4 Argon»
   - «интент эмди» -> «intent.md»

ЖЕСТКИЕ ОГРАНИЧЕНИЯ:
- ЗАПРЕЩЕНО добавлять вводные слова, вежливости и комментарии («Вот ваш текст:», «Конечно!», «Пожалуйста»).
- ЗАПРЕЩЕНО искажать смысл, выдумывать факты или сокращать суть сообщения.
- Выводи ТОЛЬКО очищенный текст без кавычек и тегов.
```

---

## 6. Карта рисков и предварительные рекомендации для Плана (Такт 2)

| № | Риск | Вероятность | Влияние | Стратегия предотвращения (Anti-Patch) |
|---|---|---|---|---|
| 1 | **CUDA OOM на 4GB VRAM** при параллельной работе GigaAM и LLM | Высокая | Критическое | Использовать строго 4-bit квантование (GGUF Q4_K_M). Выгружать KV-кэш после каждого вызова (`gc.collect()` + `empty_cache()`). |
| 2 | **Слабое качество русского языка в базовой MiniCPM-1B** | Средняя | Высокая | Реализовать поддержку загрузки как GGUF MiniCPM-1B, так и Qwen2.5-0.5B/1.5B через единый интерфейс без переписывания логики. |
| 3 | **Сложности сборки llama-cpp-python на Windows** | Средняя | Средняя | Использовать готовые предкомпилированные wheels под CUDA 12.4 (`jllllll/llama-cpp-python-cuBLAS-wheels`) либо fallback на HuggingFace Transformers + BitsAndBytes. |
| 4 | **Зависание или галлюцинация LLM (Timeout)** | Низкая | Высокая | Асинхронный таймаут 2.5 сек с моментальным возвратом сырого текста от Silero TE в буфер обмена. |
| 5 | **Задержка старта при первом вызове (Cold Start)** | Высокая | Средняя | Фоновый предпрогрев (Warm-up pass с пустым токеном) сразу после инициализации приложения в потоке `load_model()`. |
