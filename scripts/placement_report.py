"""Placement Engine V1 — assemble review folders, baseline and comparator data.

    python -m scripts.placement_report

Inputs (already produced): review/placement-engine-v1/geometry/<scene>/ (placement_review),
scenes/{current,new}/ (placement_scenes), renders/{current,new}/ (capture tool), gates.json
(tools/placement-gate.report.mjs), geometry-ulayout/summary.json,
experiments/room-layout-ulayout/outputs.
Outputs: review/automatic-placement-v1/baseline/<scene>/, review/placement-engine-v1/<scene>/01..10,
review/placement-engine-v1/data.js and matrix.json.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
PE = ROOT / "review/placement-engine-v1"
BASE = ROOT / "review/automatic-placement-v1/baseline"
CACHE = ROOT / "review/automatic-placement-v1/cache"
UL = ROOT / "experiments/room-layout-ulayout/outputs"
DEV = ["premibel-chambre", "premibel-entree", "petite-piece"]
CONTROL = ["bureau-vide", "salle-a-manger-meublee"]
#: Visual classification by the reviewer of this lot (human review still required).
VISUAL = {
    "premibel-chambre": (
        "RECOVERED",
        "CURRENT: no parquet (gate). NEW: automatic, grid follows bed and walls "
        "(oracle dir 0.46 deg).",
    ),
    "premibel-entree": (
        "IMPROVED",
        "Horizon 0.199 -> 0.294 (oracle 0.313): giant foreground boards fixed. "
        "Focal unknown: orientation/aspect uncertain.",
    ),
    "petite-piece": (
        "IMPROVED_GRID",
        "Grid follows the walls instead of radiating to the image centre. "
        "Thin legs / contacts unchanged: OCCLUSION_REMAINING_BOTTLENECK.",
    ),
    "bureau-vide": ("UNCHANGED", "NEW confirms CURRENT: byte-identical render."),
    "salle-a-manger-meublee": (
        "CHANGED_CLOSER_TO_ORACLE",
        "Control scene: board orientation now follows the walls "
        "(oracle dir 70.9 -> 3.4 deg). Human review required.",
    ),
    "chambre": ("CHANGED_PLAUSIBLE", "Orientation along the room instead of radial."),
    "chambre-claire": ("CHANGED_PLAUSIBLE", "Orientation follows the walls."),
    "entree-cadree": (
        "CHANGED_NEUTRAL",
        "Same depth; board direction changed (corridor). Human review.",
    ),
    "piece-arcades": (
        "ORIENTATION_DOUBT",
        "Two candidate walls; diagonal orientation may be wrong. "
        "PERSPECTIVE ok, ORIENTATION ambiguous.",
    ),
    "premibel-salon": ("CHANGED_PLAUSIBLE", "Orientation follows the room."),
    "appartement-ancien": (
        "SCALE_DOUBT",
        "Boards look larger in the foreground: SCALE to review (focal prior).",
    ),
    "terrasse-premibel": (
        "UNSUPPORTED_SCENE",
        "Exterior terrace: indoor room-layout assumptions do not apply.",
    ),
}


def read(path: Path) -> Any:
    img = cv2.imread(str(path))
    if img is None:
        raise FileNotFoundError(path)
    return img


def jpg(src: Path, dst: Path, max_side: int = 1600) -> bool:
    img = cv2.imread(str(src))
    if img is None:
        return False
    k = min(1.0, max_side / max(img.shape[:2]))
    if k < 1:
        img = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    dst.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(dst), img, [cv2.IMWRITE_JPEG_QUALITY, 88])
    return True


def no_parquet(src: Path, dst: Path, text: str) -> None:
    img = read(src)
    cv2.rectangle(img, (0, 0), (img.shape[1], 70), (20, 20, 20), -1)
    cv2.putText(img, text, (16, 48), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (80, 80, 255), 3, cv2.LINE_AA)
    cv2.imwrite(str(dst), img, [cv2.IMWRITE_JPEG_QUALITY, 88])


def main() -> None:
    rooms = {
        s["id"]: s["image"]
        for s in json.loads((ROOT / "web/data/rooms.json").read_text(encoding="utf-8"))["scenes"]
    }
    gates = json.loads((PE / "gates.json").read_text(encoding="utf-8"))
    geo = {
        r["scene"]: r
        for r in json.loads((PE / "geometry/summary.json").read_text(encoding="utf-8"))
    }
    ul = {
        r["scene"]: r
        for r in json.loads((PE / "geometry-ulayout/summary.json").read_text(encoding="utf-8"))
    }
    data: dict[str, Any] = {"scenes": {}, "dev": DEV, "control": CONTROL}
    for sid, image in rooms.items():
        g = geo.get(sid, {})
        gsrc = PE / "geometry" / sid
        out = PE / sid
        out.mkdir(parents=True, exist_ok=True)
        files = {
            "01-source": "01-source.jpg",
            "02-current-grid": "02-current-grid.jpg",
            "03-new-grid": "03-new-grid.jpg",
            "07-floor-boundary-overlay": "07-floor-boundary-overlay.jpg",
            "08-difference": "08-difference.jpg",
            "09-current-debug": "09-current-debug.jpg",
            "10-new-debug": "10-new-debug.jpg",
        }
        have = {}
        for key, name in files.items():
            if (gsrc / name).exists():
                shutil.copyfile(gsrc / name, out / name)
                have[key] = name
        # 06: room layout overlay = semantic evidence + uLayout boundaries (benchmark only)
        if (gsrc / "06-room-layout-overlay.jpg").exists():
            lay = read(gsrc / "06-room-layout-overlay.jpg")
            ulp = UL / f"{sid}.json"
            if ulp.exists():
                payload = json.loads(ulp.read_text(encoding="utf-8"))
                for key, col in (
                    ("floorBoundary", (0, 160, 255)),
                    ("ceilingBoundary", (255, 200, 0)),
                ):
                    pts = payload.get(key) or []
                    for a, b in zip(pts[:-1], pts[1:], strict=False):
                        if (
                            abs(a[0] - b[0]) < 0.03 * lay.shape[1]
                            and abs(a[1] - b[1]) < 0.05 * lay.shape[0]
                        ):
                            cv2.line(
                                lay,
                                (int(a[0]), int(a[1])),
                                (int(b[0]), int(b[1])),
                                col,
                                2,
                                cv2.LINE_AA,
                            )
            cv2.imwrite(
                str(out / "06-room-layout-overlay.jpg"), lay, [cv2.IMWRITE_JPEG_QUALITY, 88]
            )
            have["06-room-layout-overlay"] = "06-room-layout-overlay.jpg"
        for kind, num in (("current", "04"), ("new", "05")):
            frame = PE / "renders" / kind / sid / "frame.png"
            info = PE / "renders" / kind / sid / "info.json"
            name = f"{num}-{kind}-render.jpg"
            if frame.exists():
                jpg(frame, out / name)
                have[f"{num}-{kind}-render"] = name
            elif info.exists() and "refused" in json.loads(info.read_text(encoding="utf-8")):
                no_parquet(
                    ROOT / "web/assets/images" / image,
                    out / name,
                    f"{kind.upper()}: NO PARQUET (gate refused)",
                )
                have[f"{num}-{kind}-render"] = name
        # floor mask (for the comparator toggle)
        if (CACHE / f"{sid}.npz").exists():
            m = np.load(CACHE / f"{sid}.npz")["mask"].astype(np.uint8) * 255
            rgba = np.zeros((*m.shape, 4), np.uint8)
            rgba[..., 0], rgba[..., 3] = 255, (m > 0) * 110
            cv2.imwrite(str(out / "floor-mask.png"), rgba)
            have["floor-mask"] = "floor-mask.png"
        p = g.get("placement") or {}
        gc, gn = gates.get(sid, {}).get("current", {}), gates.get(sid, {}).get("new", {})
        visual = VISUAL.get(sid)
        data["scenes"][sid] = {
            "group": "DEV" if sid in DEV else "CONTROL" if sid in CONTROL else "OTHER",
            "files": have,
            "placement": {
                k: p.get(k)
                for k in (
                    "status",
                    "source",
                    "horizon",
                    "rollDeg",
                    "horizonLine",
                    "focalPx",
                    "focalSource",
                    "perspectiveConfidence",
                    "scaleConfidence",
                    "floorBoundaryConfidence",
                    "cameraPhysicalConfidence",
                    "orientationConfidence",
                    "H_floor_to_image",
                    "dominantDirectionU",
                    "dominantDirectionV",
                )
            },
            "decision": (p.get("diagnostics") or {}).get("decision"),
            "boundaryConflict": (p.get("diagnostics") or {}).get("boundaryConflict"),
            "variants": {
                k: {
                    kk: v.get(kk)
                    for kk in (
                        "score",
                        "valid",
                        "reasons",
                        "horizonY",
                        "rollDeg",
                        "perGroup",
                        "alignment",
                        "scaleGradient",
                    )
                }
                for k, v in (g.get("variants") or {}).items()
            },
            "oracle": g.get("oracle"),
            "oracleWithULayout": (ul.get(sid) or {}).get("oracle"),
            "gateCurrent": gc,
            "gateNew": gn,
            "renderCurrent": gc.get("renders"),
            "renderNew": gn.get("renders"),
            "visual": {"class": visual[0], "note": visual[1]} if visual else None,
            "currentMethod": g.get("currentMethod"),
            "engineMs": g.get("engineMs"),
        }
        # BASELINE (CURRENT, flag OFF) — what the pipeline does today
        b = BASE / sid
        b.mkdir(parents=True, exist_ok=True)
        for key in (
            "01-source",
            "02-current-grid",
            "07-floor-boundary-overlay",
            "04-current-render",
        ):
            if key in have:
                shutil.copyfile(out / have[key], b / have[key])
        cur_scene = PE / "scenes/current" / f"{sid}.json"
        scene = json.loads(cur_scene.read_text(encoding="utf-8")) if cur_scene.exists() else None
        (b / "baseline.json").write_text(
            json.dumps(
                {
                    "scene": sid,
                    "flag": "PPAI_PLACEMENT_ENGINE_V1=OFF (current pipeline, unchanged code path)",
                    "camera": (scene or {}).get("camera"),
                    "plane": ((scene or {}).get("planes") or {}).get("sol"),
                    "currentMethod": g.get("currentMethod"),
                    "gate": {
                        k: gc.get(k)
                        for k in ("renders", "status", "decision", "reasons", "failures")
                    },
                    "projectiveChecks": (g.get("variants") or {}).get("CURRENT"),
                    "failureReason": None
                    if gc.get("renders")
                    else (gc.get("failures") or gc.get("reasons") or gc.get("error")),
                },
                indent=1,
            ),
            encoding="utf-8",
        )
    (PE / "matrix.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    (PE / "data.js").write_text("window.PLACEMENT = " + json.dumps(data) + ";\n", encoding="ascii")
    print(len(data["scenes"]), "scenes assembled")


if __name__ == "__main__":
    main()
