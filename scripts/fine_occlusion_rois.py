"""Fine Occlusion V1 — ROI definitions and local references (SOURCE pixel coordinates).

    python -m scripts.fine_occlusion_rois

References are NOT human ground truth. Provenance per ROI (references/<scene>/<roi>.json):
  * ASSISTANT_TRACED_USER_ACCEPTED: contours traced on the photo by the assistant and accepted by
    the user for application (petite-piece `contourPolicy: source-traced`,
    docs/source-traced-contours.md). Measured ~2-3 px wider than the real legs in places.
  * ASSISTANT_GRABCUT_UNVERIFIED: classical GrabCut (OpenCV) in a small ROI, initialised by a
    hand-placed hint rectangle; independent of OneFormer / foreground V5 / the compositor tested.
  * ASSISTANT_POLYGON_UNVERIFIED: polygon read by the assistant on a 4x zoom (low contrast).
The low-contrast wooden coffee table of premibel-entree has no reliable reference (excluded).
A human annotation saved by tools/fine-occlusion-roi.html (references/<scene>/<roi>.human.png)
replaces the assistant reference automatically in scripts.fine_occlusion_report.
Label image: 255 FOREGROUND, 0 FLOOR, 128 UNCERTAIN (1 px each side of the contour). Pixels
outside the floor coverage of the evaluated scene are ignored for FLOOR at evaluation time.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "review/fine-occlusion-v1/references"
CAPTURES = ROOT / "review/fine-occlusion-v1/captures"

# kind: THIN_LEG, CONTACT, RUG_EDGE, SMALL_OBJECT, TRANSPARENT (classified apart, not a main
# criterion)
ROIS: dict[str, list[dict[str, Any]]] = {
    "petite-piece": [
        {
            "id": "P1-chaise-pied-avant-droit",
            "kind": "THIN_LEG",
            "box": [610, 880, 690, 1040],
            "traced": True,
        },
        {
            "id": "P2-chaise-pied-avant-gauche",
            "kind": "THIN_LEG",
            "box": [480, 840, 560, 985],
            "traced": True,
        },
        {
            "id": "P3-bureau-pied-avant",
            "kind": "THIN_LEG",
            "box": [780, 860, 850, 1010],
            "traced": True,
        },
        {
            "id": "P4-chaise-pied-droit",
            "kind": "THIN_LEG",
            "box": [705, 820, 755, 935],
            "traced": True,
        },
        {
            "id": "P5-chaise-pied-arriere-centre",
            "kind": "THIN_LEG",
            "box": [605, 820, 640, 895],
            "traced": True,
        },
        {
            "id": "P6-radiateur-tuyaux",
            "kind": "CONTACT",
            "box": [1390, 895, 1440, 955],
            "traced": True,
        },
    ],
    "salle-a-manger-meublee": [
        {
            "id": "S1-pied-chaise-gauche",
            "kind": "THIN_LEG",
            "box": [320, 460, 380, 580],
            "hint": [335, 460, 364, 566],
        },
        {
            "id": "S2-pied-chaise-centre",
            "kind": "THIN_LEG",
            "box": [450, 530, 510, 640],
            "hint": [463, 530, 497, 634],
        },
        {
            "id": "S3-pieds-paire",
            "kind": "THIN_LEG",
            "box": [575, 500, 625, 600],
            "hint": [578, 500, 614, 598],
        },
        {
            "id": "S4-pied-chaise-droit",
            "kind": "THIN_LEG",
            "box": [715, 540, 790, 680],
            "hint": [722, 540, 768, 670],
        },
        {
            "id": "S5-pied-table-sabot",
            "kind": "CONTACT",
            "box": [615, 600, 675, 730],
            "hint": [624, 600, 662, 726],
        },
    ],
    "premibel-chambre": [
        {
            "id": "C1-sac",
            "kind": "CONTACT",
            "box": [130, 750, 200, 860],
            "hint": [130, 750, 200, 854],
        },
        # white bed base on a light floor: GrabCut fails (low contrast) -> polygon read on a 4x zoom
        {
            "id": "C2-socle-lit",
            "kind": "CONTACT",
            "box": [470, 490, 590, 570],
            "poly": [[470, 488], [592, 488], [592, 519], [541, 561], [533, 562], [470, 541]],
        },
        {
            "id": "C3-coussin-sol",
            "kind": "SMALL_OBJECT",
            "box": [620, 540, 780, 640],
            "hint": [627, 544, 773, 633],
        },
        {
            "id": "C4-lanterne-verre",
            "kind": "TRANSPARENT",
            "box": [110, 380, 200, 460],
            "hint": [112, 380, 196, 446],
        },
        {
            "id": "C5-pouf-contact",
            "kind": "CONTACT",
            "box": [380, 760, 450, 870],
            "poly": [
                [378, 758],
                [440, 758],
                [439, 772],
                [437, 785],
                [431, 796],
                [421, 806],
                [406, 815],
                [378, 825],
            ],
        },
        {
            "id": "C6-chaussures",
            "kind": "SMALL_OBJECT",
            "box": [600, 640, 750, 730],
            "hint": [607, 644, 742, 728],
        },
    ],
    "premibel-entree": [
        # GrabCut took a floor triangle above the rug's upper-right edge: excluded by a polygon.
        {
            "id": "E1-bord-tapis",
            "kind": "RUG_EDGE",
            "box": [150, 540, 320, 600],
            "hint": [150, 540, 314, 592],
            "exclude": [[228, 538], [322, 538], [322, 584]],
        },
        {
            "id": "E3-pot-plante",
            "kind": "CONTACT",
            "box": [140, 440, 235, 505],
            "hint": [143, 440, 228, 501],
        },
    ],
    "bureau-vide": [],
}


def photo(scene: str) -> np.ndarray:
    img = cv2.imread(str(CAPTURES / "user-import" / scene / "current-photo.png"))
    if img is None:
        raise FileNotFoundError(scene)
    return img


def coverage(scene: str) -> np.ndarray:
    cov = cv2.imread(str(CAPTURES / "user-import" / scene / "current-coverage.png"), 0)
    if cov is None:
        raise FileNotFoundError(scene)
    return cov


def traced_mask(scene: str, w: int, h: int) -> np.ndarray:
    data = json.loads((ROOT / f"web/data/scenes/{scene}.json").read_text(encoding="utf-8"))
    mask = np.zeros((h, w), np.uint8)
    for o in data["occluders"]:
        if o.get("contourPolicy") != "source-traced":
            continue
        pts = np.array([[p["x"] * w * 16, p["y"] * h * 16] for p in o["polygon"]], np.int32)
        cv2.fillPoly(mask, [pts], 255, lineType=cv2.LINE_8, shift=4)
    return mask


def grabcut(img: np.ndarray, box: list[int], hint: list[int], pad: int = 12) -> np.ndarray:
    h, w = img.shape[:2]
    X0, Y0 = max(0, box[0] - pad), max(0, box[1] - pad)
    X1, Y1 = min(w, box[2] + pad), min(h, box[3] + pad)
    crop = img[Y0:Y1, X0:X1]
    m = np.full(crop.shape[:2], cv2.GC_BGD, np.uint8)
    hx0, hy0, hx1, hy1 = hint[0] - X0, hint[1] - Y0, hint[2] - X0, hint[3] - Y0
    # Objects continuing above the ROI keep a probable-foreground column up to the crop top.
    if hint[1] <= box[1]:
        hy0 = 0
    m[max(0, hy0 - 8) : hy1 + 8, max(0, hx0 - 8) : hx1 + 8] = cv2.GC_PR_BGD
    m[hy0:hy1, hx0:hx1] = cv2.GC_PR_FGD
    bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
    cv2.grabCut(crop, m, None, bgd, fgd, 6, cv2.GC_INIT_WITH_MASK)  # type: ignore[call-overload]
    fg = np.isin(m, [cv2.GC_FGD, cv2.GC_PR_FGD]).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(fg, connectivity=8)
    keep = np.zeros_like(fg)
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] >= 12:
            keep[lab == i] = 1
    # fill small holes
    inv = 1 - keep
    n2, lab2, st2, _ = cv2.connectedComponentsWithStats(inv, connectivity=4)
    for i in range(1, n2):
        if st2[i, cv2.CC_STAT_AREA] < 25:
            keep[lab2 == i] = 1
    out = np.zeros((h, w), np.uint8)
    out[Y0:Y1, X0:X1] = keep * 255
    return out


def labels(fg: np.ndarray, box: list[int]) -> np.ndarray:
    x0, y0, x1, y1 = box
    f = (fg[y0:y1, x0:x1] > 127).astype(np.uint8)
    k = np.ones((3, 3), np.uint8)
    edge = np.bitwise_xor(cv2.dilate(f, k), cv2.erode(f, k))
    lab = np.where(f > 0, 255, 0).astype(np.uint8)
    lab[edge > 0] = 128
    return lab


def main() -> None:
    sheet_rows = []
    for scene, rois in ROIS.items():
        if not rois:
            continue
        img = photo(scene)
        h, w = img.shape[:2]
        traced = traced_mask(scene, w, h) if any(r.get("traced") for r in rois) else None
        (OUT / scene).mkdir(parents=True, exist_ok=True)
        for r in rois:
            if r.get("traced"):
                assert traced is not None
                fg, prov = traced, "ASSISTANT_TRACED_USER_ACCEPTED"
            elif r.get("poly"):
                fg = np.zeros((h, w), np.uint8)
                cv2.fillPoly(fg, [np.array(r["poly"], np.int32)], 255)
                prov = "ASSISTANT_POLYGON_UNVERIFIED"
            else:
                fg, prov = grabcut(img, r["box"], r["hint"]), "ASSISTANT_GRABCUT_UNVERIFIED"
                if r.get("exclude"):
                    cv2.fillPoly(fg, [np.array(r["exclude"], np.int32)], 0)
            lab = labels(fg, r["box"])
            cv2.imwrite(str(OUT / scene / f"{r['id']}.png"), lab)
            meta = {
                **r,
                "scene": scene,
                "provenance": prov,
                "human": False,
                "sourceSize": [w, h],
                "counts": {
                    "foreground": int((lab == 255).sum()),
                    "floor": int((lab == 0).sum()),
                    "uncertain": int((lab == 128).sum()),
                },
            }
            (OUT / scene / f"{r['id']}.json").write_text(
                json.dumps(meta, indent=1), encoding="utf-8"
            )
            x0, y0, x1, y1 = r["box"]
            vis = img[y0:y1, x0:x1].copy()
            vis[lab == 255] = (vis[lab == 255] * 0.5 + np.array([255, 0, 255]) * 0.5).astype(
                np.uint8
            )
            vis[lab == 128] = (0, 255, 255)
            z = 3
            vis = cv2.resize(vis, None, fx=z, fy=z, interpolation=cv2.INTER_NEAREST)
            src = cv2.resize(img[y0:y1, x0:x1], None, fx=z, fy=z, interpolation=cv2.INTER_NEAREST)
            sheet_rows.append((r["id"], np.hstack([src, vis])))
            print(scene, r["id"], prov, meta["counts"])
    for name, im in sheet_rows:
        cv2.imwrite(str(OUT / f"_check-{name}.png"), im)


if __name__ == "__main__":
    main()
