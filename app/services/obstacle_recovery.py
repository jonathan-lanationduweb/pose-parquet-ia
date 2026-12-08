"""Photo-only obstacle recovery gates. No model imports and no production hook."""

from __future__ import annotations

import math
from time import perf_counter
from typing import Any

import cv2
import numpy as np

Array = np.ndarray[Any, Any]


def automatic_signals(rgb: Array, floor: Array, foreground: Array) -> dict[str, Any]:
    """Deterministic proposals from source pixels/masks only: no ID or GT input."""
    h, w = floor.shape
    scale = min(1.0, 640 / max(h, w))
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    small = cv2.resize(rgb, size)
    f = cv2.resize(floor.astype("uint8"), size, interpolation=cv2.INTER_NEAREST) > 0
    g = cv2.resize(foreground.astype("uint8"), size, interpolation=cv2.INTER_NEAREST) > 0
    gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(gray, 70, 150)
    dx = cv2.Sobel(gray, cv2.CV_32F, 1, 0)
    dy = cv2.Sobel(gray, cv2.CV_32F, 0, 1)
    vertical = (np.abs(dx) > np.abs(dy) * 1.5) & (np.abs(dx) > 70)
    useful = cv2.dilate(f.astype("uint8"), np.ones((25, 25), np.uint8)) > 0
    boundary = (
        cv2.morphologyEx(g.astype("uint8"), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0
    )
    complexity = (edges > 0) & boundary & useful
    missing = (
        vertical & useful & ~cv2.erode(g.astype("uint8"), np.ones((3, 3), np.uint8)).astype(bool)
    )
    joined = cv2.morphologyEx(missing.astype("uint8"), cv2.MORPH_CLOSE, np.ones((7, 3), np.uint8))
    count, labels, stats, centers = cv2.connectedComponentsWithStats(joined)
    near = cv2.distanceTransform((~g).astype("uint8"), cv2.DIST_L2, 3)
    candidates = []
    for label in range(1, count):
        x, y, bw, bh, area = stats[label]
        cx, cy = centers[label]
        if area < 5 or bh < 6 or bh > size[1] * 0.7 or bw > size[0] * 0.5:
            continue
        # Very wide line/stripe components and tiny joints are poor targets.
        if bw > bh * 5:
            continue
        proximity = float(near[min(size[1] - 1, round(cy)), min(size[0] - 1, round(cx))])
        score = float(bh * math.sqrt(area) / (1 + bw / bh)) * (1.3 if proximity < 12 else 1.0)
        candidates.append(
            (
                score,
                [float(cx / scale), float(cy / scale)],
                [
                    max(0, int((x - 12) / scale)),
                    max(0, int((y - 12) / scale)),
                    min(w, int((x + bw + 12) / scale)),
                    min(h, int((y + bh + 12) / scale)),
                ],
                proximity,
            )
        )
    candidates.sort(key=lambda x: x[0], reverse=True)
    selected: list[tuple[float, list[float], list[int], float]] = []
    balanced = (
        [c for c in candidates if c[3] < 12][:4]
        + [c for c in candidates if c[3] >= 12][:4]
        + candidates
    )
    for c in balanced:
        if all(math.dist(c[1], a[1]) > max(w, h) * 0.035 for a in selected):
            selected.append(c)
        if len(selected) == 8:
            break
    edge_count = int(((edges > 0) & f).sum())
    complex_count = int(complexity.sum())
    # This gate can skip an empty, low-complexity photo; floor texture alone
    # is insufficient to require the expensive second source.
    foreground_floor = int((g & f).sum())
    fraction = foreground_floor / max(1, int(f.sum()))
    run = bool(complex_count >= 150 and fraction > 0.06 and len(selected) >= 2)
    return {
        "decision": "RUN_RECOVERY" if run else "SKIP_RECOVERY",
        "needsObstacleRecovery": run,
        "reasons": {
            "complexBoundaryPixels": complex_count,
            "floorEdgePixels": edge_count,
            "existingForegroundFloorRatio": fraction,
            "verticalRoiCount": len(selected),
        },
        "rois": [c[2] for c in selected],
        "points": [c[1] for c in selected],
        "source": "RGB edges + floor domain + existing foreground; no GT/IDs",
        "confidenceKind": "heuristic, not calibrated",
    }


def point_grid(
    floor: Array, signals: dict[str, Any], strategy: str
) -> list[tuple[float, float, int]]:
    h, w = floor.shape
    if strategy == "global":
        return [
            (float(x), float(y), 0)
            for y in np.linspace(0.1 * h, 0.9 * h, 4)
            for x in np.linspace(0.1 * w, 0.9 * w, 4)
        ]
    if strategy == "floor":
        # Include the lower half for a useful but not scene-labelled restriction.
        points = [
            (float(x), float(y), 0)
            for y in np.linspace(0.45 * h, 0.95 * h, 5)
            for x in np.linspace(0.06 * w, 0.94 * w, 6)
            if floor[min(h - 1, int(y)), min(w - 1, int(x))]
        ]
        return points[:: max(1, math.ceil(len(points) / 16))][:16]
    if strategy != "targeted":
        raise ValueError("Unknown point strategy")
    base = signals["points"]
    # Two shifted observations share the same full-image embedding.
    return [
        (min(w - 1.0, x + offset), min(h - 1.0, y + offset), observation)
        for observation, offset in [(0, 0.0), (1, 3.0)]
        for x, y in base
    ]


def metric_context(rgb: Array, foreground: Array) -> tuple[Array, Array, Array, Array]:
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    edge = cv2.dilate(cv2.Canny(gray, 70, 150), np.ones((3, 3), np.uint8)) > 0
    dx = cv2.Sobel(gray, cv2.CV_32F, 1, 0)
    dy = cv2.Sobel(gray, cv2.CV_32F, 0, 1)
    vertical = (np.abs(dx) > np.abs(dy) * 1.4) & edge
    dist = cv2.distanceTransform((~foreground.astype(bool)).astype("uint8"), cv2.DIST_L2, 3)
    return edge, vertical, dist, cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)


def proposal_metrics(
    mask: Array,
    rgb: Array,
    floor: Array,
    foreground: Array,
    context: tuple[Array, Array, Array, Array] | None = None,
) -> dict[str, Any]:
    h, w = mask.shape
    area = int(mask.sum())
    ys, xs = np.nonzero(mask)
    if not area:
        return {"area": 0}
    x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    fg: Array = foreground.astype(bool)
    f: Array = floor.astype(bool)
    add = mask & f & ~fg
    bound = (
        cv2.morphologyEx(mask.astype("uint8"), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0
    )
    if context is None:
        context = metric_context(rgb, foreground)
    edge, vertical, dist, lab = context
    ring = (cv2.dilate(mask.astype("uint8"), np.ones((9, 9), np.uint8)) > 0) & ~mask & f & ~fg
    delta = (lab[mask].mean(0) - lab[ring].mean(0)) if ring.any() else np.zeros(3)
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype("uint8"))
    pieces = stats[1:, cv2.CC_STAT_AREA] if count > 1 else np.array([])
    return {
        "area": area,
        "bbox": [x0, y0, x1, y1],
        "floorOverlap": int((mask & f).sum()) / area,
        "existingForegroundOverlap": int((mask & fg).sum()) / area,
        "addedFloorPixels": int(add.sum()),
        "addedFloorRatio": int(add.sum()) / max(1, int(f.sum())),
        "floorAreaRatio": int((mask & f).sum()) / max(1, int(f.sum())),
        "edgeSupport": float((edge & bound).sum() / max(1, bound.sum())),
        "verticalBoundaryRatio": float((vertical & bound).sum() / max(1, (edge & bound).sum())),
        "foregroundDistancePx": float(dist[mask].min()),
        "position": [float(xs.mean() / w), float(ys.mean() / h)],
        "fragmentation": int((pieces >= 4).sum()),
        "largestComponentFraction": float(pieces.max() / area) if len(pieces) else 0.0,
        "aspectRatio": max(x1 - x0, y1 - y0) / max(1, min(x1 - x0, y1 - y0)),
        "labDifference": delta.tolist(),
        "floorBoundaryContact": int((bound & f).sum()),
    }


def gate_proposals(
    proposals: list[dict[str, Any]],
    rgb: Array,
    floor: Array,
    foreground: Array,
    budget: float = 0.03,
    deadline: float | None = None,
) -> dict[str, Any]:
    """Never OR every SAM mask. Conservative, explainable experiment gate."""
    started = perf_counter()
    fg: Array = foreground.astype(bool)
    accepted = np.zeros_like(fg)
    rows = []

    # Compute consensus between genuinely distinct prompt observations, not
    # three output alternatives of the same point treated as three witnesses.
    def timeout_result() -> dict[str, Any]:
        return {
            "accepted": np.zeros_like(fg),
            "recovered": fg.copy(),
            "fusionMs": 0.0,
            "gateMs": (perf_counter() - started) * 1000,
            "additionalPreservedRatio": 0.0,
            "timedOut": True,
            "proposals": [
                {
                    "id": p["id"],
                    "decision": "REJECT",
                    "reasons": ["RECOVERY_TIMEOUT"],
                    "predictedIoU": p["iou"],
                    "stability": p["stability"],
                    "observation": p["observation"],
                    "metricsComplete": False,
                }
                for p in proposals
            ],
        }

    if deadline is not None and perf_counter() >= deadline:
        return timeout_result()
    context = metric_context(rgb, fg)
    for p in proposals:
        if deadline is not None and perf_counter() >= deadline:
            return timeout_result()
        p["metrics"] = proposal_metrics(p["mask"], rgb, floor, fg, context)
    order = sorted(
        range(len(proposals)),
        key=lambda i: (
            proposals[i]["metrics"].get("existingForegroundOverlap", 0),
            proposals[i]["iou"],
        ),
        reverse=True,
    )
    for index in order:
        if deadline is not None and perf_counter() >= deadline:
            return timeout_result()
        p = proposals[index]
        m = p["metrics"]
        reasons = []
        consensus = 0
        if m["area"]:
            for q in proposals:
                if q is p or q["observation"] == p["observation"]:
                    continue
                qm = q["metrics"]
                if not qm["area"] or min(m["area"], qm["area"]) / max(m["area"], qm["area"]) < 0.7:
                    continue
                aa, bb = m["bbox"], qm["bbox"]
                x0, y0 = max(aa[0], bb[0]), max(aa[1], bb[1])
                x1, y1 = min(aa[2], bb[2]), min(aa[3], bb[3])
                if x1 <= x0 or y1 <= y0:
                    continue
                intersection = int((p["mask"][y0:y1, x0:x1] & q["mask"][y0:y1, x0:x1]).sum())
                union = m["area"] + qm["area"] - intersection
                if intersection / max(1, union) >= 0.7:
                    consensus += 1
        if not m["area"]:
            reasons.append("EMPTY")
        else:
            if p["iou"] < 0.8 or p["stability"] < 0.9:
                reasons.append("MODEL_SCORE_OR_STABILITY")
            if m["addedFloorPixels"] < 8:
                reasons.append("NO_USEFUL_ADDITION")
            if m["floorAreaRatio"] > 0.12:
                reasons.append("LARGE_FLOOR_REGION")
            if m["addedFloorRatio"] > budget:
                reasons.append("SINGLE_PROPOSAL_BUDGET")
            if m["floorOverlap"] < 0.02:
                reasons.append("NO_FLOOR_CONTACT_WALL_OR_FRAME")
            if m["aspectRatio"] > 18:
                reasons.append("LONG_STRIPE_JOINT_OR_SKIRTING")
            if m["edgeSupport"] < 0.25:
                reasons.append("NO_EDGE_SUPPORT_SHADOW_REFLECTION")
            if m["fragmentation"] > 12 or m["largestComponentFraction"] < 0.85:
                reasons.append("FRAGMENTED_PERIODIC_TEXTURE")
            if m["existingForegroundOverlap"] < 0.15:
                if not (
                    consensus
                    and p["iou"] >= 0.9
                    and p["stability"] >= 0.95
                    and m["verticalBoundaryRatio"] >= 0.3
                    and np.linalg.norm(m["labDifference"][1:]) >= 7
                    and m["addedFloorRatio"] <= 0.02
                ):
                    reasons.append("UNSEEDED_OBJECT_INSUFFICIENT_CONSENSUS_OR_FLOOR_REJECTION")
            elif m["foregroundDistancePx"] > 3:
                reasons.append("DISCONNECTED_FROM_EXISTING")
            if (
                int(((accepted | p["mask"]) & floor & ~fg).sum()) / max(1, int(floor.sum()))
                > budget
            ):
                reasons.append("CUMULATIVE_FALSE_POSITIVE_BUDGET")
            if int((p["mask"] & floor & ~fg & ~accepted).sum()) < 8:
                reasons.append("DUPLICATE_OR_NO_INCREMENT")
        decision = "REJECT" if reasons else "ACCEPT"
        if decision == "ACCEPT":
            accepted |= p["mask"]
        rows.append(
            {
                "id": p["id"],
                "decision": decision,
                "reasons": reasons,
                "predictedIoU": p["iou"],
                "stability": p["stability"],
                "observation": p["observation"],
                "consensusCount": consensus,
                **m,
            }
        )
    fusion_started = perf_counter()
    recovered = fg | accepted
    fusion_ms = (perf_counter() - fusion_started) * 1000
    return {
        "accepted": accepted,
        "recovered": recovered,
        "fusionMs": fusion_ms,
        "proposals": rows,
        "gateMs": (perf_counter() - started) * 1000,
        "additionalPreservedRatio": int((accepted & floor & ~fg).sum()) / max(1, int(floor.sum())),
    }
