"""PyMatting ROI experiment only. Never imported by the production application."""

from __future__ import annotations

from time import perf_counter
from typing import Any

import numpy as np

from app.services.edge_compositing import Array


def local_pymatting(edge: dict[str, Any]) -> tuple[Array, dict[str, Any]]:
    """Optional evaluation-only solver: at most four 96x96 ROIs, never a full photo."""
    imported = perf_counter()
    from pymatting import estimate_alpha_cf  # type: ignore[import-not-found]

    import_ms = (perf_counter() - imported) * 1000
    start = perf_counter()
    policy = edge["policy"]
    h, w = edge["alpha"].shape
    candidates = edge["band"] & (edge["gradient"] > 0.045) & ~edge["thinLock"]
    ys, xs = np.nonzero(candidates)
    importance = np.abs(edge["alpha"][ys, xs] - edge["current"][ys, xs]) + edge["gradient"][ys, xs]
    order = np.argsort(importance)[::-1]
    taken = np.zeros((h, w), bool)
    alpha = edge["current"].copy()
    rois = []
    for pos in order:
        y, x = int(ys[pos]), int(xs[pos])
        if taken[y, x]:
            continue
        half = policy.roi_side // 2
        x0, y0 = (
            max(0, min(w - policy.roi_side, x - half)),
            max(0, min(h - policy.roi_side, y - half)),
        )
        x1, y1 = min(w, x0 + policy.roi_side), min(h, y0 + policy.roi_side)
        sl = np.s_[y0:y1, x0:x1]
        tri = edge["trimap"][sl].astype(np.float64) / 255
        unknown = edge["band"][sl].copy()
        # Tile borders are fixed anchors; never publish a tile seam.
        unknown[:4] = unknown[-4:] = False
        unknown[:, :4] = unknown[:, -4:] = False
        tri[edge["band"][sl]] = edge["current"][sl][edge["band"][sl]] >= 0.5
        tri[unknown] = 0.5
        if unknown.sum() < 8 or not (tri == 0).any() or not (tri == 1).any():
            taken[sl] = True
            continue
        clock = perf_counter()
        try:
            solved = estimate_alpha_cf(
                edge["sourceLinear"][sl].astype(np.float64),
                tri,
                cg_kwargs={"maxiter": 150, "rtol": 1e-5},
            )
            if not np.isfinite(solved).all():
                raise ValueError("Nonfinite local matte")
            valid = unknown & edge["reliable"][sl]
            alpha[sl][valid] = solved[valid]
            status = "SOLVED"
        except (ValueError, RuntimeError) as exc:
            status = type(exc).__name__
        rois.append(
            {
                "box": [x0, y0, x1, y1],
                "unknownPixels": int(unknown.sum()),
                "ms": (perf_counter() - clock) * 1000,
                "status": status,
            }
        )
        taken[sl] = True
        if len(rois) >= policy.max_rois:
            break
    alpha[edge["thinLock"]] = edge["current"][edge["thinLock"]]
    return alpha, {
        "importMs": import_ms,
        "mattingMs": (perf_counter() - start) * 1000,
        "rois": rois,
        "fullPhotoMatting": False,
    }
