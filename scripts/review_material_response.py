"""Review + checks for Material Response V1 from real product captures.

python -m scripts.review_material_response
Inputs: review/material-response-v1/<capture>/<scene>/ (tools/renderer-realism.capture.mjs).
Writes per scene: images, DIFF, debug views (light with its projected vector), crops, and
checks.json (invariants, bounds, determinism, zoom stability, glitter, timings, zones).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path("review/material-response-v1")
PHOTOS = {
    "test-salon": "review/test-salon-roomvo-comparison/source/source.png",
    "bureau-vide": "web/assets/images/room-bureau-vide.jpg",
    "salle-a-manger": "web/assets/images/room-salle-a-manger-meublee.jpg",
    "premibel-chambre": "web/assets/images/room-premibel-chambre.jpg",
}
LAYERS = [("A", "A-realism"), ("B", "B-spec"), ("C", "C-micro"), ("D", "D-aniso"), ("E", "E-full")]
BGR709 = np.array([0.0722, 0.7152, 0.2126])
# Reviewer measurement box for the reference scene only (measurement, never a render input).
NAMED = {
    "test-salon": {
        "pres-de-la-baie": [230, 470, 180, 90],
        "sous-le-canape": [1260, 630, 120, 40],
        "premier-plan-central": [560, 840, 300, 150],
    }
}


def read(path: Path | str, flags: int = cv2.IMREAD_COLOR) -> Any:
    img = cv2.imread(str(path), flags)
    if img is None:
        raise FileNotFoundError(path)
    return img


def lin_lum(img: Any) -> Any:
    c = img.astype(np.float32) / 255
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4) @ BGR709


def label(img: Any, text: str) -> Any:
    out = img.copy()
    cv2.rectangle(out, (0, 0), (min(out.shape[1], 10 + 10 * len(text)), 24), (20, 20, 20), -1)
    cv2.putText(out, text, (5, 17), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (240, 240, 240), 1, cv2.LINE_AA)
    return out


def info(capture: str, sid: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((ROOT / capture / sid / "info.json").read_text())
    return data


def scene_review(sid: str) -> dict[str, Any]:
    out = ROOT / "review" / sid
    out.mkdir(parents=True, exist_ok=True)
    photo = read(PHOTOS[sid])
    cov = read(ROOT / "old" / sid / "coverage.png", 0)
    occ = read(ROOT / "old" / sid / "occlusion.png", 0)
    h, w = cov.shape
    vis: Any = (cov > 127) & (occ < 20)
    img = {k: read(ROOT / c / sid / "frame.png") for k, c in LAYERS}
    img["OLD"] = read(ROOT / "old" / sid / "frame.png")
    res: dict[str, Any] = {}
    # invariants across EVERY capture of this scene
    caps = sorted(p.name for p in ROOT.iterdir() if (p / sid / "info.json").exists())
    hashes = {c: info(c, sid)["hashes"] for c in caps}
    res["geometryMaskInvariant"] = all(
        hashes[c][k] == hashes["old"][k]
        for c in caps
        for k in ("coverage", "occlusion", "projection")
    )
    res["captures"] = len(caps)
    res["pageErrors"] = sum(
        len(info(c, sid)["pageErrors"]) + len(info(c, sid)["consoleErrors"]) for c in caps
    )
    res["fallbackReasons"] = sorted(
        {str(info(c, sid)["presentation"]["fallbackReason"]) for c in caps}
    )
    # determinism / platform / zoom
    full = img["E"]
    res["deterministicRepeat"] = bool(
        np.array_equal(full, read(ROOT / "E-full-repeat" / sid / "frame.png"))
    )
    res["deterministicRedrawAfterProducts"] = bool(
        np.array_equal(full, read(ROOT / "E-full" / sid / "redraw.png"))
    )
    res["mobileIdentical"] = bool(
        np.array_equal(full, read(ROOT / "E-full-mobile" / sid / "frame.png"))
    )
    res["flagOnMarkerEqualsE"] = bool(
        np.array_equal(full, read(ROOT / "flag-on-marker" / sid / "frame.png"))
    )
    res["materialOffEqualsRealismV1"] = bool(
        np.array_equal(img["A"], read(ROOT / "killswitch-material-off" / sid / "frame.png"))
    )
    prev = Path("review/renderer-realism-v1-product-integration")
    res["realismV1UnchangedVsPreviousLot"] = bool(
        np.array_equal(img["A"], read(prev / "new" / sid / "frame.png"))
    )
    res["oldRendererUnchangedVsPreviousLot"] = bool(
        np.array_equal(img["OLD"], read(prev / "current" / sid / "frame.png"))
    )
    # The product renders ONE full-resolution frame; zoom/pan only transform that frame
    # (no re-render), so the material cannot change with zoom or pan. A native low-res
    # capture is not possible here: the engine never downsizes a photo already loaded.
    zoom: dict[str, Any] = {
        "method": "frame reused by zoom/pan (no re-render)",
        "renderSize": [w, h],
    }
    res["zoomStability"] = zoom
    # bounds from debug views
    spec = lin_lum(read(ROOT / "debug-spec" / sid / "frame.png")) / 2  # shader shows spec*2
    rough = read(ROOT / "debug-rough" / sid / "frame.png")[:, :, 1].astype(np.float32) / 255
    normal = read(ROOT / "debug-normal" / sid / "frame.png").astype(np.float32) / 255
    inner = cv2.erode(vis.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    nz = (
        normal[:, :, 0] * 2 - 1
    )  # shader RGB = (n.T, n.B, n.N)*.5+.5 ; OpenCV BGR -> [:, :, 0] = n.N
    res["bounds"] = {
        "specMax": round(float(spec[inner].max()), 4),
        "specMean": round(float(spec[inner].mean()), 4),
        "specP99": round(float(np.percentile(spec[inner], 99)), 4),
        "roughnessMin": round(float(rough[inner].min()), 3),
        "roughnessMax": round(float(rough[inner].max()), 3),
        "normalMinDotN": round(float(nz[inner].min()), 4),
        "finiteFrames": all(bool(np.isfinite(im.astype(np.float32)).all()) for im in img.values()),
    }
    # glitter: fine-scale spec variation relative to the spec level (pixel noise would be high)
    hp = spec - cv2.GaussianBlur(spec, (0, 0), 3)
    lit = inner & (spec > 0.01)
    res["glitterRatio"] = (
        round(float(np.abs(hp[lit]).mean() / max(spec[lit].mean(), 1e-6)), 4) if lit.any() else 0.0
    )
    # light estimate (from the capture diagnostics)
    mr = info("E-full", sid)["presentation"]["realism"]["materialResponse"]
    res["light"] = mr["light"]
    res["timingsGpuDrawMs"] = {
        k: info(c, sid)["gpuDrawMs"]
        for k, c in (("old", "old"), ("realismV1", "A-realism"), ("materialResponseE", "E-full"))
    }
    res["mrGeometryMs"] = mr.get("geometryMs")
    # finishes: change is mostly specular, albedo kept where spec is ~0
    fins = {
        f: read(ROOT / c / sid / "frame.png")
        for f, c in (("MATTE", "finish-matte"), ("SATIN", "E-full"), ("GLOSS", "finish-gloss"))
    }
    nospec = inner & (spec < 0.002)
    res["finishes"] = {
        f: {
            "floorMedianLinLum": round(float(np.median(lin_lum(im)[inner])), 4),
            "meanAbsVsSatinWhereNoSpec": round(
                float(np.abs(im.astype(int) - fins["SATIN"].astype(int)).max(2)[nospec].mean()), 3
            )
            if nospec.any()
            else None,
        }
        for f, im in fins.items()
    }
    # layer DIFFs (luminance x4) and the brick that changes most
    diffs = {}
    for (a, _), (b, _) in zip(LAYERS, LAYERS[1:], strict=False):
        delta = lin_lum(img[b]) - lin_lum(img[a])
        cv2.imwrite(
            str(out / f"diff-{a}-to-{b}.png"),
            np.clip(128 + delta * 4 * 255, 0, 255).astype(np.uint8),
        )
        diffs[f"{a}->{b}"] = {
            "meanAbsLinLum": round(float(np.abs(delta[inner]).mean()), 5),
            "maxGain": round(float(delta[inner].max()), 4),
        }
    res["layerDiffs"] = diffs
    # zones
    zones = {}
    e025 = read(ROOT / "E-share025" / sid / "frame.png")
    for name, (x, y, bw, bh) in NAMED.get(sid, {}).items():
        m = vis[y : y + bh, x : x + bw]
        zones[name] = {
            k: round(float(lin_lum(v[y : y + bh, x : x + bw])[m].mean()), 3)
            for k, v in (
                ("source", photo),
                ("old", img["OLD"]),
                ("A", img["A"]),
                ("E", img["E"]),
                ("E_share025", e025),
            )
        }
    res["zones"] = zones
    res["floorMedianLinLum"] = {
        k: round(float(np.median(lin_lum(v)[inner])), 4)
        for k, v in (("source", photo), ("old", img["OLD"]), ("A", img["A"]), ("E", img["E"]))
    }
    # exports
    for k, im in (
        ("01-source", photo),
        ("02-current-old", img["OLD"]),
        ("03-realism-v1", img["A"]),
        ("04-B-spec", img["B"]),
        ("05-C-micro", img["C"]),
        ("06-D-aniso", img["D"]),
        ("07-E-full", img["E"]),
        ("finish-matte", fins["MATTE"]),
        ("finish-satin", fins["SATIN"]),
        ("finish-gloss", fins["GLOSS"]),
    ):
        cv2.imwrite(str(out / f"{k}.png"), im)
    for d in ("spec", "normal", "rough"):
        cv2.imwrite(str(out / f"debug-{d}.png"), read(ROOT / f"debug-{d}" / sid / "frame.png"))
    dl = read(ROOT / "debug-light" / sid / "frame.png")
    arrow = mr["light"].get("arrowPx")
    if arrow and arrow[0] and arrow[1]:
        p0 = tuple(int(round(v)) for v in arrow[0])
        p1 = tuple(int(round(v)) for v in arrow[1])
        cv2.circle(dl, p0, 9, (0, 255, 255), 2, cv2.LINE_AA)
        cv2.arrowedLine(dl, p0, p1, (0, 255, 255), 3, cv2.LINE_AA, tipLength=0.3)
    cv2.putText(
        dl,
        f"conf {mr['light']['confidence']}  elev {mr['light']['elevationDeg']} deg",
        (12, 40),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.0,
        (0, 255, 255),
        2,
        cv2.LINE_AA,
    )
    cv2.imwrite(str(out / "debug-light.png"), dl)
    # crops: bright area (light centroid), foreground / middle / background, contact, multi-board
    ys = np.nonzero(vis.any(1))[0]
    cw, ch = min(420, w // 2), min(280, h // 3)

    def box(cx: Any, cy: Any) -> tuple[int, int]:
        return int(np.clip(cx - cw // 2, 0, w - cw)), int(np.clip(cy - ch // 2, 0, h - ch))

    def depth(f: float) -> tuple[int, int]:
        y = int(ys.min() + (ys.max() - ys.min()) * f)
        xs = np.nonzero(vis[y])[0]
        return int(np.median(xs)), y

    dist = cv2.distanceTransform((occ < 128).astype(np.uint8), cv2.DIST_L2, 5)
    near = np.where(vis & (dist < 25), 1.0, 0.0)
    nc = cv2.GaussianBlur(near.astype(np.float32), (0, 0), 30)
    centroid = mr["light"].get("centroidPx") or list(depth(0.3))
    boxes = {
        "bright-area": box(*centroid),
        "foreground": box(*depth(0.85)),
        "middle": box(*depth(0.45)),
        "background-grazing": box(*depth(0.05)),
        "contact": box(*np.unravel_index(np.argmax(nc), nc.shape)[::-1]),
        "many-boards": box(*depth(0.6)),
    }
    for name, (x, y) in boxes.items():
        tiles = [
            label(im[y : y + ch, x : x + cw], t)
            for t, im in (("SOURCE", photo), ("REALISM V1", img["A"]), ("MATERIAL E", img["E"]))
        ]
        cv2.imwrite(str(out / f"crop-{name}.jpg"), np.hstack(tiles), [cv2.IMWRITE_JPEG_QUALITY, 92])
    res["cropBoxes"] = {k: [x, y, cw, ch] for k, (x, y) in boxes.items()}
    return res


def main() -> None:
    checks = {sid: scene_review(sid) for sid in PHOTOS}
    (ROOT / "checks.json").write_text(json.dumps(checks, indent=2), encoding="utf-8")
    for sid, r in checks.items():
        print(sid, json.dumps({k: v for k, v in r.items() if k not in ("cropBoxes",)}))


if __name__ == "__main__":
    main()
