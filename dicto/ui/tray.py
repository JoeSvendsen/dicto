"""Меню системного трея Dicto (только TinyASR и Whisper large-v3-turbo)."""

from __future__ import annotations

from typing import Any, Callable, Optional

from PIL import Image, ImageDraw

from dicto.constants import ALLOWED_WHISPER_MODELS, APP_NAME, SUPPORTED_ENGINES
from dicto.i18n import t

ENGINE_LABELS = {
    "tinyasr": "TinyASR (CPU, быстрый)",
    "whisper": f"Whisper ({ALLOWED_WHISPER_MODELS[0]})",
}


def available_engine_items(lang: Optional[str] = None) -> list[tuple[str, str]]:
    """Возвращает единственный разрешённый список ASR-движков для трея и дашборда."""
    if lang is None:
        return [(eng, ENGINE_LABELS[eng]) for eng in SUPPORTED_ENGINES]
    return [
        ("tinyasr", t("engine_tinyasr_label", lang)),
        ("whisper", t("engine_whisper_label", lang)),
    ]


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
    lang: str = "ru",
    get_llm_info: Optional[Callable[[], dict[str, Any]]] = None,
    get_configured_cloud_providers: Optional[Callable[[], list[tuple[str, str]]]] = None,
    on_select_llm_preset: Optional[Callable[[str, str], None]] = None,
    on_open_llm_settings: Optional[Callable[[], None]] = None,
):
    """Формирует меню pystray с выбором ASR-движка и модели ИИ."""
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
        for eng_id, label in available_engine_items(lang=lang)
    ]

    menu_items: list[Any] = [
        pystray.MenuItem(t("tray_panel", lang), lambda _icon, _item: on_open_dashboard(), default=True),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(t("tray_asr_menu", lang), pystray.Menu(*engine_items)),
    ]

    if on_select_llm_preset is not None or on_open_llm_settings is not None:
        llm_items: list[Any] = []

        if on_select_llm_preset is not None:
            def _make_llm_action(mode: str, target: str) -> Callable:
                def _act(_icon, _item) -> None:
                    on_select_llm_preset(mode, target)
                return _act

            def _make_llm_checked(mode: str, target: str) -> Callable:
                def _chk(_item) -> bool:
                    info = get_llm_info() if get_llm_info is not None else {}
                    cur_mode = str(info.get("mode", "rules_only"))
                    if mode == "rules_only":
                        return cur_mode == "rules_only" or not bool(info.get("enabled", False))
                    if mode == "slm":
                        return cur_mode == "slm" and str(info.get("model", "")).lower() == target.lower()
                    if mode == "cloud":
                        return cur_mode == "cloud" and str(info.get("provider", "")).lower() == target.lower()
                    return False
                return _chk

            llm_items.append(
                pystray.MenuItem(
                    t("tray_llm_rules_only", lang),
                    _make_llm_action("rules_only", ""),
                    checked=_make_llm_checked("rules_only", ""),
                    radio=True,
                )
            )
            llm_items.append(
                pystray.MenuItem(
                    "Qwen 2.5-1.5B (Local)",
                    _make_llm_action("slm", "qwen2.5-1.5b"),
                    checked=_make_llm_checked("slm", "qwen2.5-1.5b"),
                    radio=True,
                )
            )
            llm_items.append(
                pystray.MenuItem(
                    "Qwen 2.5-0.5B (Local)",
                    _make_llm_action("slm", "qwen2.5-0.5b"),
                    checked=_make_llm_checked("slm", "qwen2.5-0.5b"),
                    radio=True,
                )
            )

            cloud_list = get_configured_cloud_providers() if get_configured_cloud_providers is not None else []
            if cloud_list:
                llm_items.append(pystray.Menu.SEPARATOR)
                for pid, plabel in cloud_list:
                    llm_items.append(
                        pystray.MenuItem(
                            plabel,
                            _make_llm_action("cloud", pid),
                            checked=_make_llm_checked("cloud", pid),
                            radio=True,
                        )
                    )

        if on_open_llm_settings is not None:
            if llm_items:
                llm_items.append(pystray.Menu.SEPARATOR)
            llm_items.append(
                pystray.MenuItem(
                    t("tray_llm_settings", lang),
                    lambda _icon, _item: on_open_llm_settings(),
                )
            )

        menu_items.append(pystray.MenuItem(t("tray_llm_menu", lang), pystray.Menu(*llm_items)))

    menu_items.extend(
        [
            pystray.MenuItem(
                t("tray_calm_mode", lang),
                lambda _icon, _item: on_toggle_calm(),
                checked=lambda _item: bool(get_calm_mode()),
            ),
            pystray.MenuItem(t("tray_open_logs", lang), lambda _icon, _item: on_open_logs()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(t("tray_restart", lang), lambda _icon, _item: on_restart()),
            pystray.MenuItem(t("tray_quit", lang), lambda _icon, _item: on_quit()),
        ]
    )

    return pystray.Menu(*menu_items)
