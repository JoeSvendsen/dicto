"""Оптический рендерер Liquid Glass (размытие, линзовое преломление по краям, хроматическая аберрация, блики)."""

from __future__ import annotations

import logging
from typing import Optional

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

logger = logging.getLogger("dicto.ui.liquid_glass")


def capture_screen_region(x: int, y: int, width: int, height: int) -> Optional[Image.Image]:
    """Захватывает область экрана строго под окном для просчёта преломления стекла."""
    if width <= 0 or height <= 0:
        return None
    try:
        from PIL import ImageGrab

        bbox = (int(x), int(y), int(x + width), int(y + height))
        shot = ImageGrab.grab(bbox=bbox, all_screens=True)
        if shot.size != (width, height):
            shot = shot.resize((width, height), Image.Resampling.BILINEAR)
        return shot.convert("RGB")
    except Exception as exc:
        logger.debug("capture_screen_region fallback: %s", exc)
        return None


def make_fallback_backdrop(width: int, height: int) -> Image.Image:
    """Мягкий градиентный фон-заглушка для headless/тестовых сред."""
    yy = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, width, dtype=np.float32)[None, :]
    r = (18 + 26 * (1.0 - yy) + 12 * xx).clip(0, 255).astype(np.uint8)
    g = (22 + 34 * (1.0 - yy) + 22 * (1.0 - xx)).clip(0, 255).astype(np.uint8)
    b = (42 + 48 * (1.0 - yy) + 30 * xx).clip(0, 255).astype(np.uint8)
    arr = np.stack([r, g, b], axis=-1)
    return Image.fromarray(arr, mode="RGB")


def render_liquid_glass_panel(
    bg_image: Optional[Image.Image],
    width: int,
    height: int,
    *,
    radius: int = 20,
    blur_radius: float = 15.0,
    rim_width: float = 26.0,
    refraction_px: float = 14.0,
    chroma_px: float = 2.5,
    tint_rgb: tuple[int, int, int] = (12, 16, 30),
    tint_alpha: float = 0.56,
    outer_bg_rgb: tuple[int, int, int] = (1, 1, 1),
) -> Image.Image:
    """Рендерит панель с настоящим оптическим Liquid Glass:

    - Глубокое матовое размытие фона;
    - Линзовое преломление (refraction) вдоль скруглённых граней и углов;
    - Лёгкая хроматическая аберрация на сгибе стекла (RGB-сдвиг);
    - Зеркальный блик (specular highlight) по верхнему/левому краю и мягкий контур;
    - Закруглённые углы поверх key-цвета `outer_bg_rgb` для прозрачных углов в Tkinter.
    """
    src = bg_image.convert("RGB") if bg_image is not None else make_fallback_backdrop(width, height)
    if src.size != (width, height):
        src = src.resize((width, height), Image.Resampling.BILINEAR)

    # Два слоя размытия: глубокое для центра и более чёткое для выпуклого стеклянного края
    blur_center = np.asarray(src.filter(ImageFilter.GaussianBlur(radius=blur_radius)), dtype=np.float32)
    blur_edge = np.asarray(src.filter(ImageFilter.GaussianBlur(radius=max(2.0, blur_radius * 0.35))), dtype=np.float32)

    # Signed Distance Field (SDF) скруглённого прямоугольника
    hw = width * 0.5
    hh = height * 0.5
    rad = float(min(radius, hw - 1.0, hh - 1.0))
    bx = hw - rad
    by = hh - rad

    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    px = xx - hw + 0.5
    py = yy - hh + 0.5
    qx = np.abs(px) - bx
    qy = np.abs(py) - by

    out_x = np.maximum(qx, 0.0)
    out_y = np.maximum(qy, 0.0)
    outside_dist = np.sqrt(out_x * out_x + out_y * out_y)
    inside_dist = np.minimum(np.maximum(qx, qy), 0.0)
    sdf = outside_dist + inside_dist - rad  # < 0 внутри, 0 на границе, > 0 снаружи

    # Расстояние внутрь от края стекла (>= 0 внутри)
    dist_in = np.maximum(-sdf, 0.0)
    rim_mask = np.clip(1.0 - dist_in / max(1.0, rim_width), 0.0, 1.0)
    rim_curve = rim_mask * rim_mask  # выпуклая кривизна линзы

    # Нормаль к границе (направлена наружу от центра к ближайшему краю)
    grad_x = np.zeros_like(px)
    grad_y = np.zeros_like(py)
    in_corner = (qx > 0.0) & (qy > 0.0)
    corner_len = np.maximum(outside_dist, 1e-4)
    grad_x = np.where(in_corner, np.sign(px) * out_x / corner_len, np.where(qx >= qy, np.sign(px), 0.0))
    grad_y = np.where(in_corner, np.sign(py) * out_y / corner_len, np.where(qy > qx, np.sign(py), 0.0))

    # Преломление (смещение координат к центру вдоль нормали, с усилением к краю)
    disp = refraction_px * rim_curve
    base_x = xx - grad_x * disp
    base_y = yy - grad_y * disp

    # Хроматическая аберрация на самом сгибе стекла (R чуть сильнее, B чуть слабее)
    ch = chroma_px * rim_curve * rim_mask
    rx = np.clip(np.rint(base_x - grad_x * ch), 0, width - 1).astype(np.int32)
    ry = np.clip(np.rint(base_y - grad_y * ch), 0, height - 1).astype(np.int32)
    gx = np.clip(np.rint(base_x), 0, width - 1).astype(np.int32)
    gy = np.clip(np.rint(base_y), 0, height - 1).astype(np.int32)
    bx_i = np.clip(np.rint(base_x + grad_x * ch), 0, width - 1).astype(np.int32)
    by_i = np.clip(np.rint(base_y + grad_y * ch), 0, height - 1).astype(np.int32)

    # Смешиваем мягкий центр и более чёткое преломлённое стекло по краю
    edge_mix = (rim_curve * 0.72)[..., None]
    refracted = np.empty_like(blur_center)
    refracted[..., 0] = blur_edge[ry, rx, 0] * edge_mix[..., 0] + blur_center[ry, rx, 0] * (1.0 - edge_mix[..., 0])
    refracted[..., 1] = blur_edge[gy, gx, 1] * edge_mix[..., 0] + blur_center[gy, gx, 1] * (1.0 - edge_mix[..., 0])
    refracted[..., 2] = blur_edge[by_i, bx_i, 2] * edge_mix[..., 0] + blur_center[by_i, bx_i, 2] * (1.0 - edge_mix[..., 0])

    # Тёмная воздушная тонировка стекла (чуть прозрачнее на краю, плотнее в центре для читаемости текста)
    local_tint_alpha = np.clip(tint_alpha - 0.14 * rim_curve, 0.25, 0.85)[..., None]
    tint_arr = np.array(tint_rgb, dtype=np.float32)[None, None, :]
    glass = refracted * (1.0 - local_tint_alpha) + tint_arr * local_tint_alpha

    # Верхний внутренний световой градиент (эффект объёмной стеклянной пластины)
    top_sheen = np.clip(1.0 - (yy / max(1.0, height * 0.35)), 0.0, 1.0) ** 2.2
    glass += top_sheen[..., None] * np.array([22.0, 28.0, 40.0], dtype=np.float32)

    # Зеркальный блик (specular rim) по контуру 1.5–3 px
    border_band = np.exp(-((dist_in - 1.1) ** 2) / 2.2)
    # Свет падает сверху-слева: (-0.65, -0.76)
    light_dot = np.clip(-(grad_x * 0.65 + grad_y * 0.76), 0.0, 1.0)
    bottom_ref = np.clip(grad_x * 0.45 + grad_y * 0.89, 0.0, 1.0)

    specular = border_band * (0.22 + 0.78 * (light_dot ** 1.4))
    cyan_glow = border_band * (0.35 * light_dot + 0.15)
    bottom_rim = border_band * 0.28 * (bottom_ref ** 1.6)

    glass[..., 0] += specular * 155.0 + bottom_rim * 80.0
    glass[..., 1] += specular * 175.0 + cyan_glow * 70.0 + bottom_rim * 95.0
    glass[..., 2] += specular * 205.0 + cyan_glow * 115.0 + bottom_rim * 125.0

    # Внутреннее мягкое свечение у самого края линзы
    inner_glow = np.exp(-((dist_in - 5.0) ** 2) / 28.0) * 0.14
    glass += inner_glow[..., None] * np.array([120.0, 175.0, 220.0], dtype=np.float32)

    glass_u8 = np.clip(glass, 0, 255).astype(np.uint8)

    # Накладываем маску скруглённого прямоугольника поверх outer_bg_rgb
    inside_mask = sdf <= 0.0
    out_arr = np.empty_like(glass_u8)
    out_arr[..., 0] = np.where(inside_mask, glass_u8[..., 0], outer_bg_rgb[0])
    out_arr[..., 1] = np.where(inside_mask, glass_u8[..., 1], outer_bg_rgb[1])
    out_arr[..., 2] = np.where(inside_mask, glass_u8[..., 2], outer_bg_rgb[2])

    return Image.fromarray(out_arr, mode="RGB")


def draw_glass_card(
    base_img: Image.Image,
    box: tuple[int, int, int, int],
    *,
    radius: int = 10,
    fill_rgba: tuple[int, int, int, int] = (14, 18, 34, 118),
    outline_rgba: tuple[int, int, int, int] = (255, 255, 255, 34),
) -> Image.Image:
    """Накладывает полупрозрачную стеклянную подложку-карточку на фоновое изображение."""
    overlay = Image.new("RGBA", base_img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.rounded_rectangle(box, radius=radius, fill=fill_rgba, outline=outline_rgba, width=1)
    composed = Image.alpha_composite(base_img.convert("RGBA"), overlay)
    return composed.convert("RGB")
