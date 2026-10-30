# PromptMaster Synthesis: Такт 5A / 6A — Промпт TDD-реализации транскрибации файлов из Проводника

## Якорь 1: 5 Сценариев исполнения TDD (5 Implementation Strategies)

1. **Сценарий 1 (Прямая правка файлов без тестов):**
   * Категорически запрещено стандартом TSP. Риск внесения регрессий в основной диктовщик и тихих багов сокетов.

2. **Сценарий 2 (Интеграционные тесты со скачиванием и реальным запуском моделей на GPU):**
   * Непригодно для юнит-тестов: тест должен выполняться быстро и детерминированно, без зависимости от доступности VRAM и видеокарты.

3. **Сценарий 3 (Ahead-of-Time TDD с моками ASR генератора сегментов):**
   * Создание тестов `test_file_transcriber.py`, `test_ipc_server.py`, `test_registry.py` на базе стандартных моков Python.
   * Тестирование инкрементального сброса `.flush()`, таймкодов, маркеров прерывания, сокетов с `SO_EXCLUSIVEADDRUSE` и ключей реестра. Мгновенное выполнение (< 2 сек).

4. **Сценарий 4 (Монолитное внедрение кода в whisper-dictate.py):**
   * Грубо нарушает SRP и замечание D-06. Файл диктовщика и так перегружен.

5. **Сценарий 5 (Канонический модульный Ahead-of-Time TDD):**
   * 1. Создание тестов (Red Phase).
   * 2. Создание изолированных модулей `file_transcriber.py`, `ipc_server.py`, `register_context_menu.py` (Green Phase).
   * 3. Модернизация диспетчера `whisper-transcribe.py`.
   * 4. Хирургическая интеграция в `whisper-dictate.py` (только импорт, старт/стоп сервера и флаг `_live_dictation_active`).
   * 5. Прогон всех тестов до 100% PASS.

---

## Якорь 2: Выбор победителя (Winner Selection)

**Победитель:** **Сценарий 5 в комбинации со Сценарием 3 (Ahead-of-Time TDD)**.
Обоснование: Обеспечивает абсолютную архитектурную чистоту, полную изоляцию модулей, нулевую регрессию диктовщика и 100% верификацию всех требований плана.

---

## Якорь 3: Производственный XML Mega-Prompt для TDD Implementer

```xml
<role>
Ты — ведущий инженер реализации (Senior Staff Implementation Engineer). Твоя задача — реализовать функционал транскрибации файлов из Проводника Windows в проекте C:\Projects\whisper-type строго по усиленному плану docs/plans/explorer-file-transcription-plan.md, соблюдая канон Ahead-of-Time TDD и добившись 100% зеленых тестов.
Модель: Flash.
</role>

<context>
Целевой репозиторий: C:\Projects\whisper-type.
Усиленный план: C:\Projects\whisper-type\docs\plans\explorer-file-transcription-plan.md (статус Hardened, дефекты D-01..D-06 закрыты).
Текущее окружение: Python 3.10 / C:\Projects\whisper-type\venv.
</context>

<key_tasks>
1. ШАГ 1 (TDD Red Phase): Создать тесты в tests/:
   - tests/test_file_transcriber.py (форматирование HH:MM:SS, запись .txt и .md с flush, реакция на cancel_event).
   - tests/test_ipc_server.py (сокет с SO_EXCLUSIVEADDRUSE под Windows, таймаут 2.0с, лимит 64КБ, очередь FIFO, останов stop()).
   - tests/test_registry.py (экранирование кавычек командной строки f'"{pythonw}" "{script}" "%1"', параметр MultiSelectModel="Single", список 12 расширений).
2. ШАГ 2 (TDD Green Phase — Доменные модули):
   - Создать file_transcriber.py (функция format_timestamp, функция transcribe_file с потоковым flush, таймкодами [HH:MM:SS], поддержкой cancel_event и live_event).
   - Создать ipc_server.py (класс FileTranscriptionServer, порт 127.0.0.1:48123, SO_EXCLUSIVEADDRUSE, воркер с кооперативной уступкой GPU для _live_dictation_active).
   - Создать register_context_menu.py (функции register_menu и unregister_menu в HKCU\Software\Classes\SystemFileAssociations для 12 типов медиа).
   - Обновить whisper-transcribe.py (проверка WhisperDiktiertool_Mutex через OpenMutexW, ожидание сокета до 12с, fallback с WhisperStandalone_Mutex, обработка ошибок через MessageBoxW).
3. ШАГ 3 (Верификация тестов):
   - Запустить pytest tests/ и добиться 100% PASS.
4. ШАГ 4 (Хирургическая интеграция в whisper-dictate.py):
   - Внедрить примитивы синхронизации _model_lock = threading.Lock() и _live_dictation_active = threading.Event().
   - Обернуть вызов транскрибации диктовки: при нажатии _live_dictation_active.set(), захват _model_lock, при отпускании _live_dictation_active.clear().
   - Запустить ipc_server.start_server(...) перед циклом трея.
   - Вызвать ipc_server.stop_server() в обработчиках on_quit и on_restart.
5. ШАГ 5 (Контрольная регистрация и проверка):
   - Запустить python register_context_menu.py --register.
   - Проверить git status.
</key_tasks>
```

---

## Якорь 4: Оценочная рубрика 50/50 (Rubric 50/50)

* **Критерий 1: Надежность кода и TDD-канон (50%):**
  - Все тесты запускаются быстро и без падений, 100% PASS.
  - Никаких гонок потоков и утечек сокетов.
* **Критерий 2: Хирургическая точность (50%):**
  - Минимальные правки в `whisper-dictate.py` с сохранением форматирования.
  - Полная обратимость изменений в реестре Windows.
