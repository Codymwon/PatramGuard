"""Deterministic pixel geometry for B3E localisation, 2x crop, and paired masking."""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from patramguard.contracts import BBox


def validate_and_map_norm_box(
    norm_box: Sequence[int | float],
    width: int,
    height: int,
) -> BBox | None:
    """Validate a [x1, y1, x2, y2] box on a 0–1000 grid and map to pixel coords with outward rounding.

    NEVER silently clamps invalid or out-of-range boxes (T34).
    """
    if len(norm_box) != 4:
        return None
    try:
        nx1, ny1, nx2, ny2 = [float(v) for v in norm_box]
    except (TypeError, ValueError):
        return None
    if any(math.isnan(v) or math.isinf(v) for v in (nx1, ny1, nx2, ny2)):
        return None
    if not (0.0 <= nx1 < nx2 <= 1000.0 and 0.0 <= ny1 < ny2 <= 1000.0):
        return None
    x1 = int(math.floor((nx1 / 1000.0) * width))
    y1 = int(math.floor((ny1 / 1000.0) * height))
    x2 = int(math.ceil((nx2 / 1000.0) * width))
    y2 = int(math.ceil((ny2 / 1000.0) * height))
    x1 = max(0, x1)
    y1 = max(0, y1)
    x2 = min(width, x2)
    y2 = min(height, y2)
    if x2 <= x1 or y2 <= y1:
        return None
    return BBox(x1=x1, y1=y1, x2=x2, y2=y2)


def boxes_overlap(a: BBox, b: BBox, pad: int = 0) -> bool:
    return not (
        a.x2 + pad <= b.x1
        or b.x2 + pad <= a.x1
        or a.y2 + pad <= b.y1
        or b.y2 + pad <= a.y1
    )


def box_iou(a: BBox, b: BBox) -> float:
    ix1 = max(a.x1, b.x1)
    iy1 = max(a.y1, b.y1)
    ix2 = min(a.x2, b.x2)
    iy2 = min(a.y2, b.y2)
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    union = a.area + b.area - inter
    return float(inter / union) if union > 0 else 0.0


def box_coverage(mask_box: BBox, ref_box: BBox) -> float:
    """Fraction of ref_box pixels covered by mask_box."""
    ix1 = max(mask_box.x1, ref_box.x1)
    iy1 = max(mask_box.y1, ref_box.y1)
    ix2 = min(mask_box.x2, ref_box.x2)
    iy2 = min(mask_box.y2, ref_box.y2)
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    return float(inter / ref_box.area) if ref_box.area > 0 else 0.0


def union_box(a: BBox, b: BBox) -> BBox:
    return BBox(
        x1=min(a.x1, b.x1),
        y1=min(a.y1, b.y1),
        x2=max(a.x2, b.x2),
        y2=max(a.y2, b.y2),
    )


def make_enlarged_crop(
    image: Image.Image,
    label_box: BBox,
    value_box: BBox,
    *,
    scale: int = 2,
    pad_y_factor: float = 1.2,
    pad_x_px: int = 24,
) -> tuple[Image.Image, BBox]:
    """Crop padded union of label + value boxes with neighbour context and bicubic-enlarge 2x."""
    u = union_box(label_box, value_box)
    pad_y = max(16, int(round(u.height * pad_y_factor)))
    cx1 = max(0, u.x1 - pad_x_px)
    cy1 = max(0, u.y1 - pad_y)
    cx2 = min(image.width, u.x2 + pad_x_px)
    cy2 = min(image.height, u.y2 + pad_y)
    crop_box = BBox(x1=cx1, y1=cy1, x2=cx2, y2=cy2)
    cropped = image.crop((cx1, cy1, cx2, cy2))
    enlarged = cropped.resize(
        (cropped.width * scale, cropped.height * scale),
        Image.Resampling.BICUBIC,
    )
    return enlarged, crop_box


def estimate_border_fill_rgb(image: Image.Image, box: BBox, margin: int = 6) -> tuple[int, int, int]:
    """Estimate deterministic background fill color from a thin non-text ring around the box."""
    arr = np.asarray(image.convert("RGB"), dtype=np.uint8)
    h, w, _ = arr.shape
    ox1 = max(0, box.x1 - margin)
    oy1 = max(0, box.y1 - margin)
    ox2 = min(w, box.x2 + margin)
    oy2 = min(h, box.y2 + margin)

    ring_pixels: list[np.ndarray] = []
    if oy1 < box.y1:
        ring_pixels.append(arr[oy1:box.y1, ox1:ox2].reshape(-1, 3))
    if box.y2 < oy2:
        ring_pixels.append(arr[box.y2:oy2, ox1:ox2].reshape(-1, 3))
    if ox1 < box.x1:
        ring_pixels.append(arr[box.y1:box.y2, ox1:box.x1].reshape(-1, 3))
    if box.x2 < ox2:
        ring_pixels.append(arr[box.y1:box.y2, box.x2:ox2].reshape(-1, 3))

    if not ring_pixels:
        med = np.median(arr.reshape(-1, 3), axis=0)
    else:
        combined = np.concatenate(ring_pixels, axis=0)
        # Prefer brighter (non-ink) 75th-percentile background pixels deterministically
        luma = 0.299 * combined[:, 0] + 0.587 * combined[:, 1] + 0.114 * combined[:, 2]
        cutoff = np.percentile(luma, 50)
        bg = combined[luma >= cutoff]
        med = np.median(bg if len(bg) > 0 else combined, axis=0)
    return (int(round(med[0])), int(round(med[1])), int(round(med[2])))


def _ink_density(gray: np.ndarray, box: BBox) -> float:
    patch = gray[box.y1 : box.y2, box.x1 : box.x2]
    if patch.size == 0:
        return 0.0
    return float(np.mean(patch < 180))


def select_safe_control_box(
    image: Image.Image,
    target_box: BBox,
    protected_boxes: Sequence[BBox],
    *,
    pad: int = 8,
) -> BBox | None:
    """Deterministically choose an identical-size translated control box away from all financial boxes.

    Matches ink density where feasible; returns None if no non-overlapping safe region exists (T34).
    """
    w, h = image.size
    bw, bh = target_box.width, target_box.height
    if bw <= 0 or bh <= 0 or bw >= w or bh >= h:
        return None
    gray = np.asarray(image.convert("L"), dtype=np.uint8)
    target_ink = _ink_density(gray, target_box)

    # Candidate anchor coordinates on a deterministic grid across the page
    step_x = max(12, bw // 2)
    step_y = max(12, bh)
    candidates: list[tuple[float, int, int, BBox]] = []

    all_protected = list(protected_boxes) + [target_box]
    for y in range(8, h - bh - 8, step_y):
        for x in range(8, w - bw - 8, step_x):
            cand = BBox(x1=x, y1=y, x2=x + bw, y2=y + bh)
            if any(boxes_overlap(cand, p, pad=pad) for p in all_protected):
                continue
            ink_diff = abs(_ink_density(gray, cand) - target_ink)
            # Prefer similar ink density; tie-break deterministically by position
            candidates.append((round(ink_diff, 4), y, x, cand))

    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    return candidates[0][3]


def apply_solid_mask(
    image: Image.Image,
    box: BBox,
    fill_rgb: tuple[int, int, int],
) -> Image.Image:
    """Return a fresh RGB copy with box filled using deterministic fill_rgb."""
    if box.x1 < 0 or box.y1 < 0 or box.x2 > image.width or box.y2 > image.height:
        raise ValueError(f"Mask box out of image bounds: {box} for {image.size}")
    copy = image.convert("RGB").copy()
    draw = ImageDraw.Draw(copy)
    draw.rectangle([box.x1, box.y1, box.x2 - 1, box.y2 - 1], fill=fill_rgb)
    return copy


def propose_cc_regions(
    image: Image.Image,
    *,
    max_regions: int = 40,
) -> dict[str, BBox]:
    """Image-only connected-component text-band proposals for fallback ID-based localisation."""
    gray = np.asarray(image.convert("L"), dtype=np.uint8)
    h, w = gray.shape
    ink = gray < 185
    # Horizontal projection to find text bands, then horizontal spans inside each band
    row_has_ink = np.any(ink, axis=1)
    bands: list[tuple[int, int]] = []
    in_band = False
    start_y = 0
    for y in range(h):
        if row_has_ink[y] and not in_band:
            in_band = True
            start_y = y
        elif not row_has_ink[y] and in_band:
            if y - start_y >= 6:
                bands.append((start_y, y))
            in_band = False
    if in_band and h - start_y >= 6:
        bands.append((start_y, h))

    regions: dict[str, BBox] = {}
    idx = 1
    gap_thresh = max(14, w // 45)
    for y1, y2 in bands:
        col_ink = np.any(ink[y1:y2, :], axis=0)
        xs = np.where(col_ink)[0]
        if len(xs) == 0:
            continue
        seg_start = int(xs[0])
        prev = int(xs[0])
        for x in xs[1:]:
            xi = int(x)
            if xi - prev > gap_thresh:
                if prev - seg_start >= 8 and idx <= max_regions:
                    regions[f"R{idx}"] = BBox(
                        x1=max(0, seg_start - 3),
                        y1=max(0, y1 - 2),
                        x2=min(w, prev + 4),
                        y2=min(h, y2 + 2),
                    )
                    idx += 1
                seg_start = xi
            prev = xi
        if prev - seg_start >= 8 and idx <= max_regions:
            regions[f"R{idx}"] = BBox(
                x1=max(0, seg_start - 3),
                y1=max(0, y1 - 2),
                x2=min(w, prev + 4),
                y2=min(h, y2 + 2),
            )
            idx += 1
        if idx > max_regions:
            break
    return regions


def render_id_marked_copy(image: Image.Image, regions: dict[str, BBox]) -> Image.Image:
    """Draw thin region boxes with temporary margin IDs on a copy for ID-based locator call."""
    copy = image.convert("RGB").copy()
    draw = ImageDraw.Draw(copy)
    font = ImageFont.load_default()
    for rid, box in regions.items():
        draw.rectangle([box.x1, box.y1, box.x2, box.y2], outline=(210, 40, 40), width=1)
        draw.text((max(0, box.x1), max(0, box.y1 - 11)), rid, fill=(210, 40, 40), font=font)
    return copy
