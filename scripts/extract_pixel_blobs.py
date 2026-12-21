#!/usr/bin/env python3
"""Extract transparent pixel-blob sprites and rebuild the static backdrops."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "dashboard" / "static" / "art"
ORIG = Path("/tmp/art-orig")
ROOT_ART = ROOT / "static" / "art"
BLOBS = ART / "blobs"
DEBUG = Path("/tmp/blob-debug")
W, H = 1280, 720


def load_rgb(path: Path) -> np.ndarray:
    return np.array(Image.open(path).convert("RGB"))


def save_jpg(arr: np.ndarray, path: Path) -> None:
    Image.fromarray(arr.astype(np.uint8), "RGB").save(path, quality=95, subsampling=0, optimize=True)


def dilate(mask: np.ndarray, radius: int = 1) -> np.ndarray:
    if radius <= 0:
        return mask.copy()
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (radius * 2 + 1, radius * 2 + 1))
    return cv2.dilate(mask.astype(np.uint8), kernel) > 0


def fill_holes(mask: np.ndarray) -> np.ndarray:
    inv = (~mask).astype(np.uint8)
    h, w = mask.shape
    flood = inv.copy()
    cv2.floodFill(flood, np.zeros((h + 2, w + 2), np.uint8), (0, 0), 2)
    return mask | (flood == 1)


def fill_small_holes(mask: np.ndarray, max_area: int = 220) -> np.ndarray:
    filled = fill_holes(mask)
    holes = filled & ~mask
    kept = mask.copy()
    n, labels = cv2.connectedComponents(holes.astype(np.uint8), connectivity=8)
    for i in range(1, n):
        comp = labels == i
        if int(comp.sum()) <= max_area:
            kept |= comp
    return kept


def components(mask: np.ndarray, min_area: int = 8) -> list[np.ndarray]:
    n, labels = cv2.connectedComponents(mask.astype(np.uint8), connectivity=8)
    out = []
    for i in range(1, n):
        comp = labels == i
        if int(comp.sum()) >= min_area:
            out.append(comp)
    return out


def largest_component(mask: np.ndarray, min_area: int = 20) -> np.ndarray:
    comps = components(mask, min_area=min_area)
    if not comps:
        return np.zeros_like(mask)
    return max(comps, key=lambda comp: int(comp.sum()))


def nearby_components(mask: np.ndarray, max_dist: int = 28, min_area: int = 12) -> np.ndarray:
    """Keep the main blob plus detached hands of the same color."""
    comps = components(mask, min_area=min_area)
    if not comps:
        return np.zeros_like(mask)
    main = max(comps, key=lambda comp: int(comp.sum()))
    kept = main.copy()
    reach = dilate(main, max_dist)
    main_top = int(np.where(main)[0].min())
    for comp in comps:
        if int(np.where(comp)[0].max()) < main_top - 1:
            continue
        if (comp & reach).any():
            kept |= comp
    return kept


def bbox_of(mask: np.ndarray, pad: int = 0) -> tuple[int, int, int, int]:
    ys, xs = np.where(mask)
    h, w = mask.shape
    return (
        max(0, int(xs.min()) - pad),
        max(0, int(ys.min()) - pad),
        min(w, int(xs.max()) + 1 + pad),
        min(h, int(ys.max()) + 1 + pad),
    )


def region_box(shape: tuple[int, int], box: tuple[int, int, int, int]) -> np.ndarray:
    h, w = shape
    x0, y0, x1, y1 = box
    region = np.zeros((h, w), dtype=bool)
    region[max(0, y0) : min(h, y1), max(0, x0) : min(w, x1)] = True
    return region


def channels(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    return rgb[:, :, 0].astype(np.int16), rgb[:, :, 1].astype(np.int16), rgb[:, :, 2].astype(np.int16)


def body_seed(rgb: np.ndarray, kind: str) -> np.ndarray:
    r, g, b = channels(rgb)
    if kind == "yellow":
        return (r > 190) & (g > 130) & (b < 110) & (r > b + 70)
    if kind == "red":
        return (r > 150) & (g < 120) & (b < 120) & (r > g + 45) & (r > b + 45)
    if kind == "purple":
        return (b > 150) & (r > 90) & (g < 145) & (b > g + 45) & (r + 10 > g)
    if kind == "blue":
        return (b > 170) & (r < 80) & (g > 88) & (g < 200) & (b > g + 15)
    if kind == "green":
        return (g > 155) & (r < 140) & (b < 180) & (g > r + 40) & (g > b + 15)
    if kind == "orange":
        return (r > 175) & (g > 90) & (g < 205) & (b < 120) & (r > g + 15) & (r > b + 50)
    if kind == "robot":
        return (r > 165) & (g > 45) & (g < 175) & (b < 95) & (r > b + 45)
    raise ValueError(kind)


def body_shade(rgb: np.ndarray, kind: str) -> np.ndarray:
    r, g, b = channels(rgb)
    seed = body_seed(rgb, kind)
    if kind == "yellow":
        return seed | ((r > 120) & (g > 70) & (b < 120) & (r > b + 40) & (g > b + 15))
    if kind == "red":
        return seed | ((r > 90) & (g < 110) & (b < 110) & (r > g + 25) & (r > b + 25))
    if kind == "purple":
        return seed | ((b > 90) & (r > 45) & (g < 140) & (b > g + 28) & (r + 20 > g))
    if kind == "blue":
        return seed | ((b > 120) & (r < 70) & (g > 48) & (g < 190) & (b > g + 20) & (b > r + 40))
    if kind == "green":
        return seed | ((g > 100) & (r < 120) & (b < 160) & (g > r + 28) & (g > b + 8))
    if kind == "orange":
        return seed | ((r > 120) & (g > 55) & (g < 190) & (b < 110) & (r > g + 10) & (r > b + 30))
    if kind == "robot":
        return seed | ((r > 110) & (g > 30) & (g < 170) & (b < 90) & (r > b + 30))
    return seed


def grow(seed: np.ndarray, allowed: np.ndarray, steps: int) -> np.ndarray:
    mask = seed.copy()
    for _ in range(steps):
        nxt = mask | (allowed & dilate(mask, 1))
        if np.array_equal(nxt, mask):
            break
        mask = nxt
    return mask


def grayish(rgb: np.ndarray) -> np.ndarray:
    r, g, b = channels(rgb)
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    return (mx - mn < 42) & (mx > 34) & (mx < 210)


def dark_trim(rgb: np.ndarray) -> np.ndarray:
    mx = rgb.max(axis=2)
    return (mx < 36) & (mx > 0)


def headphones(rgb: np.ndarray, body: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    if not body.any():
        return np.zeros_like(body)
    region = region_box(rgb.shape[:2], box)
    x0, y0, x1, y1 = bbox_of(body)
    band = np.zeros_like(body)
    band[max(0, y0 - 22) : min(body.shape[0], y0 + int((y1 - y0) * 0.78)), max(0, x0 - 34) : min(body.shape[1], x1 + 34)] = True
    cups = grayish(rgb) & band & region & ~body
    seeds = np.zeros_like(body)
    reach = dilate(body, 10)
    for comp in components(cups, min_area=8):
        if (comp & reach).any():
            seeds |= comp
    grown = grow(seeds, cups, 28)
    # Dark cup interiors sit inside the gray rims.
    rim = grown | (grayish(rgb) & dilate(grown, 1) & band)
    interior = dark_trim(rgb) & dilate(rim, 2) & band & region & ~body
    acc = rim | interior
    # Drop desk and chair strips under the cups.
    acc[min(body.shape[0], y1 + 1) :, :] = False
    kept = np.zeros_like(body)
    for comp in components(acc, min_area=8):
        if (comp & dilate(body, 4)).any():
            kept |= comp
    kept = fill_small_holes(kept, max_area=160)
    # Keyboards and desk rails sit beside and below the cups.
    mid = y0 + int((y1 - y0) * 0.58)
    kept[mid:, : max(0, x0 - 4)] = False
    kept[mid:, min(kept.shape[1], x1 + 5) :] = False
    kept[min(kept.shape[0], y1 - 2) :, :] = False
    # Drop flat bars that are wider than a headphone cup.
    cleaned = np.zeros_like(kept)
    for comp in components(kept, min_area=8):
        cys, cxs = np.where(comp)
        width = int(cxs.max() - cxs.min() + 1)
        height = int(cys.max() - cys.min() + 1)
        if width >= 28 and height <= 10:
            continue
        cleaned |= comp
    return cleaned


def charts_ruler(rgb: np.ndarray, body: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    region = region_box(rgb.shape[:2], box)
    if not body.any():
        return np.zeros_like(body)
    x0, y0, x1, y1 = bbox_of(body)
    band = np.zeros_like(body)
    band[max(0, y0 - 70) : min(body.shape[0], y1 + 4), max(0, box[0]) : min(body.shape[1], x0 + 48)] = True
    r, g, b = channels(rgb)
    pale = (r > 145) & (g > 145) & (b > 145) & band & region
    best = None
    best_score = 0
    for comp in components(pale, min_area=40):
        cys, cxs = np.where(comp)
        height = int(cys.max() - cys.min() + 1)
        width = int(cxs.max() - cxs.min() + 1)
        if height < 40 or width > 70:
            continue
        score = int(comp.sum())
        if score > best_score:
            best = comp
            best_score = score
    if best is None:
        return np.zeros_like(body)
    rx0, ry0, rx1, ry1 = bbox_of(best, pad=2)
    interior = np.zeros_like(body)
    interior[ry0:ry1, rx0:rx1] = True
    marks = interior & (rgb.max(axis=2) < 80)
    ruler = fill_holes(best | (marks & dilate(best, 2)))
    ruler &= interior
    return ruler


def robot_head(rgb: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    region = region_box(rgb.shape[:2], box)
    seed = largest_component(body_seed(rgb, "robot") & region, min_area=40)
    shade = body_shade(rgb, "robot") & region
    shell = grow(seed, shade, 16)
    shell = fill_small_holes(shell, max_area=80)
    filled = fill_holes(shell)
    interior = filled & ~shell
    r, g, b = channels(rgb)
    eyes = (r > 160) & (g > 90) & (b < 90) & region
    visor = interior & ((rgb.max(axis=2) < 70) | eyes)
    # If the shell ring is open, recover the dark visor from the head box.
    if int(visor.sum()) < 400:
        x0, y0, x1, y1 = bbox_of(shell, pad=2)
        guess = np.zeros_like(shell)
        guess[y0:y1, x0:x1] = True
        dark = guess & region & (rgb.max(axis=2) < 48) & dilate(shell, 2)
        visor |= largest_component(dark, min_area=80)
        visor |= eyes & dilate(shell, 3)
    eye_rim = dilate(eyes, 3) & (shell | visor | dilate(visor, 2)) & (r > 40) & (g > 8) & (b < 80)
    mask = shell | visor | (eyes & dilate(shell | visor, 2)) | eye_rim
    # Keep the short antenna if it rises straight off the crown.
    antenna = ((r > 140) & (b > 80) & (g < 140)) | ((r > 150) & (g > 40) & (b < 100))
    crown = np.zeros_like(mask)
    if mask.any():
        x0, y0, x1, y1 = bbox_of(mask)
        crown[max(0, y0 - 28) : y0 + 4, max(0, (x0 + x1) // 2 - 16) : min(mask.shape[1], (x0 + x1) // 2 + 16)] = True
    mask |= antenna & crown & region & dilate(mask, 10)
    outline = (rgb.max(axis=2) < 28) & dilate(mask, 1) & region
    mask |= outline
    return fill_small_holes(mask, max_area=40)


def extract_mask(rgb: np.ndarray, kind: str, box: tuple[int, int, int, int], extra_kind: str | None = None) -> np.ndarray:
    if extra_kind == "head":
        return robot_head(rgb, box)
    region = region_box(rgb.shape[:2], box)
    seed = nearby_components(body_seed(rgb, kind) & region, max_dist=36, min_area=12)
    if not seed.any():
        return seed
    shade = body_shade(rgb, kind) & region & dilate(seed, 16)
    mask = grow(seed, shade, 18)
    mask = fill_small_holes(mask, max_area=900)

    accessory = np.zeros_like(mask)
    if extra_kind == "headphones":
        accessory = headphones(rgb, mask, box)
        mask |= accessory
    elif extra_kind == "ruler":
        accessory = charts_ruler(rgb, mask, box)
        hand = shade & dilate(accessory, 10) & region
        mask |= accessory | hand
        mask = fill_small_holes(mask, max_area=60)

    outline = (rgb.max(axis=2) < 24) & dilate(mask, 1) & region
    # Keep only outline crumbs that hug the character, not a chair or monitor.
    outline_keep = np.zeros_like(mask)
    for comp in components(outline, min_area=2):
        if int(comp.sum()) <= 80 and (comp & dilate(mask, 1)).any():
            outline_keep |= comp
    mask |= outline_keep
    mask = fill_small_holes(mask, max_area=900)

    if mask.any():
        x0, y0, x1, y1 = bbox_of(mask if extra_kind else largest_component(body_seed(rgb, kind) & region))
        body_box = bbox_of(largest_component(mask & shade, min_area=8) if (mask & shade).any() else mask)
        bx0, by0, bx1, by1 = body_box
        # Chair backs and desk lips sit below and beside the blob.
        below = np.zeros_like(mask)
        below[min(mask.shape[0], by1 + 2) :, :] = True
        mask &= ~(below & ~shade & ~accessory)
        if extra_kind != "ruler":
            side = np.zeros_like(mask)
            side[:, : max(0, bx0 - 3)] = True
            side[:, min(mask.shape[1], bx1 + 4) :] = True
            if extra_kind == "headphones":
                side[:, : max(0, bx0 - 36)] = True
                side[:, min(mask.shape[1], bx1 + 37) :] = True
            mask &= ~(side & ~accessory & ~shade)
        if extra_kind != "headphones":
            above = np.zeros_like(mask)
            above[: max(0, by0 - 2), :] = True
            mask &= ~(above & ~accessory & ~shade)
    if kind == "blue" and mask.any():
        r, g, b = channels(rgb)
        rim = (b > 150) & (r < 45) & (g > 40) & (b > g + 40) & region
        x0, y0, x1, y1 = bbox_of(mask, pad=3)
        near = np.zeros_like(mask)
        near[y0:y1, x0:x1] = True
        mask |= rim & near & dilate(mask, 2)
    if seed.any() and extra_kind != "head":
        seed_top = int(np.where(seed)[0].min())
        above = np.zeros_like(mask)
        above[: max(0, seed_top - 1), :] = True
        if extra_kind == "headphones":
            mask[above & ~accessory] = False
            sx0, _sy0, sx1, sy1 = bbox_of(seed)
            pad = 22 if (sx1 - sx0) < 100 else 6
            outside = np.ones_like(mask)
            outside[max(0, seed_top - 24) : min(mask.shape[0], sy1 + 4), max(0, sx0 - pad) : min(mask.shape[1], sx1 + pad + 1)] = False
            mask[outside] = False
            if (sx1 - sx0) >= 100:
                gray = grayish(rgb) | ((rgb.max(axis=2) < 96) & ~body_shade(rgb, "purple"))
                mask[:, :sx0] &= ~gray[:, :sx0]
                mask[:, sx1 + 1 :] &= ~gray[:, sx1 + 1 :]
        elif extra_kind != "ruler":
            mask[above] = False
    mask &= region
    return mask


def inpaint(rgb: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Rebuild the hole from the same scanline so monitor bands stay horizontal."""
    hole = dilate(mask, 1)
    if not hole.any():
        return rgb.copy()
    out = rgb.copy()
    height, width = hole.shape
    for y in range(height):
        x = 0
        while x < width:
            if not hole[y, x]:
                x += 1
                continue
            x0 = x
            while x < width and hole[y, x]:
                x += 1
            x1 = x
            left = rgb[y, x0 - 1] if x0 > 0 and not hole[y, x0 - 1] else None
            right = rgb[y, x1] if x1 < width and not hole[y, x1] else None
            if left is None and right is None:
                for yy in (y - 1, y + 1, y - 2, y + 2):
                    if 0 <= yy < height and not hole[yy, x0]:
                        left = rgb[yy, x0]
                        break
            for xx in range(x0, x1):
                if left is not None and right is not None:
                    out[y, xx] = left if (xx - x0) <= (x1 - 1 - xx) else right
                elif left is not None:
                    out[y, xx] = left
                elif right is not None:
                    out[y, xx] = right
    return out


def tighten_mask(rgb: np.ndarray, mask: np.ndarray, kind: str, extra_kind: str | None) -> np.ndarray:
    """Drop keyboard, monitor, and desk crumbs that would slide with the sprite."""
    if not mask.any():
        return mask
    shade = body_shade(rgb, "robot" if extra_kind == "head" else kind)
    body = largest_component(mask & shade, min_area=8)
    if not body.any():
        body = largest_component(mask, min_area=8)
    keep = body.copy()
    if extra_kind == "headphones":
        keep |= mask & grayish(rgb) & dilate(body, 28)
        keep |= mask & dark_trim(rgb) & dilate(keep, 2)
    elif extra_kind == "ruler":
        pale = (rgb[:, :, 0] > 140) & (rgb[:, :, 1] > 140) & (rgb[:, :, 2] > 140)
        keep |= mask & pale
        keep |= mask & shade & dilate(keep, 12)
    elif extra_kind == "head":
        keep |= mask & (rgb.max(axis=2) < 70)
        r, g, b = channels(rgb)
        keep |= mask & (r > 150) & (g > 80) & (b < 100)
    # Detached hands and sentiment arms keep the same body color.
    hand_limit = max(90, int(body.sum() * 0.4))
    for comp in components(shade & dilate(body, 34), min_area=10):
        if (comp & dilate(body, 30)).any() and int(comp.sum()) <= hand_limit:
            keep |= comp
    outline = mask & (rgb.max(axis=2) < 36) & dilate(keep, 1)
    keep |= outline
    keep |= shade & dilate(keep, 1)
    # Drop detached crumbs, then restore only pieces that still touch the character.
    cleaned = np.zeros_like(mask)
    reach = dilate(keep, 2)
    for comp in components(mask & (keep | dilate(keep, 1)), min_area=4):
        if (comp & reach).any():
            cleaned |= comp
    if extra_kind == "headphones" and body.any():
        x0, y0, x1, y1 = bbox_of(body)
        # Keyboard keys sit outside the cups and below the cheek line.
        cheek = y0 + int((y1 - y0) * 0.62)
        gray = grayish(rgb) | ((rgb.max(axis=2) < 110) & ~shade)
        cleaned[cheek:, : max(0, x0 - 2)] &= ~gray[cheek:, : max(0, x0 - 2)]
        cleaned[cheek:, min(cleaned.shape[1], x1 + 3) :] &= ~gray[cheek:, min(cleaned.shape[1], x1 + 3) :]
        cleaned[:, : max(0, x0 - 48)] = False
        cleaned[:, min(cleaned.shape[1], x1 + 49) :] = False
    if kind == "blue":
        # Monitor glyphs are detached from the blob and the ruler.
        kept = np.zeros_like(cleaned)
        anchor = dilate(body, 3)
        if extra_kind == "ruler":
            pale = cleaned & (rgb[:, :, 0] > 140) & (rgb[:, :, 1] > 140) & (rgb[:, :, 2] > 140)
            anchor |= dilate(pale, 2)
        for comp in components(cleaned, min_area=4):
            if (comp & anchor).any():
                kept |= comp
        cleaned = kept
    return cleaned


def erode_safe(mask: np.ndarray, radius: int = 1) -> np.ndarray:
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (radius * 2 + 1, radius * 2 + 1))
    return cv2.erode(mask.astype(np.uint8), kernel) > 0


def sprite_from_mask(rgb: np.ndarray, mask: np.ndarray) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    x0, y0, x1, y1 = bbox_of(mask, pad=1)
    crop_rgb = rgb[y0:y1, x0:x1]
    crop_mask = mask[y0:y1, x0:x1]
    rgba = np.zeros((y1 - y0, x1 - x0, 4), dtype=np.uint8)
    rgba[:, :, :3] = crop_rgb
    rgba[:, :, 3] = np.where(crop_mask, 255, 0)
    return rgba, (x0, y0, x1, y1)


def pct_box(box: tuple[int, int, int, int]) -> dict[str, float]:
    x0, y0, x1, y1 = box
    return {
        "left": round(x0 / W * 100, 3),
        "top": round(y0 / H * 100, 3),
        "width": round((x1 - x0) / W * 100, 3),
        "height": round((y1 - y0) / H * 100, 3),
    }


def composite_preview(bg: np.ndarray, sprite: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    out = bg.copy()
    x0, y0, x1, y1 = box
    alpha = sprite[:, :, 3:4] / 255.0
    dest = out[y0:y1, x0:x1].astype(np.float32)
    src = sprite[:, :, :3].astype(np.float32)
    out[y0:y1, x0:x1] = (src * alpha + dest * (1.0 - alpha)).astype(np.uint8)
    return out


def magenta(sprite: np.ndarray) -> Image.Image:
    h, w = sprite.shape[:2]
    bg = np.zeros((h, w, 3), dtype=np.uint8)
    bg[:] = (255, 0, 255)
    alpha = sprite[:, :, 3:4] / 255.0
    rgb = (sprite[:, :, :3] * alpha + bg * (1 - alpha)).astype(np.uint8)
    scale = 3 if w < 180 else 2
    return Image.fromarray(rgb, "RGB").resize((w * scale, h * scale), Image.NEAREST)


def process() -> dict:
    BLOBS.mkdir(parents=True, exist_ok=True)
    DEBUG.mkdir(parents=True, exist_ok=True)
    src_dir = ORIG if ORIG.exists() else ART
    meta: dict = {"room": {}, "cockpit": {}}

    room = load_rgb(src_dir / "command-room-bg.jpg")
    room_specs = [
        ("scout", "yellow", (350, 310, 470, 400), None),
        ("news", "red", (590, 310, 710, 400), None),
        ("sentiment", "purple", (820, 300, 940, 410), "headphones"),
        ("charts", "blue", (340, 430, 450, 530), None),
        ("risk", "green", (590, 430, 710, 530), None),
        ("decision", "orange", (830, 430, 950, 530), None),
    ]
    room_masks = []
    for name, kind, box, extra_kind in room_specs:
        mask = tighten_mask(room, extract_mask(room, kind, box, extra_kind=extra_kind), kind, extra_kind)
        sprite, sprite_box = sprite_from_mask(room, mask)
        Image.fromarray(sprite, "RGBA").save(BLOBS / f"room-{name}.png")
        magenta(sprite).save(DEBUG / f"room-{name}-check.png")
        meta["room"][name] = {"file": f"room-{name}.png", **pct_box(sprite_box), "box": list(sprite_box)}
        room_masks.append(mask)
    union = np.zeros(room.shape[:2], dtype=bool)
    for mask in room_masks:
        union |= mask
    room_clean = inpaint(room, union)
    preview = room_clean.copy()
    for name, *_rest in room_specs:
        sprite = np.array(Image.open(BLOBS / f"room-{name}.png"))
        preview = composite_preview(preview, sprite, tuple(meta["room"][name]["box"]))
    save_jpg(room_clean, ART / "command-room-bg.jpg")
    Image.fromarray(room_clean).save(DEBUG / "room-clean.png")
    Image.fromarray(preview).save(DEBUG / "room-preview.png")

    cockpits = [
        ("01-scout", "cockpit-01-scout.jpg", "yellow", (500, 360, 780, 560), None),
        ("02-news", "cockpit-02-news.jpg", "red", (500, 410, 770, 610), None),
        ("03-sentiment", "cockpit-03-sentiment.jpg", "purple", (500, 390, 780, 580), "headphones"),
        ("04-charts", "cockpit-04-charts.jpg", "blue", (470, 390, 790, 590), "ruler"),
        ("05-risk", "cockpit-05-risk.jpg", "green", (530, 490, 750, 620), None),
        ("06-decision", "cockpit-06-decision.jpg", "robot", (530, 170, 750, 340), "head"),
    ]
    for name, filename, kind, box, extra_kind in cockpits:
        rgb = load_rgb(src_dir / filename)
        mask = tighten_mask(rgb, extract_mask(rgb, kind, box, extra_kind=extra_kind), kind, extra_kind)
        sprite, sprite_box = sprite_from_mask(rgb, mask)
        Image.fromarray(sprite, "RGBA").save(BLOBS / f"cockpit-{name}.png")
        magenta(sprite).save(DEBUG / f"cockpit-{name}-check.png")
        meta["cockpit"][name] = {"file": f"cockpit-{name}.png", **pct_box(sprite_box), "box": list(sprite_box)}
        clean = inpaint(rgb, mask)
        preview = composite_preview(clean, sprite, sprite_box)
        save_jpg(clean, ART / filename)
        Image.fromarray(clean).save(DEBUG / f"{name}-clean.png")
        Image.fromarray(preview).save(DEBUG / f"{name}-preview.png")

    (BLOBS / "positions.json").write_text(json.dumps(meta, indent=2) + "\n")
    if ROOT_ART.exists():
        for filename in [
            "command-room-bg.jpg",
            "cockpit-01-scout.jpg",
            "cockpit-02-news.jpg",
            "cockpit-03-sentiment.jpg",
            "cockpit-04-charts.jpg",
            "cockpit-05-risk.jpg",
            "cockpit-06-decision.jpg",
        ]:
            shutil.copy2(ART / filename, ROOT_ART / filename)
        root_blobs = ROOT_ART / "blobs"
        if root_blobs.exists():
            shutil.rmtree(root_blobs)
        shutil.copytree(BLOBS, root_blobs)
    return meta


if __name__ == "__main__":
    print(json.dumps(process(), indent=2))
