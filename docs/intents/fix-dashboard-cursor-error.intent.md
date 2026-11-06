# Intent: Исправление ошибки bad cursor spec в Tkinter дашборда и плавающей карточки

- **ID:** `fix-dashboard-cursor-error`
- **Режим:** `TSP-Light`
- **Дата:** 2026-11-06

## 1. Проблема и первопричина
В коммитах `b115db6` и `0acef98` для зон Drag & Drop окна дашборда (`whisper-dictate.py`) и карточки AI Lookup (`floating_card.py`) был установлен курсор мыши `cursor="size_all"`.
В Tkinter на Windows имя `size_all` вызывает фатальное исключение `_tkinter.TclError: bad cursor spec "size_all"`.
В результате окно дашборда при клике по иконке в трее не открывалось, а поток падал.

## 2. Решение
- В `whisper-dictate.py` заменить все вхождения `cursor="size_all"` на стандартный четырехсторонний курсор перемещения `cursor="fleur"`.
- В `floating_card.py` заменить все вхождения `cursor="size_all"` на `cursor="fleur"`.
- Верифицировать корректную инициализацию интерфейса через pytest и прямой вызов создания окон.
