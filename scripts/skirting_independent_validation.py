"""Prepare a private, untouched holdout; never synthesize photos or human labels."""

import hashlib
import json
from pathlib import Path

from app.services.skirting_review import photo_hash

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / "datasets/private-real/skirting-validation-v1"
OUT = ROOT / "review/skirting-integration-v1"
TRAITS = [
    "white_skirting",
    "black_skirting",
    "wood_skirting",
    "wood_wood",
    "white_white",
    "black_black",
    "light_wall",
    "dark_wall",
    "parquet",
    "tiles",
    "rug",
    "door",
    "doorframe",
    "radiator",
    "furniture_at_wall",
    "little_visible_floor",
    "strong_perspective",
    "deep_room",
    "small_room",
    "image_tilt",
    "difficult_wall_floor",
]


def main() -> None:
    PRIVATE.mkdir(parents=True, exist_ok=True)
    rooms = json.loads((ROOT / "web/data/rooms.json").read_text(encoding="utf-8"))["scenes"]
    excluded = {}
    for item in rooms:
        p = ROOT / "web/assets/images" / item["image"]
        if p.is_file():
            excluded[photo_hash(p.read_bytes())] = str(p.relative_to(ROOT))
    # All existing pilot photos were already used in foreground/placement work.
    for p in (ROOT / "datasets/private-real").glob("*.jpg"):
        excluded[photo_hash(p.read_bytes())] = str(p.relative_to(ROOT))
    manifest = PRIVATE / "manifest.json"
    if not manifest.exists():
        manifest.write_text(
            json.dumps(
                {
                    "schema": "ppai-skirting-holdout/1",
                    "targetMinimum": 20,
                    "algorithmSha256": hashlib.sha256(
                        (ROOT / "app/services/skirting.py").read_bytes()
                    ).hexdigest(),
                    "status": "WAITING_FOR_NEW_PHOTOS_AND_BLIND_HUMAN_REFERENCES",
                    "photos": [],
                    "requiredTraits": TRAITS,
                    "exclusions": excluded,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    data = json.loads(manifest.read_text(encoding="utf-8"))
    assert (
        data["algorithmSha256"]
        == hashlib.sha256((ROOT / "app/services/skirting.py").read_bytes()).hexdigest()
    )
    rows = data["photos"]
    seen = set()
    for row in rows:
        p = (PRIVATE / row["file"]).resolve()
        p.relative_to(PRIVATE.resolve())
        digest = photo_hash(p.read_bytes())
        if digest in excluded or digest in seen:
            raise ValueError("known/duplicate photo excluded: " + row["id"])
        if row.get("previouslyUsed") is not False:
            raise ValueError("independence not attested")
        if digest != row["photoHash"]:
            raise ValueError("source changed")
        seen.add(digest)
    counts = {name: sum(name in r.get("traits", []) for r in rows) for name in TRAITS}
    # Assessments must be supplied by a real reviewer after blind source annotation.
    classes = ["TRUE_USEFUL_CUT", "FALSE_CUT", "CORRECT_ABSTENTION", "MISSED_USEFUL_CUT"]
    classified = dict.fromkeys(classes, 0)
    needed = acted = judged_actions = 0
    pending = 0
    for row in rows:
        annotation = row.get("humanReference")
        result = row.get("result")
        if not annotation or not result:
            pending += 1
            continue
        if not annotation.get("reviewer") or annotation.get("scope") != "human-reference":
            raise ValueError("real human reference required")
        if annotation.get("photoHash") != row["photoHash"]:
            raise ValueError("stale human reference")
        if annotation.get("annotationStage") != "blind-source-only":
            raise ValueError("blind source annotation required")
        need = annotation.get("correctionNeeded")
        if need is None:
            pending += 1
            continue
        mod = result.get("automaticModified")
        needed += need is True
        acted += mod is True
        decision = result.get("humanAssessment")
        if decision not in classes:
            pending += 1
            continue
        if mod and decision not in ("TRUE_USEFUL_CUT", "FALSE_CUT"):
            raise ValueError("inconsistent action assessment")
        if not mod and decision not in ("CORRECT_ABSTENTION", "MISSED_USEFUL_CUT"):
            raise ValueError("inconsistent abstention assessment")
        if decision in ("TRUE_USEFUL_CUT", "MISSED_USEFUL_CUT") and need is not True:
            raise ValueError("useful correction requires a positive human need assessment")
        if decision == "CORRECT_ABSTENTION" and need is not False:
            raise ValueError("needed but omitted correction is a missed cut")
        classified[decision] += 1
        judged_actions += mod is True
    complete = bool(rows) and pending == 0
    report = {
        "verdict": "SKIRTING_V3_INDEPENDENT_VALIDATION_INSUFFICIENT",
        "collected": len(rows),
        "targetMinimum": 20,
        "humanReferences": sum(bool(r.get("humanReference")) for r in rows),
        "counts": classified,
        "countsAreValidatedResults": complete,
        "pending": pending,
        "traits": counts,
        "automaticCoverage": acted / needed if complete and needed else None,
        "usefulCoverage": classified["TRUE_USEFUL_CUT"] / needed if complete and needed else None,
        "falseCutRate": classified["FALSE_CUT"] / acted
        if complete and acted and acted == judged_actions
        else None,
        "tiltResults": "NOT_EVALUATED",
        "independentResolutionResults": "NOT_EVALUATED",
        "productionFlag": False,
        "v4Justified": "NO_EVIDENCE_YET",
        "localInventory": (
            "Existing demo and pilot sources excluded; no new independent local photos enrolled."
        ),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "independent-corpus.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
