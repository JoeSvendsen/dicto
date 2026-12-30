# Тикет 05 (S5): Постобработка, исправление mojibake и SLM (`dicto/postprocess/`)
**Статус:** `pending`
**Требования:** `REQ-1`, `REQ-3`

## Цель
Перенести постобработку в `dicto/postprocess/`, перенести `DummyPostProcessorBackend` в `tests/fakes.py`, починить UTF-8 mojibake (пунктуация, галлюцинации, капитализация кириллицы), вынести словари в конфиг, очистить промпты от личных терминов, поддержать `mode="rules_only" | "slm"`, исправить `float("inf")` VRAM и `n_gpu_layers`, починить скачивание `0.5b` при откате (без `local_dir_use_symlinks`), убрать потолок `min(4, ...)` для `n_threads`. Корневой `post_processor.py` превратить в stateless re-export шим до S8.

## Целевые файлы
- `dicto/postprocess/__init__.py`, `rules.py`, `prompts.py`, `llm.py`, `processor.py`
- `post_processor.py` (stateless re-export шим)
- `tests/fakes.py` (`DummyPostProcessorBackend`)
- Миграция `tests/test_smart_post_processor.py`, `tests/test_post_processor_latency.py`

## TDD-сценарии
- Чистая русская пунктуация («запятая», «точка», «вопросительный знак»), удаление галлюцинации («редактор субтитров»), капитализация кириллицы («привет. как дела» → «Привет. Как дела»)
- Пропуск битого пользовательского regex с логированием
- Режим `rules_only` выполняет правила с 0 вызовами LLM
- На CPU-only `initialize()` вызывает `backend.load(..., n_gpu_layers=0)` (без бага `float("inf")`)
- Откат `1.5b → 0.5b` скачивает именно `qwen2.5-0.5b-instruct-q4_k_m.gguf` без `local_dir_use_symlinks`
- `n_threads=None` при >8 ядрах не упирается в потолок `4`

## Проверка
`.\venv\Scripts\python.exe -m pytest -q`
