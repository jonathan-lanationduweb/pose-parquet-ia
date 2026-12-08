"""Review assets for renderer-realism-v1: crops, difference maps, luminance measurements, sheets.

python experiments/renderer-realism-v1/review.py
Crop boxes are chosen automatically from the frozen masks and maps (no per-scene setting);
test-salon additionally has the named reviewer boxes requested for the report.
"""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path("review/renderer-realism-v1")
SCENES = ["test-salon", "bureau-vide", "salle-a-manger", "premibel-chambre"]
VARIANTS = ["A", "B", "C", "D", "E"]
REC709 = np.array([0.0722, 0.7152, 0.2126])  # BGR order
# Reviewer measurement boxes for the reference scene only (measurement, NOT a render parameter).
NAMED = {"test-salon": {"pres-de-la-baie": [230, 470, 180, 90], "sous-la-table": [840, 545, 130, 40],
                        "sous-le-canape": [1260, 630, 120, 40], "premier-plan-central": [560, 840, 300, 150]}}


def lin_lum(img):
    c = img.astype(np.float32) / 255
    c = np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)
    return c @ REC709


def box_around(cx, cy, w, h, cw, ch):
    x0 = int(np.clip(cx - cw // 2, 0, w - cw)); y0 = int(np.clip(cy - ch // 2, 0, h - ch))
    return [x0, y0, cw, ch]


def label(img, text):
    out = img.copy()
    cv2.rectangle(out, (0, 0), (min(out.shape[1], 10 + 10 * len(text)), 24), (20, 20, 20), -1)
    cv2.putText(out, text, (5, 17), cv2.FONT_HERSHEY_SIMPLEX, .5, (240, 240, 240), 1, cv2.LINE_AA)
    return out


def scene_review(sid):
    d = ROOT / sid
    imgs = {v: cv2.imread(str(d / "variants" / f"{v}.png")) for v in VARIANTS}
    src = cv2.imread(str(d / "inputs/photo.png"))
    floor = cv2.imread(str(d / "inputs/floor.png"), 0)
    occ = cv2.imread(str(d / "inputs/occ.png"), 0)
    contact = cv2.imread(str(d / "maps/contact.png"), 0)
    il = cv2.imread(str(d / "maps/illumination.png"))
    gain = (il[:, :, 2].astype(np.float32) + il[:, :, 1].astype(np.float32) * 256) / 16384
    h, w = floor.shape
    vis = (floor > 127) & (occ < 20)
    cw, ch = min(420, w // 2), min(280, h // 3)
    ys = np.nonzero(vis.any(1))[0]
    def depth(f):
        y = int(ys.min() + (ys.max() - ys.min()) * f); xs = np.nonzero(vis[y])[0]; return int(np.median(xs)), y
    g = np.where(vis, cv2.GaussianBlur(gain, (0, 0), 15), 0)
    c = cv2.GaussianBlur((255 - contact.astype(np.float32)) * (floor > 127), (0, 0), 25)
    boxes = {"foreground": box_around(*depth(.85), w, h, cw, ch), "middle": box_around(*depth(.45), w, h, cw, ch),
             "background": box_around(*depth(.08), w, h, cw, ch),
             "objects-contact": box_around(*np.unravel_index(np.argmax(c), c.shape)[::-1], w, h, cw, ch),
             "light": box_around(*np.unravel_index(np.argmax(g), g.shape)[::-1], w, h, cw, ch)}
    (d / "crops").mkdir(exist_ok=True); (d / "diff").mkdir(exist_ok=True)
    for name, (x, y, bw, bh) in boxes.items():
        row = [label(src[y:y + bh, x:x + bw], "SOURCE")] + [label(imgs[v][y:y + bh, x:x + bw], v) for v in VARIANTS]
        for v, im in zip(["SOURCE"] + VARIANTS, row):
            cv2.imwrite(str(d / "crops" / f"{name}-{v}.png"), im)
        cv2.imwrite(str(d / "crops" / f"{name}-strip.jpg"), np.hstack(row), [cv2.IMWRITE_JPEG_QUALITY, 92])
    # difference maps: signed luminance change, amplified x4, grey = no change
    diffs = {}
    for a, b in zip(VARIANTS, VARIANTS[1:]):
        la, lb = lin_lum(imgs[a]), lin_lum(imgs[b])
        delta = lb - la
        cv2.imwrite(str(d / "diff" / f"{a}-to-{b}.png"), np.clip(128 + delta * 4 * 255, 0, 255).astype(np.uint8))
        diffs[f"{a}->{b}"] = {"meanAbsLinLum": round(float(np.abs(delta[vis]).mean()), 4), "changedPx(>1%)": int((np.abs(delta) > .01).sum()),
                              "changedOutsideVisibleFloor": int((np.abs(delta)[~vis] > 1e-6).sum())}
    # luminance measurements (linear): mean, and local dynamic range P90/P10
    regions = {k: v for k, v in boxes.items() if k in ("light", "objects-contact", "foreground")}
    regions.update(NAMED.get(sid, {}))
    meas = {}
    for name, (x, y, bw, bh) in regions.items():
        m = vis[y:y + bh, x:x + bw]
        row = {}
        for tag, im in (("SOURCE", src), ("A", imgs["A"]), ("E", imgs["E"])):
            L = lin_lum(im[y:y + bh, x:x + bw])[m]
            row[tag] = {"mean": round(float(L.mean()), 4), "p10": round(float(np.percentile(L, 10)), 4), "p90": round(float(np.percentile(L, 90)), 4)} if L.size else None
        meas[name] = row
    # floor-wide: dynamic range of the LOW-FREQUENCY brightness (does the floor follow the room light?)
    def lowrange(im):
        L = cv2.GaussianBlur(lin_lum(im), (0, 0), max(h, w) * .02)[vis]
        return round(float(np.percentile(L, 95) / max(np.percentile(L, 5), 1e-4)), 3)
    floorwide = {t: {"medianLinLum": round(float(np.median(lin_lum(im)[vis])), 4), "lowFreqP95/P5": lowrange(im)}
                 for t, im in (("SOURCE", src), *((v, imgs[v]) for v in VARIANTS))}
    # sheets
    pw = 640; ph = int(round(h * pw / w))
    tiles = [label(cv2.resize(im, (pw, ph), interpolation=cv2.INTER_AREA), t) for t, im in [("SOURCE", src)] + [(v, imgs[v]) for v in VARIANTS]]
    cv2.imwrite(str(d / "sheet.jpg"), np.vstack([np.hstack(tiles[:3]), np.hstack(tiles[3:])]), [cv2.IMWRITE_JPEG_QUALITY, 90])
    res = {"boxes": boxes, "namedBoxes": NAMED.get(sid, {}), "diffs": diffs, "measurements": meas, "floorWide": floorwide}
    (d / "review.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    return res


if __name__ == "__main__":
    for s in SCENES:
        r = scene_review(s)
        print(s, json.dumps(r["floorWide"]), json.dumps(r["diffs"]))
