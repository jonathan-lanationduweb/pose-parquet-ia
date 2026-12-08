"""Placement E2E Consistency V1 — assemble the review (25-scene matrix, hashes, confidences).

    python -m scripts.placement_e2e_report

Inputs: review/placement-e2e-consistency-v1/captures/{desktop,baseline,mobile,prefix}/captures.json
(tools/placement-e2e.capture.mjs), scenes review/placement-engine-v1/scenes/{new,current},
previous Placement V1 decisions review/placement-engine-v1/matrix.json. Grids come from the browser:
CANONICAL GRID = evaluated H, ACTUAL RENDER GRID = zoneTransform of the installed scene.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
E2E = ROOT / "review/placement-e2e-consistency-v1"
CAP = E2E / "captures"
DETAIL = [
    "premibel-chambre",
    "petite-piece",
    "chambre",
    "salle-a-manger-meublee",
    "appartement-ancien",
    "piece-arcades",
    "premibel-entree",
    "terrasse-premibel",
    "bureau-vide",
    "chambre-claire",
]


def rows(label: str) -> dict[tuple[str, str], dict[str, Any]]:
    p = CAP / label / "captures.json"
    if not p.exists():
        return {}
    return {(r["set"], r["scene"]): r for r in json.loads(p.read_text(encoding="utf-8"))}


def jpg(src: Path, dst: Path) -> bool:
    img = cv2.imread(str(src))
    if img is None:
        return False
    k = min(1.0, 1400 / max(img.shape[:2]))
    if k < 1:
        img = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    dst.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(dst), img, [cv2.IMWRITE_JPEG_QUALITY, 88])
    return True


def pixel_diff(a: Path, b: Path) -> int | None:
    x, y = cv2.imread(str(a)), cv2.imread(str(b))
    if x is None or y is None or x.shape != y.shape:
        return None
    return int(np.any(x != y, axis=2).sum())


def main() -> None:
    desk, base, mob, pre = rows("desktop"), rows("baseline"), rows("mobile"), rows("prefix")
    prev = json.loads(
        (ROOT / "review/placement-engine-v1/matrix.json").read_text(encoding="utf-8")
    )["scenes"]
    rooms = {
        s["id"]: s["image"]
        for s in json.loads((ROOT / "web/data/rooms.json").read_text(encoding="utf-8"))["scenes"]
    }
    data: dict[str, Any] = {"scenes": {}, "detail": DETAIL, "flagOff": {}, "summary": {}}
    for sid in rooms:
        new_p = ROOT / f"review/placement-engine-v1/scenes/new/{sid}.json"
        sc = json.loads(new_p.read_text(encoding="utf-8")) if new_p.exists() else None
        fp = (sc or {}).get("floorPlacement") or {}
        g = (fp.get("diagnostics") or {}).get("safeGate") or {}
        n, c = desk.get(("new", sid)), desk.get(("current", sid))
        out = E2E / sid
        files: dict[str, str] = {}
        for key, src in (
            ("01-source", ROOT / "web/assets/images" / rooms[sid]),
            ("02-canonical-grid", CAP / "desktop/new" / sid / "canonicalGrid.png"),
            ("03-actual-render-grid", CAP / "desktop/new" / sid / "renderGrid.png"),
            ("04-final-parquet", CAP / "desktop/new" / sid / "final.png"),
            ("05-current", CAP / "desktop/current" / sid / "final.png"),
            ("06-prefix-render-grid", CAP / "prefix/new" / sid / "renderGrid.png"),
        ):
            if jpg(src, out / f"{key}.jpg"):
                files[key] = f"{key}.jpg"
        hashes = (n or {}).get("hashes") or {}
        r = (n or {}).get("renderedVsCanonical") or {}
        pr = (pre.get(("new", sid)) or {}).get("renderedVsCanonical") or {}
        old = prev.get(sid) or {}
        data["scenes"][sid] = {
            "files": files,
            "selectedPath": fp.get("selectedPath") or ("NO_FLOOR" if sc is None else None),
            "status": fp.get("status"),
            "source": fp.get("source"),
            "fallbackReason": fp.get("fallbackReason"),
            "confidences": {
                k: g.get(k)
                for k in (
                    "projectiveConfidence",
                    "architecturalAxisConfidence",
                    "scaleConfidence",
                    "boundaryConfidence",
                    "orientationSuggestionConfidence",
                    "cameraPhysicalConfidence",
                    "independentEvidenceCount",
                    "evidenceContradiction",
                    "sceneDomain",
                    "replacementConfidence",
                )
            },
            "evidence": {
                k: g.get(k)
                for k in (
                    "independentFamilies",
                    "axisSources",
                    "contradictions",
                    "axisFamilyDiffVsCurrentDeg",
                    "domainEvidence",
                    "currentScore",
                    "currentCredible",
                )
            },
            "focalSource": fp.get("focalSource"),
            "hashes": hashes,
            "e2e": {
                "maxReprojPx": r.get("maxReprojPx"),
                "axisFamilyDiffDeg": r.get("axisFamilyDiffDeg"),
                "invariant": bool(hashes)
                and len(
                    {
                        hashes.get(k)
                        for k in (
                            "canonical",
                            "static",
                            "rendered",
                            "shader",
                            "afterSwitches",
                            "afterUserRotation37",
                        )
                    }
                )
                == 1,
            },
            "beforeFix": {
                "maxReprojPx": pr.get("maxReprojPx"),
                "axisFamilyDiffDeg": pr.get("axisFamilyDiffDeg"),
                "projection": (pre.get(("new", sid)) or {}).get("projection"),
            },
            "previousV1": {
                "status": (old.get("placement") or {}).get("status"),
                "decision": old.get("decision"),
                "visual": (old.get("visual") or {}).get("class"),
            },
            "decision": (n or {}).get("decision"),
            "switchesMs": (n or {}).get("switches"),
            "mobile": {"sameHashes": (mob.get(("new", sid)) or {}).get("hashes") == hashes}
            if ("new", sid) in mob
            else None,
            "errors": len((n or {}).get("errors") or []),
            "requests": (n or {}).get("requests"),
        }
        if ("current", sid) in base and c:
            d = pixel_diff(
                CAP / "baseline/current" / sid / "final.png",
                CAP / "desktop/current" / sid / "final.png",
            )
            data["flagOff"][sid] = d
    paths: dict[str, int] = {}
    for s in data["scenes"].values():
        paths[str(s["selectedPath"])] = paths.get(str(s["selectedPath"]), 0) + 1
    data["summary"] = {
        "paths": paths,
        "invariantHolds": sum(1 for s in data["scenes"].values() if s["e2e"]["invariant"]),
        "scenesCaptured": sum(1 for s in data["scenes"].values() if s["hashes"]),
        "flagOffPixelDiffTotal": sum(v for v in data["flagOff"].values() if v is not None),
        "flagOffScenes": len(data["flagOff"]),
        "beforeFixMismatch": {
            k: v["beforeFix"]["axisFamilyDiffDeg"]
            for k, v in data["scenes"].items()
            if v["beforeFix"]["axisFamilyDiffDeg"] is not None
        },
    }
    (E2E / "matrix.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    (E2E / "data.js").write_text("window.E2E = " + json.dumps(data) + ";\n", encoding="utf-8")
    print(json.dumps(data["summary"], indent=1))


if __name__ == "__main__":
    main()
