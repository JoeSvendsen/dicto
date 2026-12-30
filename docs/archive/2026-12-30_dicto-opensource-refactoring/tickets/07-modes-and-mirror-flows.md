# Тикет 07 (S7): Единые рабочие режимы и паритет Mirror-Flows (`dicto/modes/`)
**Статус:** `pending`
**Требования:** `REQ-1`, `REQ-2`, `REQ-3`

## Цель
Собрать `DICTATION`, `VOICE_EDIT` и `AI_LOOKUP` поверх единого `dicto/modes/common.py`: атомарный `try_begin_mode` / `finish_mode`, общий clipboard/focus слой через `PlatformAdapter`, сохранение/восстановление буфера обмена в `AI_LOOKUP` (включая не-текстовые форматы), проверка `enabled && is_ready` в `VOICE_EDIT` и `AI_LOOKUP` с вежливым предупреждением в `rules_only`.

## Целевые файлы
- `dicto/modes/__init__.py`, `common.py`, `dictation.py`, `voice_edit.py`, `ai_lookup.py`
- Миграция `tests/test_ai_lookup.py`, `tests/test_voice_edit.py`, `tests/test_engine_config_and_fallback.py`, `tests/test_engine_switching.py`

## TDD-сценарии
- Одновременный запуск `DICTATION` и `VOICE_EDIT` отклоняется
- `DICTATION` использует `platform.clipboard_*`, `paste_into_window`, `attach_thread_input_and_focus`
- `AI_LOOKUP` сохраняет и восстанавливает текстовый и не-текстовый буфер обмена при успехе, отмене и ошибке
- `VOICE_EDIT` и `AI_LOOKUP` при отключённой/неготовой SLM играют `SoundCue.WARNING`, уведомляют и возвращают режим в `IDLE` с сохранённым буфером

## Проверка
`.\venv\Scripts\python.exe -m pytest -q`
