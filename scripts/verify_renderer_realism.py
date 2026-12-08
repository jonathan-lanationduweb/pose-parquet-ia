"""Verify the renderer-realism-v1 product integration from real product captures.

python -m scripts.verify_renderer_realism
Inputs: review/renderer-realism-v1-product-integration/<capture>/ for the captures current,
off, off-killswitch, new, new-repeat, new-mobile, and the enriched scenes in .../scenes/.
Writes checks.json, the DIFF images and the crops.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path("review/renderer-realism-v1-product-integration")
SCENES = {
    "test-salon": "review/test-salon-roomvo-comparison/source/source.png",
    "bureau-vide": "web/assets/images/room-bureau-vide.jpg",
    "salle-a-manger": "web/assets/images/room-salle-a-manger-meublee.jpg",
    "premibel-chambre": "web/assets/images/room-premibel-chambre.jpg",
}
BGR709 = np.array([0.0722, 0.7152, 0.2126])


def read(path: str, flags: int = cv2.IMREAD_COLOR) -> Any:
    img = cv2.imread(path, flags)
    if img is None:
        raise FileNotFoundError(path)
    return img


def lin_lum(img: Any) -> Any:
    c = img.astype(np.float32) / 255
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4) @ BGR709


def decode(data_url: str, flags: int = cv2.IMREAD_UNCHANGED) -> Any:
    raw = base64.b64decode(data_url.split(",", 1)[1])
    return cv2.imdecode(np.frombuffer(raw, np.uint8), flags)


def label(img: Any, text: str) -> Any:
    out = img.copy()
    cv2.rectangle(out, (0, 0), (min(out.shape[1], 10 + 10 * len(text)), 24), (20, 20, 20), -1)
    cv2.putText(out, text, (5, 17), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (240, 240, 240), 1, cv2.LINE_AA)
    return out


def scene_checks(sid: str, photo_path: str) -> dict[str, Any]:
    d = {
        m: ROOT / m / sid
        for m in ("current", "off", "off-killswitch", "new", "new-repeat", "new-mobile")
    }
    info = {m: json.loads((p / "info.json").read_text()) for m, p in d.items()}
    img = {m: read(str(p / "frame.png")) for m, p in d.items()}
    photo = read(photo_path)
    cov = read(str(d["current"] / "coverage.png"), 0)
    occ = read(str(d["current"] / "occlusion.png"), 0)
    h, w = cov.shape
    vis: Any = (cov > 127) & (occ < 20)
    res: dict[str, Any] = {}
    # 1. flag OFF / kill switch: pixel identity with the pre-change CURRENT capture
    for m in ("off", "off-killswitch"):
        res[f"{m}_pixelIdentical"] = bool(np.array_equal(img[m], img["current"]))
    # 2. geometry / mask invariants (engine coverage, occlusion, projection hashes)
    keys = ("coverage", "occlusion", "projection")
    res["geometryMaskInvariant"] = all(
        info[m]["hashes"][k] == info["current"]["hashes"][k] for m in info for k in keys
    )
    # 3. determinism: reload, redraw after 5 product switches, mobile DPR2
    res["deterministicReload"] = bool(np.array_equal(img["new"], img["new-repeat"]))
    res["deterministicRedraw"] = bool(
        np.array_equal(img["new"], read(str(d["new"] / "redraw.png")))
    )
    res["mobileIdenticalToDesktop"] = bool(np.array_equal(img["new"], img["new-mobile"]))
    res["pageErrors"] = sum(len(i["pageErrors"]) + len(i["consoleErrors"]) for i in info.values())
    res["fallbackReasons"] = sorted(
        {str(i["presentation"]["fallbackReason"]) for i in info.values()}
    )
    # 4. object safety: fully protected / off-floor pixels identical to the photo (as CURRENT)
    hard = (occ == 255) | (cov == 0)
    res["changedProtectedPixels"] = {
        m: int((np.abs(img[m].astype(int) - photo.astype(int)).max(2)[hard] > 0).sum())
        for m in ("current", "new")
    }
    # 5. map alignment: maps cover the full source frame; contact only on floor, near objects
    scene = json.loads((ROOT / "scenes" / f"{sid}.json").read_text())
    rz = scene["light"]["realismV1"]
    contact = decode(rz["contact"]["data"], cv2.IMREAD_GRAYSCALE)
    illum = decode(rz["illumination"]["data"], cv2.IMREAD_COLOR)
    dist = cv2.distanceTransform((occ < 128).astype(np.uint8), cv2.DIST_L2, 5)
    dark = contact < 247
    reach = 0.02 * max(h, w)
    res["mapAlignment"] = {
        "contactSize==source": list(contact.shape) == [h, w],
        "illuminationAspectError": round(abs(illum.shape[1] / illum.shape[0] - w / h), 4),
        "contactDarkOffFloorPx": int((dark & (cov < 128)).sum()),
        "contactDarkBeyondReachPx": int((dark & (dist > 2.6 * reach)).sum()),
        "contactMin": round(float(contact.min()) / 255, 3),
    }
    # Rendered change follows the map: NEW/CURRENT luminance ratio vs illumination (large scale)
    g = (illum[:, :, 2].astype(np.float32) + illum[:, :, 1].astype(np.float32) * 256) / 16384
    g = cv2.resize(g, (w, h), interpolation=cv2.INTER_LINEAR)
    sd = 0.03 * max(h, w)
    weight = np.maximum(cv2.GaussianBlur(vis.astype(np.float32), (0, 0), sd), 1e-3)

    def blur(m: Any) -> Any:
        return cv2.GaussianBlur(m * vis, (0, 0), sd) / weight

    ratio = blur(lin_lum(img["new"])) / np.maximum(blur(lin_lum(img["current"])), 1e-4)
    res["mapAlignment"]["renderVsMapCorrelation"] = round(
        float(np.corrcoef(np.log(ratio[vis]), np.log(blur(g)[vis]))[0, 1]), 3
    )

    # 6. old-floor leakage: fine band of the render vs the OLD floor pattern, and (stricter)
    # fine band of the photometric change NEW/CURRENT vs the OLD floor pattern.
    def hp(x: Any) -> Any:
        return x - cv2.GaussianBlur(x, (0, 0), 0.01 * max(h, w))

    inner = cv2.erode(vis.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    src_band = hp(lin_lum(photo))[inner]
    res["oldFloorPatternCorrelation"] = {
        m: round(float(np.corrcoef(hp(lin_lum(img[m]))[inner], src_band)[0, 1]), 4)
        for m in ("current", "new")
    }
    change = np.log(lin_lum(img["new"]) + 1e-4) - np.log(lin_lum(img["current"]) + 1e-4)
    res["photometricChangeVsOldPatternCorrelation"] = round(
        float(np.corrcoef(hp(change)[inner], src_band)[0, 1]), 4
    )
    # 7. luminance summary
    res["floorMedianLinLum"] = {
        k: round(float(np.median(lin_lum(v)[vis])), 4)
        for k, v in (("source", photo), ("current", img["current"]), ("new", img["new"]))
    }
    res["realism"] = info["new"]["presentationAfter"]["realism"]
    # review assets: CURRENT / NEW / DIFF / crops
    out = ROOT / "review" / sid
    out.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out / "01-source.png"), photo)
    cv2.imwrite(str(out / "02-current.png"), img["current"])
    cv2.imwrite(str(out / "03-new.png"), img["new"])
    delta = lin_lum(img["new"]) - lin_lum(img["current"])
    cv2.imwrite(str(out / "04-diff.png"), np.clip(128 + delta * 4 * 255, 0, 255).astype(np.uint8))
    ys = np.nonzero(vis.any(1))[0]
    cw, ch = min(420, w // 2), min(280, h // 3)
    gl = cv2.GaussianBlur(g * vis, (0, 0), 15)
    ct = cv2.GaussianBlur((255 - contact.astype(np.float32)) * (cov > 127), (0, 0), 25)

    def box(cx: Any, cy: Any) -> tuple[int, int]:
        return int(np.clip(cx - cw // 2, 0, w - cw)), int(np.clip(cy - ch // 2, 0, h - ch))

    def depth(f: float) -> tuple[int, int]:
        y = int(ys.min() + (ys.max() - ys.min()) * f)
        xs = np.nonzero(vis[y])[0]
        return int(np.median(xs)), y

    boxes = {
        "foreground": box(*depth(0.85)),
        "middle": box(*depth(0.45)),
        "background": box(*depth(0.08)),
        "objects-contact": box(*np.unravel_index(np.argmax(ct), ct.shape)[::-1]),
        "light": box(*np.unravel_index(np.argmax(gl), gl.shape)[::-1]),
    }
    for name, (x, y) in boxes.items():
        tiles = [
            label(im[y : y + ch, x : x + cw], t)
            for t, im in (("SOURCE", photo), ("CURRENT", img["current"]), ("NEW", img["new"]))
        ]
        cv2.imwrite(str(out / f"crop-{name}.jpg"), np.hstack(tiles), [cv2.IMWRITE_JPEG_QUALITY, 92])
    res["cropBoxes"] = {k: [x, y, cw, ch] for k, (x, y) in boxes.items()}
    return res


def main() -> None:
    checks = {sid: scene_checks(sid, p) for sid, p in SCENES.items()}
    (ROOT / "checks.json").write_text(json.dumps(checks, indent=2), encoding="utf-8")
    for sid, r in checks.items():
        print(sid, json.dumps({k: v for k, v in r.items() if k not in ("realism", "cropBoxes")}))


if __name__ == "__main__":
    main()
