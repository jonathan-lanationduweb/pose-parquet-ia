"""Foreground Evidence V1 — validation on the other photos (DEV ONLY).

    python -m scripts.foreground_evidence_others

Flag ON `analyse_room` on every other full-resolution room photo and on the 640 px versions of all
photos. Captures the inputs of `recover_foreground` in the same run, then writes per photo the
added pixel count, components and a zoomed montage of every added component (yellow) for visual
review of shadows, parquet joints, plinths, reflections and cables:
review/foreground-evidence-v1/others/{<photo>.png, others.json}.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "review/foreground-evidence-v1/others"
DEV = {"petite-piece", "premibel-chambre", "salle-a-manger-meublee"}


def montage(rgb: np.ndarray, added: np.ndarray, fg: np.ndarray) -> np.ndarray | None:
    n, lab, st, _ = cv2.connectedComponentsWithStats(added.astype(np.uint8), connectivity=8)
    tiles = []
    for c in sorted(range(1, n), key=lambda i: -st[i, cv2.CC_STAT_AREA])[:12]:
        x, y, w, h = st[c, :4]
        p = 12
        x0, y0 = max(0, x - p), max(0, y - p)
        x1, y1 = min(rgb.shape[1], x + w + p), min(rgb.shape[0], y + h + p)
        ph = rgb[y0:y1, x0:x1, ::-1].copy()
        ov = ph.copy()
        ov[fg[y0:y1, x0:x1]] = (ov[fg[y0:y1, x0:x1]] * 0.5 + np.array([255, 0, 0]) * 0.5).astype(
            np.uint8
        )
        ov[lab[y0:y1, x0:x1] == c] = (0, 255, 255)
        k = 160 / max(ph.shape[:2])
        pair = np.hstack([ph, ov])
        pair = cv2.resize(pair, None, fx=k, fy=k, interpolation=cv2.INTER_NEAREST)
        tile = np.zeros((160, 320, 3), np.uint8)
        tile[: pair.shape[0], : pair.shape[1]] = pair[:160, :320]
        cv2.putText(tile, f"{st[c, 4]}px", (3, 155), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 0), 1)
        tiles.append(tile)
    if not tiles:
        return None
    while len(tiles) % 3:
        tiles.append(np.zeros_like(tiles[0]))
    return np.vstack([np.hstack(tiles[i : i + 3]) for i in range(0, len(tiles), 3)])


def main() -> None:
    os.environ.setdefault("PPAI_PLACEMENT_ENGINE_V1", "1")
    os.environ.setdefault("PPAI_EXPERIMENTAL_FLOOR", "1")
    os.environ["PPAI_FOREGROUND_EVIDENCE_V1"] = "1"
    import app.services.foreground_evidence as fe
    from app.services.pipeline import analyse_room

    cap: dict[str, Any] = {}
    orig = fe.recover_foreground

    def wrap(*a: Any) -> Any:
        res = orig(*a)
        cap.update(img=a[0], fg=a[3], added=res[0], report=res[1])
        return res

    fe.recover_foreground = wrap  # type: ignore[assignment]
    images = sorted(p for p in (ROOT / "web/assets/images").glob("room-*.jpg"))
    jobs = [p for p in images if not p.stem.endswith("-640") and p.stem[5:] not in DEV]
    jobs += [p for p in images if p.stem.endswith("-640")]
    OUT.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {}
    for p in jobs:
        cap.clear()
        t0 = time.perf_counter()
        try:
            analyse_room(p.read_bytes())
        except Exception as e:  # noqa: BLE001
            report[p.stem] = {"error": str(e)}
            continue
        ms = round((time.perf_counter() - t0) * 1000)
        if "added" not in cap:
            report[p.stem] = {"status": "no-floor-or-not-applied", "runMs": ms}
            print(p.stem, report[p.stem], flush=True)
            continue
        added, fg = cap["added"], cap["fg"]
        n, _, st, _ = cv2.connectedComponentsWithStats(added.astype(np.uint8), connectivity=8)
        report[p.stem] = {
            "runMs": ms,
            **cap["report"],
            "components": int(n - 1),
            "largest": int(st[1:, 4].max()) if n > 1 else 0,
            "addedShare": round(float(added.sum()) / max(1, int(fg.sum())), 4),
        }
        m = montage(cap["img"], added, fg)
        if m is not None:
            cv2.imwrite(str(OUT / f"{p.stem}.png"), m)
        print(p.stem, report[p.stem], flush=True)
    (OUT / "others.json").write_text(json.dumps(report, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
