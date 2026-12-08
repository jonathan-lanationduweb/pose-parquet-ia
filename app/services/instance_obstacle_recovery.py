"""Strict semantic instance proposals for OFFLINE RTMDet evaluation only."""

from __future__ import annotations

from time import perf_counter
from typing import Any

import cv2
import numpy as np

Array = np.ndarray[Any, Any]
ALLOWED_CLASSES = frozenset({"chair", "couch", "bed", "dining table", "potted plant"})


def gate_instances(
    instances: list[dict[str, Any]], rgb: Array, floor: Array, foreground: Array
) -> dict[str, Any]:
    start = perf_counter()
    f = floor.astype(bool)
    fg = foreground.astype(bool)
    accepted = np.zeros_like(f)
    rows = []
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    edges = cv2.dilate(cv2.Canny(gray, 70, 150), np.ones((3, 3), np.uint8)) > 0
    for instance in sorted(instances, key=lambda r: r["score"], reverse=True):
        mask = instance["mask"].astype(bool)
        if mask.shape != floor.shape:
            raise ValueError("Source mask dimensions differ")
        area = int(mask.sum())
        floor_pixels = int((mask & f).sum())
        known = int((mask & fg).sum())
        new = mask & f & ~fg & ~accepted
        added = int(new.sum())
        reasons = []
        boundary = (
            cv2.morphologyEx(mask.astype("uint8"), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
            > 0
        )
        edge_support = float((boundary & edges).sum() / max(1, boundary.sum()))
        ys, xs = np.nonzero(mask)
        box = instance["bbox"]
        valid_box = (
            len(box) == 4
            and np.isfinite(box).all()
            and 0 <= box[0] < box[2] <= mask.shape[1]
            and 0 <= box[1] < box[3] <= mask.shape[0]
        )
        if not valid_box:
            reasons.append("INVALID_SOURCE_BBOX")
        overlap = known / max(1, area)
        add_ratio = added / max(1, int(f.sum()))
        if instance["className"] not in ALLOWED_CLASSES:
            reasons.append("CLASS_NOT_ALLOWED")
        if not np.isfinite(instance["score"]) or instance["score"] < 0.60:
            reasons.append("LOW_CLASS_SCORE")
        if area < 12 or floor_pixels < 12 or floor_pixels / max(1, area) < 0.01:
            reasons.append("NO_FLOOR_CONTACT")
        if added < 4:
            reasons.append("NO_NEW_FLOOR_PROTECTION")
        if area > mask.size * 0.45 or add_ratio > 0.15:
            reasons.append("EXCESSIVE_REGION")
        if edge_support < 0.25:
            reasons.append("NO_EDGE_SUPPORT")
        if overlap < 0.05 and (instance["score"] < 0.8 or edge_support < 0.4):
            reasons.append("UNSEEN_INSTANCE_NEEDS_STRONGER_SUPPORT")
        if int(((accepted | mask) & f & ~fg).sum()) / max(1, int(f.sum())) > 0.18:
            reasons.append("CUMULATIVE_BUDGET")
        decision = "REJECT" if reasons else "ACCEPT"
        if decision == "ACCEPT":
            accepted |= mask
        rows.append(
            {
                "id": instance["id"],
                "classId": instance["classId"],
                "className": instance["className"],
                "score": instance["score"],
                "bbox": box,
                "area": area,
                "floorPixels": floor_pixels,
                "foregroundOverlap": overlap,
                "addedFloorPixels": added,
                "additionalFloorRatio": add_ratio,
                "floorContact": floor_pixels,
                "edgeSupport": edge_support,
                "position": [float(xs.mean() / mask.shape[1]), float(ys.mean() / mask.shape[0])]
                if area
                else None,
                "decision": decision,
                "reasons": reasons,
            }
        )
    fusion_start = perf_counter()
    recovered = fg | accepted
    fusion_ms = (perf_counter() - fusion_start) * 1000
    return {
        "accepted": accepted,
        "recovered": recovered,
        "instances": rows,
        "gateMs": (perf_counter() - start) * 1000,
        "fusionMs": fusion_ms,
        "addedFloorPixels": int((accepted & f & ~fg).sum()),
        "additionalPreservedRatio": int((accepted & f & ~fg).sum()) / max(1, int(f.sum())),
    }
