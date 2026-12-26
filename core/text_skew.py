"""Experimental text-line skew estimator for Spanish-language comic scans.

This module is deliberately independent from the production deskew pipeline.
It does not perform OCR and never rotates an image. It estimates the correction
angle from the dominant orientation of groups of horizontal text lines.

Public API:
    estimate_text_skew(image, max_abs_angle=12.0) -> (correction_angle, confidence)
    analyze_text_skew(image, max_abs_angle=12.0) -> diagnostic dictionary

Requires only NumPy and OpenCV, both already used by CRG ScanWorks.
"""

from __future__ import annotations

import math
from typing import Any

import cv2
import numpy as np


# With fewer agreeing lines, the angle is not reliable enough to rotate a page.
MIN_TEXT_LINES = 4


def _to_gray(image: np.ndarray) -> np.ndarray:
    if image is None or not isinstance(image, np.ndarray) or image.size == 0:
        raise ValueError("La imagen está vacía o no es un array válido.")
    if image.ndim == 2:
        gray = image
    elif image.ndim == 3 and image.shape[2] == 3:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    elif image.ndim == 3 and image.shape[2] == 4:
        gray = cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
    else:
        raise ValueError("Formato de imagen no compatible.")
    if gray.dtype != np.uint8:
        gray = cv2.normalize(gray, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
    return gray


def _threshold_variants(gray: np.ndarray) -> list[np.ndarray]:
    """Produce máscaras de tinta; adaptive threshold ayuda con bocadillos sombreados."""
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    otsu = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[1]
    h, w = gray.shape
    block = max(25, int(round(min(h, w) * 0.035)) | 1)
    block = min(block, min(h, w) - (1 - min(h, w) % 2))
    if block < 3:
        return [otsu]
    adaptive = cv2.adaptiveThreshold(
        blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV, blockSize=block, C=9,
    )
    # Otsu suppresses much of the illustration texture retained by adaptive threshold.
    combined = cv2.bitwise_and(otsu, adaptive)
    return [combined, otsu]


def _glyph_components(binary: np.ndarray) -> tuple[np.ndarray, list[tuple[float, float, float, float, float]]]:
    """Return a glyph-only mask and (cx, cy, height, top, bottom) component measurements."""
    h, w = binary.shape
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(binary, 8)
    page_area = float(h * w)
    candidates: list[tuple[int, float, float, float, float, float]] = []
    heights: list[float] = []

    for idx in range(1, count):
        x, y, cw, ch, area = [int(v) for v in stats[idx]]
        if area < max(5, int(page_area * 0.0000015)):
            continue
        if ch < max(4, int(h * 0.0035)) or ch > h * 0.105:
            continue
        if cw > max(8, ch * 2.8):
            continue
        aspect = cw / max(1.0, ch)
        if aspect > 2.8:
            continue
        density = area / max(1.0, cw * ch)
        if density < 0.045 or density > 0.92:
            continue
        candidates.append((idx, x + cw / 2.0, float(centroids[idx][1]), float(ch), float(y), float(y + ch)))
        heights.append(float(ch))

    if len(candidates) < 6:
        return np.zeros_like(binary), []

    median_height = float(np.median(heights))
    # Remove tiny punctuation/noise and unusually tall graphic elements.
    selected = [c for c in candidates if 0.48 * median_height <= c[3] <= 2.25 * median_height]
    if len(selected) < 6:
        selected = candidates

    selected_ids = np.asarray([c[0] for c in selected], dtype=labels.dtype)
    glyph_mask = (np.isin(labels, selected_ids).astype(np.uint8) * 255)
    points = [c[1:] for c in selected]
    return glyph_mask, points


def _row_fit(series: list[tuple[np.ndarray, np.ndarray]], tolerance: float) -> float:
    """Common slope of several point rows, each with its own height; outliers lose weight.

    Long rows weigh more, because their slope is measured better."""
    slope = 0.0
    weights = [np.ones(len(x)) for x, _y in series]
    for _ in range(6):
        num = den = 0.0
        for (x, y), w in zip(series, weights):
            dx, dy = x - np.average(x, weights=w), y - np.average(y, weights=w)
            num += float(np.sum(w * dx * dy))
            den += float(np.sum(w * dx * dx))
        if den <= 1e-8:
            return 0.0
        slope = num / den
        weights = []
        for x, y in series:
            r = y - slope * x
            r = np.abs(r - np.median(r)) / tolerance
            weights.append(1.0 / (1.0 + r ** 4))
    return slope


def _text_rows(binary: np.ndarray, gray: np.ndarray) -> list[dict[str, Any]]:
    """Group glyphs into horizontal text rows. Each row: {angle, quality, series, tolerance, box, height, letters}."""
    glyph_mask, glyphs = _glyph_components(binary)
    if len(glyphs) < 6:
        return []

    median_height = float(np.median([g[2] for g in glyphs]))
    # Close nearby letters into text-line bands. Kernel is tied to character size,
    # not page dimensions, so it scales across scan resolutions.
    kx = max(9, int(round(median_height * 1.65))) | 1
    ky = max(3, int(round(median_height * 0.22))) | 1
    joined = cv2.morphologyEx(
        glyph_mask, cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (kx, ky)),
        iterations=1,
    )
    n, labels, stats, _ = cv2.connectedComponentsWithStats(joined, 8)

    # Assign original glyphs to their joined text-line component.
    by_label: dict[int, list[tuple[float, ...]]] = {}
    for glyph in glyphs:
        ix = int(np.clip(round(glyph[0]), 0, binary.shape[1] - 1))
        iy = int(np.clip(round(glyph[1]), 0, binary.shape[0] - 1))
        label = int(labels[iy, ix])
        if label > 0:
            by_label.setdefault(label, []).append(glyph)

    rows: list[dict[str, Any]] = []
    for label, pts in by_label.items():
        if len(pts) < 4:
            continue
        x, y, bw, bh, _area = [int(v) for v in stats[label]]
        if bw < max(18, median_height * 3.2) or not median_height * 0.45 <= bh <= median_height * 3.8:
            continue
        cx, _cy, ch, top, bottom = np.asarray(pts, dtype=np.float64).T
        row_height = float(np.median(ch))
        # Lettering has letters of similar height; drawing textures do not.
        even = np.abs(ch - row_height) <= 0.22 * row_height
        if even.sum() < 4 or even.mean() < 0.6 or float(np.ptp(cx[even])) < 2.8 * row_height:
            continue
        # Lettering sits on a plain light background (balloon or caption).
        patch = gray[y:y + bh, x:x + bw]
        if float(np.percentile(patch, 80)) < 200 or not 0.04 <= float((patch < 128).mean()) <= 0.55:
            continue
        tolerance = max(1.0, 0.10 * row_height)
        series = [(cx[even], top[even]), (cx[even], bottom[even])]
        slope = _row_fit(series, tolerance)
        residual = np.concatenate([np.abs(v - slope * u - np.median(v - slope * u)) for u, v in series])
        if float(np.median(residual)) > tolerance or abs(math.degrees(math.atan(slope))) > 15.0:
            continue
        quality = min(1.0, even.sum() / 9.0) * min(1.0, float(np.ptp(cx[even])) / (7.0 * row_height))
        rows.append({"angle": math.degrees(math.atan(slope)), "quality": max(0.01, quality),
                     "series": series, "tolerance": tolerance,
                     "box": (x, y, bw, bh), "height": row_height, "letters": int(even.sum())})
    return rows


def text_rows(gray: np.ndarray) -> list[dict[str, Any]]:
    """Horizontal text rows of a page, using the ink mask that finds the most of them."""
    return max((_text_rows(mask, gray) for mask in _threshold_variants(gray)), key=len)


def analyze_text_skew(image: np.ndarray, max_abs_angle: float = 12.0) -> dict[str, Any]:
    """Return angle, confidence and diagnostics without modifying the input image."""
    gray = _to_gray(image)
    h, w = gray.shape
    scale = min(1.0, 1600.0 / max(h, w))
    if scale < 1.0:
        gray = cv2.resize(gray, (max(32, int(round(w * scale))), max(32, int(round(h * scale)))),
                          interpolation=cv2.INTER_AREA)

    all_rows = text_rows(gray)

    if len(all_rows) < MIN_TEXT_LINES:
        return {
            "angle": 0.0, "confidence": 0.0, "text_lines": len(all_rows),
            "angles": [round(r["angle"], 3) for r in all_rows], "reason": "insufficient_text_lines",
        }

    angles = np.asarray([r["angle"] for r in all_rows], dtype=np.float64)
    weights = np.asarray([r["quality"] for r in all_rows], dtype=np.float64)
    # Robust consensus: densest ±1.2° cluster, then one common slope for all its rows.
    best_mask = None
    best_weight = -1.0
    for candidate in angles:
        inliers = np.abs(angles - candidate) <= 1.2
        score = float(np.sum(weights[inliers]))
        if score > best_weight:
            best_weight = score
            best_mask = inliers
    assert best_mask is not None
    in_angles, in_weights = angles[best_mask], weights[best_mask]
    chosen = [r for r, inside in zip(all_rows, best_mask) if inside]
    slope = _row_fit([serie for r in chosen for serie in r["series"]],
                     float(np.median([r["tolerance"] for r in chosen])))
    angle = math.degrees(math.atan(slope))

    agreement = float(np.sum(in_weights) / max(1e-8, np.sum(weights)))
    spread = float(np.sqrt(np.average((in_angles - angle) ** 2, weights=in_weights)))
    count_factor = min(1.0, len(in_angles) / 4.0)
    confidence = agreement * count_factor * math.exp(-spread / 1.0)
    confidence = float(np.clip(confidence, 0.0, 0.95))

    if abs(angle) > max_abs_angle:
        return {
            "angle": 0.0, "confidence": 0.0, "text_lines": len(all_rows),
            "angles": [round(float(a), 3) for a in angles], "reason": "angle_out_of_range",
        }
    if len(in_angles) < MIN_TEXT_LINES or confidence < 0.35:
        return {
            "angle": 0.0, "confidence": confidence, "text_lines": len(all_rows),
            "angles": [round(float(a), 3) for a in angles], "reason": "weak_consensus",
        }

    return {
        "angle": round(angle, 3), "confidence": round(confidence, 3),
        "text_lines": len(all_rows), "consensus_lines": int(len(in_angles)),
        "angles": [round(float(a), 3) for a in angles], "spread": round(spread, 3),
        "reason": "ok",
    }
