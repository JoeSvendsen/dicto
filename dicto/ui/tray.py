"""Меню системного трея Dicto (только TinyASR и Whisper large-v3-turbo)."""

from __future__ import annotations

from typing import Callable, Optional

from PIL import Image, ImageDraw

from dicto.constants import ALLOWED_WHISPER_MODELS, APP_NAME, SUPPORTED_ENGINES

ENGINE_LABELS = {
    "tinyasr": "TinyASR (CPU, быстрый)",
    "whisper": f"Whisper ({ALLOWED_WHISPER_MODELS[0]})",
}


def available_engine_items() -> list[tuple[str, str]]:
    """Возвращает единственный разрешённый список ASR-движков для трея и дашборда."""
    return [(eng, ENGINE_LABELS[eng]) for eng in SUPPORTED_ENGINES]


def create_status_icon(color_hex: str, size: int = 64) -> Image.Image:
    """Генерирует круглую статусную иконку трея."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad = max(2, size // 10)
    draw.ellipse((pad, pad, size - pad, size - pad), fill=color_hex)
    return img


def build_tray_menu(
    *,
    get_active_engine: Callable[[], Optional[str]],
    get_calm_mode: Callable[[], bool],
    on_select_engine: Callable[[str], None],
    on_toggle_calm: Callable[[], None],
    on_open_dashboard: Callable[[], None],
    on_open_logs: Callable[[], None],
    on_restart: Callable[[], None],
    on_quit: Callable[[], None],
):
    """Формирует меню pystray с синхронным выбором ASR-движка."""
    import pystray

    def _make_select_action(engine_id: str) -> Callable:
        def _action(_icon, _item) -> None:
            on_select_engine(engine_id)
        return _action

    def _make_checked(engine_id: str) -> Callable:
        def _checked(_item) -> bool:
            return get_active_engine() == engine_id
        return _checked

    engine_items = [
        pystray.MenuItem(
            label,
            _make_select_action(eng_id),
            checked=_make_checked(eng_id),
            radio=True,
        )
        for eng_id, label in available_engine_items()
    ]

    return pystray.Menu(
        pystray.MenuItem(f"{APP_NAME} — Панель", lambda _icon, _item: on_open_dashboard(), default=True),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Движок ASR", pystray.Menu(*engine_items)),
        pystray.MenuItem(
            "Спокойный режим (Calm Mode)",
            lambda _icon, _item: on_toggle_calm(),
            checked=lambda _item: bool(get_calm_mode()),
        ),
        pystray.MenuItem("Открыть журнал", lambda _icon, _item: on_open_logs()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Перезапустить", lambda _icon, _item: on_restart()),
        pystray.MenuItem("Выход", lambda _icon, _item: on_quit()),
    )
