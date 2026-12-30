"""Быстрый оптический рендерер Liquid Glass с LUT-кэшем для живого обновления в реальном времени."""

from __future__ import annotations

from functools import lru_cache
import logging
from typing import Any, Optional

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


@lru_cache(maxsize=8)
def _get_glass_lut(
    width: int,
    height: int,
    radius: int,
    rim_width: float,
    refraction_px: float,
    chroma_px: float,
    tint_rgb: tuple[int, int, int],
    tint_alpha: float,
) -> dict[str, Any]:
    """Предрасчитывает геометрию SDF, карту преломления (LUT), блики и маску скругления."""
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
    sdf = outside_dist + inside_dist - rad

    dist_in = np.maximum(-sdf, 0.0)
    rim_mask = np.clip(1.0 - dist_in / max(1.0, rim_width), 0.0, 1.0)
    rim_curve = rim_mask * rim_mask

    in_corner = (qx > 0.0) & (qy > 0.0)
    corner_len = np.maximum(outside_dist, 1e-4)
    grad_x = np.where(in_corner, np.sign(px) * out_x / corner_len, np.where(qx >= qy, np.sign(px), 0.0))
    grad_y = np.where(in_corner, np.sign(py) * out_y / corner_len, np.where(qy > qx, np.sign(py), 0.0))

    disp = refraction_px * rim_curve
    base_x = xx - grad_x * disp
    base_y = yy - grad_y * disp

    ch = chroma_px * rim_curve * rim_mask
    rx = np.clip(np.rint(base_x - grad_x * ch), 0, width - 1).astype(np.int32)
    ry = np.clip(np.rint(base_y - grad_y * ch), 0, height - 1).astype(np.int32)
    gx = np.clip(np.rint(base_x), 0, width - 1).astype(np.int32)
    gy = np.clip(np.rint(base_y), 0, height - 1).astype(np.int32)
    bx_i = np.clip(np.rint(base_x + grad_x * ch), 0, width - 1).astype(np.int32)
    by_i = np.clip(np.rint(base_y + grad_y * ch), 0, height - 1).astype(np.int32)

    edge_mix = (rim_curve * 0.72).astype(np.float32)
    local_tint_alpha = np.clip(tint_alpha - 0.14 * rim_curve, 0.25, 0.85).astype(np.float32)
    inv_tint = (1.0 - local_tint_alpha)[..., None]

    # Предрасчитываем суммарный аддитивный слой (тонировка + верхний блик + specular rim + inner glow)
    tint_arr = np.array(tint_rgb, dtype=np.float32)[None, None, :]
    add_layer = tint_arr * local_tint_alpha[..., None]

    top_sheen = np.clip(1.0 - (yy / max(1.0, height * 0.35)), 0.0, 1.0) ** 2.2
    add_layer += top_sheen[..., None] * np.array([22.0, 28.0, 40.0], dtype=np.float32)

    border_band = np.exp(-((dist_in - 1.1) ** 2) / 2.2)
    light_dot = np.clip(-(grad_x * 0.65 + grad_y * 0.76), 0.0, 1.0)
    bottom_ref = np.clip(grad_x * 0.45 + grad_y * 0.89, 0.0, 1.0)

    specular = border_band * (0.22 + 0.78 * (light_dot ** 1.4))
    cyan_glow = border_band * (0.35 * light_dot + 0.15)
    bottom_rim = border_band * 0.28 * (bottom_ref ** 1.6)

    add_layer[..., 0] += specular * 155.0 + bottom_rim * 80.0
    add_layer[..., 1] += specular * 175.0 + cyan_glow * 70.0 + bottom_rim * 95.0
    add_layer[..., 2] += specular * 205.0 + cyan_glow * 115.0 + bottom_rim * 125.0

    inner_glow = np.exp(-((dist_in - 5.0) ** 2) / 28.0) * 0.14
    add_layer += inner_glow[..., None] * np.array([120.0, 175.0, 220.0], dtype=np.float32)

    return {
        "rx": rx,
        "ry": ry,
        "gx": gx,
        "gy": gy,
        "bx": bx_i,
        "by": by_i,
        "edge_mix": edge_mix,
        "inv_tint": inv_tint,
        "add_layer": add_layer.astype(np.float32),
        "inside_mask": (sdf <= 0.0),
    }


def build_cards_overlay(
    width: int,
    height: int,
    card_specs: list[tuple[tuple[int, int, int, int], int, tuple[int, int, int, int], tuple[int, int, int, int]]],
) -> tuple[np.ndarray, np.ndarray]:
    """Предрендерит все стеклянные карточки панели в один RGBA-слой (rgb, alpha) для быстрого блендинга."""
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for box, rad, fill_rgba, out_rgba in card_specs:
        draw.rounded_rectangle(box, radius=rad, fill=fill_rgba, outline=out_rgba, width=1)
    arr = np.asarray(overlay, dtype=np.float32)
    alpha = (arr[..., 3:4] / 255.0).astype(np.float32)
    rgb = arr[..., :3].astype(np.float32)
    return rgb, alpha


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
    cards_overlay: Optional[tuple[np.ndarray, np.ndarray]] = None,
) -> Image.Image:
    """Рендерит панель с оптическим Liquid Glass (размытие, преломление, хроматика, блики)."""
    src = bg_image.convert("RGB") if bg_image is not None else make_fallback_backdrop(width, height)
    if src.size != (width, height):
        src = src.resize((width, height), Image.Resampling.BILINEAR)

    # Быстрое размытие на половинном разрешении для плавного 10 FPS (визуально идентично полному)
    half_w = max(1, width // 2)
    half_h = max(1, height // 2)
    small = src.resize((half_w, half_h), Image.Resampling.BILINEAR)
    blur_center = np.asarray(
        small.filter(ImageFilter.GaussianBlur(radius=blur_radius * 0.5)).resize((width, height), Image.Resampling.BILINEAR),
        dtype=np.float32,
    )
    blur_edge = np.asarray(
        small.filter(ImageFilter.GaussianBlur(radius=max(1.2, blur_radius * 0.18))).resize((width, height), Image.Resampling.BILINEAR),
        dtype=np.float32,
    )

    lut = _get_glass_lut(width, height, radius, rim_width, refraction_px, chroma_px, tint_rgb, tint_alpha)
    em = lut["edge_mix"]
    inv_em = 1.0 - em

    refracted = np.empty_like(blur_center)
    refracted[..., 0] = blur_edge[lut["ry"], lut["rx"], 0] * em + blur_center[lut["ry"], lut["rx"], 0] * inv_em
    refracted[..., 1] = blur_edge[lut["gy"], lut["gx"], 1] * em + blur_center[lut["gy"], lut["gx"], 1] * inv_em
    refracted[..., 2] = blur_edge[lut["by"], lut["bx"], 2] * em + blur_center[lut["by"], lut["bx"], 2] * inv_em

    glass = refracted * lut["inv_tint"] + lut["add_layer"]

    if cards_overlay is not None:
        c_rgb, c_alpha = cards_overlay
        glass = glass * (1.0 - c_alpha) + c_rgb * c_alpha

    glass_u8 = np.clip(glass, 0, 255).astype(np.uint8)
    inside_mask = lut["inside_mask"]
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
