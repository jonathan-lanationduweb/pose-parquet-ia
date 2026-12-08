"""Review + checks for Specular Separation V1 (diffuse vs directional light).

python -m scripts.review_specular_separation
Inputs: review/specular-separation-v1/<capture>/<scene>/ and .../scenes-sep/<scene>.json.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path("review/specular-separation-v1")
PREV = Path("review/material-response-v1")
PHOTOS = {
    "test-salon": "review/test-salon-roomvo-comparison/source/source.png",
    "bureau-vide": "web/assets/images/room-bureau-vide.jpg",
    "salle-a-manger": "web/assets/images/room-salle-a-manger-meublee.jpg",
    "premibel-chambre": "web/assets/images/room-premibel-chambre.jpg",
}
STEPS = [
    ("A", "A-realism"),
    ("B", "B-mr-share050"),
    ("C", "C-mr-share025"),
    ("D1", "D1-diffuse"),
    ("D2", "D2-budget"),
    ("D3", "D3-strength"),
]
BGR709 = np.array([0.0722, 0.7152, 0.2126])
# Reviewer measurement boxes, reference scene only (measurement, never a render input).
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


def gain_map(block: dict[str, Any], w: int, h: int) -> Any:
    raw: Any = cv2.imdecode(
        np.frombuffer(base64.b64decode(block["data"].split(",")[1]), np.uint8), cv2.IMREAD_COLOR
    )
    g = (raw[:, :, 2].astype(np.float32) + raw[:, :, 1].astype(np.float32) * 256) / block["scale"]
    return cv2.resize(g, (w, h), interpolation=cv2.INTER_LINEAR)


def info(capture: str, sid: str, root: Path = ROOT) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((root / capture / sid / "info.json").read_text())
    return data


def vis_map(values: Any, floor: Any, lo: float, hi: float) -> Any:
    v = np.clip((values - lo) / (hi - lo), 0, 1)
    out = cv2.applyColorMap((v * 255).astype(np.uint8), cv2.COLORMAP_INFERNO)
    out[floor < 128] = 30
    return out


def scene_review(sid: str) -> dict[str, Any]:
    out = ROOT / "review" / sid
    out.mkdir(parents=True, exist_ok=True)
    photo = read(PHOTOS[sid])
    cov = read(ROOT / "A-realism" / sid / "coverage.png", 0)
    occ = read(ROOT / "A-realism" / sid / "occlusion.png", 0)
    h, w = cov.shape
    vis: Any = (cov > 127) & (occ < 20)
    inner = cv2.erode(vis.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    img = {k: read(ROOT / c / sid / "frame.png") for k, c in STEPS}
    res: dict[str, Any] = {}
    caps = sorted(p.name for p in ROOT.iterdir() if (p / sid / "info.json").exists())
    hashes = {c: info(c, sid)["hashes"] for c in caps}
    res["geometryMaskInvariant"] = all(
        hashes[c][k] == hashes["A-realism"][k]
        for c in caps
        for k in ("coverage", "occlusion", "projection")
    )
    res["pageErrors"] = sum(
        len(info(c, sid)["pageErrors"]) + len(info(c, sid)["consoleErrors"]) for c in caps
    )
    res["fallbackReasons"] = sorted(
        {str(info(c, sid)["presentation"]["fallbackReason"]) for c in caps}
    )
    res["realismV1Unchanged"] = bool(
        np.array_equal(img["A"], read(PREV / "A-realism" / sid / "frame.png"))
    )
    res["share050EqualsPreviousMaterialE"] = bool(
        np.array_equal(img["B"], read(PREV / "E-full" / sid / "frame.png"))
    )
    res["deterministicRepeat"] = bool(
        np.array_equal(img["D3"], read(ROOT / "D3-repeat" / sid / "frame.png"))
    )
    res["deterministicRedrawAfterProducts"] = bool(
        np.array_equal(img["D3"], read(ROOT / "D3-strength" / sid / "redraw.png"))
    )
    res["flagMarkerEqualsD2Default"] = bool(
        np.array_equal(img["D2"], read(ROOT / "flag-marker-sep" / sid / "frame.png"))
    )
    d3 = info("D3-strength", sid)
    res["productChange"] = {
        "lightPreparations": [
            d3["presentation"]["preparations"],
            d3["presentationAfter"]["preparations"],
        ],
        "mapUploads": d3["presentationAfter"]["realism"]["uploads"],
        "lightDirectionComputations": d3["presentationAfter"]["realism"]["materialResponse"][
            "geometryComputations"
        ],
    }
    res["light"] = {
        k: info(c, sid)["presentation"]["realism"]["materialResponse"]["light"]
        for k, c in (("C", "C-mr-share025"), ("D3", "D3-strength"))
    }
    res["gpuDrawMs"] = {
        k: info(c, sid)["gpuDrawMs"]
        for k, c in (("A", "A-realism"), ("C", "C-mr-share025"), ("D3", "D3-strength"))
    }
    # maps: old illumination, diffuse, directional evidence, headroom
    rz = json.loads((ROOT / "scenes-sep" / f"{sid}.json").read_text())["light"]["realismV1"]
    total, diffuse, evidence = (
        gain_map(rz[k], w, h) for k in ("illumination", "diffuse", "directional")
    )
    headroom = evidence * rz["stats"]["sourceFloorLinearLum"]
    lum = lin_lum(photo)
    res["maps"] = {
        "evidenceP99": rz["stats"]["specularSeparation"]["evidenceP99"],
        "evidenceAreaFraction": rz["stats"]["specularSeparation"]["evidenceAreaFraction"],
        "diffuseNeverAboveTotal": bool((diffuse <= total + 1e-3)[inner].all()),
        "diffuseSmootherThanTotal": round(
            float(
                np.std(cv2.Laplacian(diffuse, cv2.CV_32F)[inner])
                / max(np.std(cv2.Laplacian(total, cv2.CV_32F)[inner]), 1e-9)
            ),
            3,
        ),
    }
    spec_c = lin_lum(read(ROOT / "debug-spec-C" / sid / "frame.png")) / 2
    spec_d = lin_lum(read(ROOT / "debug-spec-D3" / sid / "frame.png")) / 2
    res["specContribution"] = {
        "C_mean": round(float(spec_c[inner].mean()), 4),
        "D3_mean": round(float(spec_d[inner].mean()), 4),
        "C_p99": round(float(np.percentile(spec_c[inner], 99)), 4),
        "D3_p99": round(float(np.percentile(spec_d[inner], 99)), 4),
        "D3_specMinusHeadroomP99": round(float(np.percentile((spec_d - headroom)[inner], 99)), 4),
    }
    lo, hi = np.percentile(np.log(lum[inner] + 1e-4), [1, 99])
    for name, m in (
        ("01-source-luminance", vis_map(np.log(lum + 1e-4), cov, lo, hi)),
        ("02-old-illumination", vis_map(total, cov, 0.3, 2.5)),
        ("03-diffuse-illumination", vis_map(diffuse, cov, 0.3, 2.5)),
        ("04-directional-evidence", vis_map(evidence, cov, 0.0, 0.6)),
        ("05-specular-headroom", vis_map(headroom, cov, 0.0, 0.2)),
        ("06-specular-C-current", vis_map(spec_c, cov, 0.0, 0.5)),
        ("07-specular-D3-new", vis_map(spec_d, cov, 0.0, 0.5)),
        ("08-final-luminance-D3", vis_map(np.log(lin_lum(img["D3"]) + 1e-4), cov, lo, hi)),
    ):
        cv2.imwrite(str(out / f"{name}.png"), m)
    for k in img:
        cv2.imwrite(str(out / f"render-{k}.png"), img[k])
    cv2.imwrite(str(out / "render-D3-notone.png"), read(ROOT / "D3-notone" / sid / "frame.png"))
    cv2.imwrite(str(out / "render-source.png"), photo)
    # diffs and which brick does what
    diffs = {}
    for a, b in (("A", "C"), ("C", "D3"), ("B", "C"), ("C", "D1"), ("D1", "D2"), ("D2", "D3")):
        delta = lin_lum(img[b]) - lin_lum(img[a])
        cv2.imwrite(
            str(out / f"diff-{a}-to-{b}.png"),
            np.clip(128 + delta * 4 * 255, 0, 255).astype(np.uint8),
        )
        diffs[f"{a}->{b}"] = {
            "meanAbsLinLum": round(float(np.abs(delta[inner]).mean()), 5),
            "meanSigned": round(float(delta[inner].mean()), 5),
        }
    res["diffs"] = diffs
    notone = read(ROOT / "D3-notone" / sid / "frame.png")
    zones = {}
    for name, (x, y, bw, bh) in NAMED.get(sid, {}).items():
        m = vis[y : y + bh, x : x + bw]
        zones[name] = {
            k: round(float(lin_lum(v[y : y + bh, x : x + bw])[m].mean()), 3)
            for k, v in [("source", photo), *img.items(), ("D3_notone", notone)]
        }
    res["zones"] = zones
    res["floorMedianLinLum"] = {
        k: round(float(np.median(lin_lum(v)[inner])), 4) for k, v in img.items()
    }
    return res


def main() -> None:
    checks = {sid: scene_review(sid) for sid in PHOTOS}
    (ROOT / "checks.json").write_text(json.dumps(checks, indent=2), encoding="utf-8")
    for sid, r in checks.items():
        print(sid, json.dumps(r))


if __name__ == "__main__":
    main()
