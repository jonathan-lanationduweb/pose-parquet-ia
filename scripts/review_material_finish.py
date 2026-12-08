"""Review + checks for Material Finish V1 (product finish -> roughness / specular).

python -m scripts.review_material_finish
Inputs: review/material-finish-v1/<capture>/<scene>/ (tools/renderer-realism.capture.mjs).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path("review/material-finish-v1")
PREV_REALISM = Path("review/renderer-realism-v1-product-integration")
PREV_SEP = Path("review/specular-separation-v1")
SCENES = ["test-salon", "bureau-vide", "salle-a-manger", "premibel-chambre"]
PRODUCTS = {
    "MAT": "finish-MAT-CHENF36014",
    "SATIN": "finish-SATIN-CHENF39031",
    "GLOSS": "finish-GLOSS-CHEN39225",
    "UNKNOWN": "finish-UNKNOWN-BTRPF39009",
}
SAME = {
    "MAT": "same-texture-VARNISH_MATTE",
    "SATIN": "same-texture-VARNISH_SATIN",
    "GLOSS": "same-texture-VARNISH_GLOSS",
}
BGR709 = np.array([0.0722, 0.7152, 0.2126])


def read(path: Path | str, flags: int = cv2.IMREAD_COLOR) -> Any:
    img = cv2.imread(str(path), flags)
    if img is None:
        raise FileNotFoundError(path)
    return img


def lin_lum(img: Any) -> Any:
    c = img.astype(np.float32) / 255
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4) @ BGR709


def info(capture: str, sid: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(
        (ROOT / capture / sid / "info.json").read_text(encoding="utf-8")
    )
    return data


def label(img: Any, text: str) -> Any:
    out = img.copy()
    cv2.rectangle(out, (0, 0), (min(out.shape[1], 10 + 10 * len(text)), 24), (20, 20, 20), -1)
    cv2.putText(out, text, (5, 17), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (240, 240, 240), 1, cv2.LINE_AA)
    return out


def sent(capture: str, sid: str) -> dict[str, Any]:
    """What the shader really received for the main product of this capture."""
    mr = info(capture, sid)["presentation"]["realism"]["materialResponse"]
    return {
        "roughness": mr["roughness"],
        "specF0": mr["specF0"],
        "finish": mr["finish"],
        "finishInfo": mr.get("finishInfo"),
        "lightConfidence": mr["light"]["confidence"],
    }


def scene_review(sid: str) -> dict[str, Any]:
    out = ROOT / "review" / sid
    out.mkdir(parents=True, exist_ok=True)
    res: dict[str, Any] = {}
    caps = sorted(p.name for p in ROOT.iterdir() if (p / sid / "info.json").exists())
    hashes = {c: info(c, sid)["hashes"] for c in caps}
    res["captures"] = len(caps)
    res["geometryMaskInvariant"] = all(
        hashes[c][k] == hashes["old"][k]
        for c in caps
        for k in ("coverage", "occlusion", "projection")
    )
    res["pageErrors"] = sum(
        len(info(c, sid)["pageErrors"]) + len(info(c, sid)["consoleErrors"]) for c in caps
    )
    res["fallbackReasons"] = sorted(
        {str(info(c, sid)["presentation"]["fallbackReason"]) for c in caps}
    )

    def frame(c: str) -> Any:
        return read(ROOT / c / sid / "frame.png")

    res["oldRendererUnchanged"] = bool(
        np.array_equal(frame("old"), read(PREV_REALISM / "current" / sid / "frame.png"))
    )
    res["realismV1Unchanged"] = bool(
        np.array_equal(frame("realism"), read(PREV_REALISM / "new" / sid / "frame.png"))
    )
    res["d2Unchanged"] = bool(
        np.array_equal(frame("D2"), read(PREV_SEP / "flag-marker-sep" / sid / "frame.png"))
    )
    # A satin product with the finish flag must be pixel-identical to D2 (same roughness/F0 values).
    res["satinProductEqualsD2"] = bool(np.array_equal(frame(PRODUCTS["SATIN"]), frame("D2")))
    res["sentToShader"] = {k: sent(c, sid) for k, c in PRODUCTS.items()}
    cov = read(ROOT / "old" / sid / "coverage.png", 0)
    occ = read(ROOT / "old" / sid / "occlusion.png", 0)
    vis: Any = (cov > 127) & (occ < 20)
    inner = cv2.erode(vis.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    res["floorMedianLinLum"] = {
        k: round(float(np.median(lin_lum(frame(c))[inner])), 4) for k, c in PRODUCTS.items()
    }
    sw = info(PRODUCTS["MAT"], sid)
    res["productChange"] = {
        "lightPreparations": [
            sw["presentation"]["preparations"],
            sw["presentationAfter"]["preparations"],
        ],
        "mapUploads": sw["presentationAfter"]["realism"]["uploads"],
        "lightDirectionComputations": sw["presentationAfter"]["realism"]["materialResponse"][
            "geometryComputations"
        ],
        "switchMs": [round(x["ms"]) for x in sw["switches"]],
        "switchFinishes": [
            (x["id"], ((x.get("realism") or {}).get("materialResponse") or {}).get("finish"))
            for x in sw["switches"]
        ],
    }
    for k, c in PRODUCTS.items():
        cv2.imwrite(str(out / f"product-{k}.png"), frame(c))
    for k, c in (("OLD", "old"), ("REALISM", "realism"), ("D2", "D2")):
        cv2.imwrite(str(out / f"render-{k}.png"), frame(c))
    # MR V1 reference = previous lot's Material Response, share 0.25, SATIN, no separation.
    cv2.imwrite(str(out / "render-MR.png"), read(PREV_SEP / "C-mr-share025" / sid / "frame.png"))
    if sid == "test-salon":
        same = {k: frame(c) for k, c in SAME.items()}
        spec = {
            k: lin_lum(read(ROOT / f"debug-spec-{k}" / sid / "frame.png")) / 2
            for k in ("MAT", "SATIN", "GLOSS")
        }
        rough = {
            k: read(ROOT / f"debug-rough-{k}" / sid / "frame.png")[:, :, 1].astype(np.float32) / 255
            for k in spec
        }
        nospec = inner & (spec["GLOSS"] < 0.002) & (spec["MAT"] < 0.002)
        res["sameTexture"] = {
            k: {
                "sent": sent(SAME[k], sid),
                "meanRGBwhereNoSpec": [round(float(v), 2) for v in im[nospec].mean(0)[::-1]],
                "meanAbsVsSatinWhereNoSpec": round(
                    float(np.abs(im.astype(int) - same["SATIN"].astype(int)).max(2)[nospec].mean()),
                    3,
                ),
                "floorMedianLinLum": round(float(np.median(lin_lum(im)[inner])), 4),
            }
            for k, im in same.items()
        }
        res["specByProduct"] = {
            k: {
                "mean": round(float(v[inner].mean()), 4),
                "p99": round(float(np.percentile(v[inner], 99)), 4),
                "areaAbove0.02": round(float((v[inner] > 0.02).mean()), 4),
            }
            for k, v in spec.items()
        }
        res["roughnessDebug"] = {
            k: [round(float(v[inner].min()), 3), round(float(v[inner].max()), 3)]
            for k, v in rough.items()
        }
        res["mobileIdentical"] = bool(
            np.array_equal(
                read(ROOT / "mobile-GLOSS" / sid / "frame.png"), frame(PRODUCTS["GLOSS"])
            )
        )
        res["deterministicRepeat"] = bool(
            np.array_equal(
                read(ROOT / "repeat-SATIN" / sid / "frame.png"), frame(PRODUCTS["SATIN"])
            )
        )
        res["killSwitchSent"] = sent("killswitch-productfinish-off", sid)
        res["finite"] = all(bool(np.isfinite(im.astype(np.float32)).all()) for im in same.values())
        for k, im in same.items():
            cv2.imwrite(str(out / f"same-texture-{k}.png"), im)
            cv2.imwrite(
                str(out / f"debug-spec-{k}.png"), read(ROOT / f"debug-spec-{k}" / sid / "frame.png")
            )
            cv2.imwrite(
                str(out / f"debug-rough-{k}.png"),
                read(ROOT / f"debug-rough-{k}" / sid / "frame.png"),
            )
        boxes = {
            "bright-area": (130, 430, 520, 300),
            "foreground": (430, 760, 520, 260),
            "middle": (480, 560, 520, 230),
            "grazing": (300, 450, 700, 110),
        }
        caps_of = {"same-texture": SAME, "products": PRODUCTS}
        for name, (x, y, w, h) in boxes.items():
            for group, imgs in (
                ("same-texture", same),
                ("products", {k: frame(PRODUCTS[k]) for k in ("MAT", "SATIN", "GLOSS")}),
            ):
                tiles = [
                    label(
                        im[y : y + h, x : x + w],
                        f"{k} r={sent(caps_of[group][k], sid)['roughness']}",
                    )
                    for k, im in imgs.items()
                ]
                cv2.imwrite(
                    str(out / f"crop-{group}-{name}.jpg"),
                    np.hstack(tiles),
                    [cv2.IMWRITE_JPEG_QUALITY, 92],
                )
    return res


def main() -> None:
    checks = {sid: scene_review(sid) for sid in SCENES}
    (ROOT / "checks.json").write_text(
        json.dumps(checks, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    # Same data for the gallery (a script tag works from file://, fetch would not).
    # Pure ASCII (\u escapes): decoded the same whatever charset the server announces.
    (ROOT / "checks.js").write_text(
        "window.CHECKS = " + json.dumps(checks) + ";\n", encoding="ascii"
    )
    for sid, r in checks.items():
        print(sid, json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
