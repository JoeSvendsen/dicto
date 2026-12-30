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


@lru_cache(maxsize=8)
def _get_half_refract_lut(
    half_w: int,
    half_h: int,
    radius_half: float,
    rim_width_half: float,
    refraction_half: float,
    chroma_half: float,
) -> dict[str, Any]:
    """Предрасчитывает 1D-индексы и веса рефракции/хроматики только для пикселей ободка в 1/2-res."""
    lut = _get_glass_lut(
        half_w,
        half_h,
        max(1, int(round(radius_half))),
        max(1.0, rim_width_half),
        refraction_half,
        chroma_half,
        (0, 0, 0),
        0.5,
    )
    em_flat = lut["edge_mix"].ravel()
    rim_idx = np.flatnonzero(em_flat > 0.0).astype(np.int32)
    flat_r = (lut["ry"] * half_w + lut["rx"]).ravel()[rim_idx].astype(np.int32)
    flat_g = (lut["gy"] * half_w + lut["gx"]).ravel()[rim_idx].astype(np.int32)
    flat_b = (lut["by"] * half_w + lut["bx"]).ravel()[rim_idx].astype(np.int32)
    rim_em_q8 = np.rint(np.clip(em_flat[rim_idx], 0.0, 1.0) * 256.0).astype(np.uint16)
    rim_inv_q8 = (256 - rim_em_q8).astype(np.uint16)
    return {
        "rim_idx": rim_idx,
        "flat_r": flat_r,
        "flat_g": flat_g,
        "flat_b": flat_b,
        "rim_em_q8": rim_em_q8,
        "rim_inv_q8": rim_inv_q8,
    }


def _bake_glass_overlay_rgba(
    lut_full: dict[str, Any],
    outer_bg_rgb: tuple[int, int, int],
    cards_overlay: Optional[tuple[np.ndarray, np.ndarray]],
) -> Image.Image:
    """Запекает inv_tint, add_layer, блики, cards_overlay и скруглённую маску в один RGBA-слой (1/1-res)."""
    inv_tint = lut_full["inv_tint"]
    add_layer = lut_full["add_layer"]
    inside_mask = lut_full["inside_mask"]

    if cards_overlay is not None:
        c_rgb, c_alpha = cards_overlay
        inv_c = 1.0 - c_alpha
        eff_mul = inv_tint * inv_c
        eff_add = add_layer * inv_c + c_rgb * c_alpha
    else:
        eff_mul = inv_tint
        eff_add = add_layer

    # alpha = 1 - eff_mul, но поднимаем на ярких 1px-бликах, чтобы fg = eff_add / alpha <= 255 без потери яркости
    base_alpha = np.clip(1.0 - eff_mul[..., 0], 0.0, 1.0)
    min_alpha_for_add = np.clip(np.max(eff_add, axis=-1) / 255.0, 0.0, 1.0)
    alpha = np.maximum(base_alpha, min_alpha_for_add)

    safe_alpha = np.maximum(alpha, 1e-4)[..., None]
    fg_rgb = np.clip(eff_add / safe_alpha, 0.0, 255.0)

    outer_arr = np.array(outer_bg_rgb, dtype=np.float32)[None, None, :]
    rgb_final = np.where(inside_mask[..., None], fg_rgb, outer_arr)
    alpha_final = np.where(inside_mask, alpha * 255.0, 255.0)

    rgba = np.empty((inside_mask.shape[0], inside_mask.shape[1], 4), dtype=np.uint8)
    rgba[..., :3] = np.rint(rgb_final).astype(np.uint8)
    rgba[..., 3] = np.rint(np.clip(alpha_final, 0.0, 255.0)).astype(np.uint8)
    return Image.fromarray(rgba, mode="RGBA")


class GlassSessionRenderer:
    """Гибридный рендерер Liquid Glass на одну сессию окна (1/2-res refract + 1/1-res C-композит Pillow)."""

    def __init__(
        self,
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
    ) -> None:
        self.width = max(1, int(width))
        self.height = max(1, int(height))
        # Ограничиваем рабочее разрешение размытия/рефракции (~240x320) — на 4K/HiDPI (например 840x1120)
        # стекло остаётся визуально идентичным, но сохраняет бюджет 60 FPS (< 15 мс).
        scale_down = max(2.0, self.width / 240.0, self.height / 320.0)
        self.half_w = max(1, int(round(self.width / scale_down)))
        self.half_h = max(1, int(round(self.height / scale_down)))
        self.quarter_w = max(1, self.half_w // 2)
        self.quarter_h = max(1, self.half_h // 2)
        ratio = self.half_w / max(1.0, float(self.width))
        self.blur_center_radius = max(1.0, blur_radius * ratio * 0.5)
        self.blur_edge_radius = max(1.0, blur_radius * ratio * 0.28)

        lut_full = _get_glass_lut(
            self.width,
            self.height,
            radius,
            rim_width,
            refraction_px,
            chroma_px,
            tint_rgb,
            tint_alpha,
        )
        self._overlay_rgba = _bake_glass_overlay_rgba(lut_full, outer_bg_rgb, cards_overlay)
        self._half_lut = _get_half_refract_lut(
            self.half_w,
            self.half_h,
            radius * ratio,
            rim_width * ratio,
            refraction_px * ratio,
            chroma_px * ratio,
        )

    def render_frame(self, rgb: np.ndarray) -> Image.Image:
        """Быстрый рендер из RGB uint8 массива (H, W, 3) в готовое изображение PIL."""
        src_img = Image.fromarray(rgb, mode="RGB")
        if src_img.size != (self.width, self.height):
            src_img = src_img.resize((self.width, self.height), Image.Resampling.BILINEAR)
        return self._render_pil(src_img)

    def render_image(self, bg_image: Optional[Image.Image]) -> Image.Image:
        """Рендер из PIL.Image (или градиентной заглушки при bg_image=None)."""
        src = bg_image.convert("RGB") if bg_image is not None else make_fallback_backdrop(self.width, self.height)
        if src.size != (self.width, self.height):
            src = src.resize((self.width, self.height), Image.Resampling.BILINEAR)
        return self._render_pil(src)

    def _render_pil(self, src: Image.Image) -> Image.Image:
        hw, hh = self.half_w, self.half_h
        h_img = src.resize((hw, hh), Image.Resampling.BILINEAR)
        q_img = h_img.resize((self.quarter_w, self.quarter_h), Image.Resampling.BILINEAR)

        bc = np.asarray(
            q_img.filter(ImageFilter.BoxBlur(radius=self.blur_center_radius)).resize((hw, hh), Image.Resampling.BILINEAR),
            dtype=np.uint8,
        )
        be = np.asarray(
            h_img.filter(ImageFilter.BoxBlur(radius=self.blur_edge_radius)),
            dtype=np.uint8,
        )

        hlut = self._half_lut
        rim_idx = hlut["rim_idx"]
        bc_f = bc.reshape(-1, 3)
        out_h = bc_f.copy()
        if rim_idx.size > 0:
            be_f = be.reshape(-1, 3)
            em_q8 = hlut["rim_em_q8"]
            inv_q8 = hlut["rim_inv_q8"]
            fr, fg, fb = hlut["flat_r"], hlut["flat_g"], hlut["flat_b"]
            out_h[rim_idx, 0] = (
                (be_f[fr, 0].astype(np.uint16) * em_q8 + bc_f[fr, 0].astype(np.uint16) * inv_q8 + 128) >> 8
            ).astype(np.uint8)
            out_h[rim_idx, 1] = (
                (be_f[fg, 1].astype(np.uint16) * em_q8 + bc_f[fg, 1].astype(np.uint16) * inv_q8 + 128) >> 8
            ).astype(np.uint8)
            out_h[rim_idx, 2] = (
                (be_f[fb, 2].astype(np.uint16) * em_q8 + bc_f[fb, 2].astype(np.uint16) * inv_q8 + 128) >> 8
            ).astype(np.uint8)

        up_img = Image.fromarray(out_h.reshape(hh, hw, 3), mode="RGB").resize(
            (self.width, self.height), Image.Resampling.BILINEAR
        )
        up_img.paste(self._overlay_rgba, (0, 0), self._overlay_rgba)
        return up_img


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
    renderer = GlassSessionRenderer(
        width,
        height,
        radius=radius,
        blur_radius=blur_radius,
        rim_width=rim_width,
        refraction_px=refraction_px,
        chroma_px=chroma_px,
        tint_rgb=tint_rgb,
        tint_alpha=tint_alpha,
        outer_bg_rgb=outer_bg_rgb,
        cards_overlay=cards_overlay,
    )
    return renderer.render_image(bg_image)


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
