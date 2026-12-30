"""Подсистема пользовательского интерфейса Dicto."""

from dicto.ui.dashboard import DashboardWindow
from dicto.ui.floating_card import FloatingCardWindow, apply_liquid_glass_style, calculate_card_coordinates
from dicto.ui.overlay import RecordingOverlay
from dicto.ui.tray import available_engine_items, build_tray_menu, create_status_icon

__all__ = [
    "DashboardWindow",
    "FloatingCardWindow",
    "RecordingOverlay",
    "apply_liquid_glass_style",
    "available_engine_items",
    "build_tray_menu",
    "calculate_card_coordinates",
    "create_status_icon",
]
