# Тикет 10 (S10): Двуязычная документация, `CLAUDE.md` и финальный аудит
**Статус:** `pending`
**Требования:** `REQ-5`

## Цель
Подготовить открытую документацию `README.md` (EN) и `README.ru.md` (RU), обновить `CLAUDE.md` под новую архитектуру `dicto/` и провести финальную сквозную верификацию перед Тактом 7.

## Целевые файлы
- `README.md` (EN)
- `README.ru.md` (RU)
- `CLAUDE.md` (обновить команды и пути)

## Содержание README
- Обзор 4 режимов, таблица `Lite vs Full` (включая CPU-only `Full`)
- Быстрый старт (`install.bat → start_dicto.bat`)
- Горячие клавиши и кастомизация `config.json` (словарь, regex, `n_threads`, `--data-dir`)
- Поставка/сборка `tinyasr.dll` и проверка SHA-256, инструкция публикации GitHub Release
- Устранение неполадок, лицензия MIT и благодарности (Daniel Gächter, TinyASR, faster-whisper, Qwen)

## Финальные проверки
- `.\venv\Scripts\python.exe -m pytest -q`
- `.\venv\Scripts\python.exe -m dicto --check`
- Точный grep-контроль отсутствия `small`/`base` моделей, личных токенов, mojibake, 6 шимов и Win32-утечек
- `git status --porcelain`
