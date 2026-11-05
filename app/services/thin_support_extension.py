"""Experimental, source-photo-supported extension of truncated thin supports.

Not enabled in the production pipeline. A candidate must start at an existing
narrow downward branch; no scene IDs, reference traces, or geometric warps.
"""

from time import perf_counter
from typing import Any

import cv2
import numpy as np


def extend_thin_supports(
    image_rgb: np.ndarray, prior: np.ndarray, domain: np.ndarray
) -> tuple[np.ndarray, dict[str, Any]]:
    started = perf_counter()
    if (
        image_rgb.dtype != np.uint8
        or image_rgb.shape != (*prior.shape, 3)
        or domain.shape != prior.shape
    ):
        raise ValueError("Source RGB and masks must have identical dimensions")
    prior = np.asarray(prior, bool)
    domain = np.asarray(domain, bool)
    h, w = prior.shape
    lab = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    history = max(12, round(h * 0.02))
    max_extension = max(12, round(h * 0.11))
    max_width = max(7, round(w * 0.008))
    runs = []
    for y in range(h):
        edges = np.diff(np.pad(prior[y].astype(np.int8), (1, 1)))
        starts, ends = np.where(edges == 1)[0], np.where(edges == -1)[0]
        runs.append(
            [(int(x), int(e)) for x, e in zip(starts, ends, strict=True) if 1 <= e - x <= max_width]
        )
    detected = cv2.createLineSegmentDetector().detect(cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY))[
        0
    ]
    lines = [] if detected is None else detected.reshape(-1, 4)
    candidates = []
    added = np.zeros_like(prior)
    for y in range(history + 1, h - 5):
        for left, right in runs[y]:
            x = (left + right - 1) / 2
            if not domain[y, round(x)]:
                continue
            # An actual endpoint, not every row on a leg.
            if any(abs((run_left + r - 1) / 2 - x) <= 3 for run_left, r in runs[y + 1]):
                continue
            trace = [(y, x, right - left)]
            for py in range(y - 1, y - history, -1):
                nearby = [
                    (run_left, r)
                    for run_left, r in runs[py]
                    if abs((run_left + r - 1) / 2 - trace[-1][1]) <= 3
                ]
                if not nearby:
                    break
                run_left, r = min(nearby, key=lambda t: abs((t[0] + t[1] - 1) / 2 - trace[-1][1]))
                trace.append((py, (run_left + r - 1) / 2, r - run_left))
            if len(trace) < history * 0.85:
                continue
            ty, tx, tw = np.array(trace).T
            slope, intercept = np.polyfit(ty, tx, 1)
            if abs(slope) > 0.65 or np.max(np.abs(tx - (slope * ty + intercept))) > 1.8:
                continue
            # Refine direction with source edges that cross the anchored branch.
            supports = []
            for x1, y1, x2, y2 in lines:
                if abs(y2 - y1) < history * 2:
                    continue
                ls = float((x2 - x1) / (y2 - y1))
                li = float(x1 - ls * y1)
                if (
                    abs(ls - slope) > 0.12
                    or max(y1, y2) < y + history
                    or min(y1, y2) > y - history / 2
                ):
                    continue
                residual = abs(ls * y + li - x)
                if residual <= max_width / 2 + 2:
                    supports.append((residual, ls, li))
            pairs = []
            for i, (_, sa, ia) in enumerate(supports):
                for _, sb, ib in supports[i + 1 :]:
                    separation = abs((sa - sb) * y + ia - ib)
                    if 2 <= separation <= max_width and abs(sa - sb) < 0.045:
                        center = ((sa + sb) * y + ia + ib) / 2
                        pairs.append((abs(center - x), (sa + sb) / 2, (ia + ib) / 2))
            if not pairs:
                continue
            _, slope, intercept = min(pairs)
            width = min(max_width, max(1, round(float(np.median(tw)))))
            center_colors = lab[ty.astype(int), np.rint(tx).astype(int)]
            color = np.median(center_colors, axis=0)
            palette = center_colors[:: max(1, len(center_colors) // 8)]
            offsets = max(5, width + 3)
            side_a = lab[ty.astype(int), np.rint(tx - offsets).astype(int).clip(0, w - 1)]
            side_b = lab[ty.astype(int), np.rint(tx + offsets).astype(int).clip(0, w - 1)]
            if (
                min(
                    np.median(np.linalg.norm(center_colors - side_a, axis=1)),
                    np.median(np.linalg.norm(center_colors - side_b, axis=1)),
                )
                < 15
            ):
                continue
            pixels = []
            points = []
            missing = 0
            stop_reason = "limit"
            for py in range(y + 1, min(h, y + max_extension + 1)):
                prediction = slope * py + intercept
                if not 8 <= prediction < w - 8:
                    break
                xs = np.arange(round(prediction) - 2, round(prediction) + 3)
                errors = np.min(
                    np.linalg.norm(lab[py, xs, None, :] - palette[None, :, :], axis=2), axis=1
                )
                px = int(xs[np.argmin(errors)])
                if not domain[py, px] or prior[py, px]:
                    stop_reason = "domain" if not domain[py, px] else "existing_mask"
                    break
                c = lab[py, px]
                contrast = min(
                    np.linalg.norm(c - lab[py, max(0, px - offsets)]),
                    np.linalg.norm(c - lab[py, min(w - 1, px + offsets)]),
                )
                if errors.min() > 32 or contrast < 14:
                    missing += 1
                    if missing >= 2:
                        stop_reason = "source_evidence"
                        break
                    continue
                missing = 0
                # Only compatible source pixels, never dilate the line rectangle.
                for q in range(max(0, px - width // 2), min(w, px + width // 2 + 1)):
                    if domain[py, q] and np.linalg.norm(lab[py, q] - color) < 32:
                        pixels.append((py, q))
                points.append((py, px))
            if len(points) < 6:
                continue
            for py, px in pixels:
                added[py, px] = True
            candidates.append(
                {
                    "start": [round(x, 2), y],
                    "end": [points[-1][1], points[-1][0]],
                    "rows": len(points),
                    "width": width,
                    "sourceEdgeDirection": bool(supports),
                    "stopReason": stop_reason,
                }
            )
    return prior | added, {
        "method": "experimental anchored thin endpoint extension",
        "candidates": candidates,
        "addedPixels": int((added & ~prior).sum()),
        "milliseconds": round((perf_counter() - started) * 1000, 2),
        "productionEnabled": False,
    }
