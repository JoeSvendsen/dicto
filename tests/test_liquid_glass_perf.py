"""Тесты оптического качества, отсутствия переполнения и скорости GlassSessionRenderer."""

from __future__ import annotations

import statistics
import time

import numpy as np
from PIL import Image

from dicto.ui.liquid_glass import (
    build_cards_overlay,
    draw_glass_card,
    render_liquid_glass_panel,
)


def test_glass_session_renderer_optical_layers_and_no_uint16_overflow():
    from dicto.ui.liquid_glass import GlassSessionRenderer

    w, h = 240, 180
    cards = build_cards_overlay(
        w,
        h,
        [((20, 40, 220, 100), 10, (16, 48, 34, 150), (52, 211, 153, 180))],
    )
    renderer = GlassSessionRenderer(
        w,
        h,
        radius=20,
        blur_radius=15.0,
        rim_width=26.0,
        refraction_px=14.0,
        chroma_px=2.5,
        tint_rgb=(12, 16, 30),
        tint_alpha=0.55,
        outer_bg_rgb=(1, 1, 1),
        cards_overlay=cards,
    )

    # 1. Контрастный фон: проверяем маску, центр, преломление и хроматику на краю
    bg = np.zeros((h, w, 3), dtype=np.uint8)
    bg[:, : w // 2] = 245
    bg[:, w // 2 :] = 15
    img = renderer.render_frame(bg)
    assert img.size == (w, h)
    arr = np.asarray(img)

    # Скруглённый угол снаружи маски -> строго key color (1, 1, 1)
    assert tuple(arr[0, 0]) == (1, 1, 1)
    assert tuple(arr[0, w - 1]) == (1, 1, 1)
    assert tuple(arr[h - 1, 0]) == (1, 1, 1)
    assert tuple(arr[h - 1, w - 1]) == (1, 1, 1)

    # Левая половина внутри центра светлее правой половины
    assert float(arr[h // 2, 50].mean()) > float(arr[h // 2, w - 50].mean()) + 25.0

    # На верхнем ободке есть хроматический/спекулярный перепад между каналами (не серый)
    rim_pixel = arr[2, w // 2]
    assert int(rim_pixel[2]) > int(rim_pixel[0])

    # 2. Чисто белый фон (255, 255, 255): проверка отсутствия переполнения uint16
    white = np.full((h, w, 3), 255, dtype=np.uint8)
    white_img = renderer.render_frame(white)
    white_arr = np.asarray(white_img)
    assert tuple(white_arr[0, 0]) == (1, 1, 1)
    # Вне карточки (y=140) на белом фоне: 255*0.45 + 12*0.55 ~= 121 (нет uint16 overflow)
    assert int(white_arr[140, w // 2, 0]) > 105
    assert int(white_arr[140, w // 2, 2]) > 115
    # Внутри тёмной карточки (y=70): карточка реально наложена поверх стекла и темнее фона
    assert 45 <= int(white_arr[70, w // 2, 0]) <= 75
    assert int(white_arr[70, w // 2, 1]) > int(white_arr[70, w // 2, 0])


def test_glass_session_renderer_meets_60fps_budget_at_420x560():
    from dicto.ui.liquid_glass import GlassSessionRenderer

    w, h = 420, 560
    cards = build_cards_overlay(
        w,
        h,
        [
            ((18, 72, 402, 146), 11, (10, 15, 30, 112), (255, 255, 255, 38)),
            ((18, 410, 206, 438), 8, (16, 48, 34, 145), (52, 211, 153, 110)),
        ],
    )
    renderer = GlassSessionRenderer(
        w,
        h,
        radius=20,
        blur_radius=15.0,
        rim_width=26.0,
        refraction_px=14.0,
        chroma_px=2.5,
        tint_rgb=(12, 16, 30),
        tint_alpha=0.55,
        outer_bg_rgb=(1, 1, 1),
        cards_overlay=cards,
    )
    rng = np.random.default_rng(42)
    frame = rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8)

    # Прогрев LUT/кэша
    _ = renderer.render_frame(frame)

    times_ms: list[float] = []
    for _ in range(15):
        t0 = time.perf_counter()
        out = renderer.render_frame(frame)
        times_ms.append((time.perf_counter() - t0) * 1000.0)
        assert out.size == (w, h)

    median_ms = statistics.median(times_ms)
    assert median_ms <= 16.0, f"Медиана рендера 420x560 = {median_ms:.2f} мс (> 16.0 мс)"


def test_liquid_glass_backward_compatibility_and_tiny_sizes():
    # Fallback при bg_image=None
    img_none = render_liquid_glass_panel(None, 120, 90, radius=12, outer_bg_rgb=(1, 1, 1))
    assert img_none.size == (120, 90)
    assert img_none.getpixel((0, 0)) == (1, 1, 1)

    # Краевой мини-размер (3x3) не падает на downsample 1/4
    tiny = Image.new("RGB", (3, 3), (100, 120, 140))
    img_tiny = render_liquid_glass_panel(tiny, 3, 3, radius=1, outer_bg_rgb=(1, 1, 1))
    assert img_tiny.size == (3, 3)

    # draw_glass_card сохраняет сигнатуру
    card_img = draw_glass_card(img_none, (10, 10, 100, 50), radius=8)
    assert card_img.size == (120, 90)
