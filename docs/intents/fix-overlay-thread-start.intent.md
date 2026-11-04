# Замысел TSP-Light: Исправление вызова thread.start() в RecordingOverlay

**Статус:** Согласован (TSP-Light Protocol)  
**Дата:** 04.11.2026  
**Модуль / Проект:** `whisper-type` (`whisper-dictate.py`)  

---

## 1. Описание дефекта и первопричина
В логе `whisper-error.log` зафиксирован сбой:
`NameError: name 'thread' is not defined in set_theme_color (whisper-dictate.py:817)`
При добавлении метода `set_theme_color()` в класс `RecordingOverlay` вызов `thread.start()` ошибочно оказался внутри `set_theme_color()` вместо метода `start()`. В результате:
1. Поток окна оверлея `self._run` не стартовал;
2. Обращение к `overlay.set_theme_color()` падало с `NameError`.

---

## 2. Хирургическое решение
1. В методе `start(self)` класса `RecordingOverlay` восстановить `thread.start()`.
2. В методе `set_theme_color(self, color_hex)` убрать висящий `thread.start()` и сделать применение цвета потокобезопасным через `self.root.after(0, ...)`.

---

## 3. План верификации
1. Прогон тестового сьюта (все 62 теста);
2. Проверка статуса Git;
3. Локальный коммит (строго без `git push`).
