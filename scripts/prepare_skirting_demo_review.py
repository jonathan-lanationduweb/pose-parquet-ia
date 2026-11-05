"""Review actual precalibrated domains, separate from automatic-import benchmarks."""

import json
from pathlib import Path

import cv2
import numpy as np

from app.services import skirting as sk
from app.services import skirting_review as sr
from app.services.skirting_demo import scene_baseline

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "review/skirting-demo-review-v1"
IDS = ["chambre", "sejour", "petite-piece", "salon"]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    entries = []
    for sid in IDS:
        raw = json.loads((ROOT / "web/data/scenes" / f"{sid}.json").read_text(encoding="utf-8"))
        source = (ROOT / "web/assets/images" / raw["image"]["file"]).read_bytes()
        rgb = cv2.cvtColor(
            cv2.imdecode(np.frombuffer(source, np.uint8), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB
        )
        base = scene_baseline(raw)
        r = sk.separer_plinthe_sure(base, rgb, raw.get("camera", {}).get("horizon"))
        cand = r.candidat if r.candidat is not None else r.masque
        folder = OUT / sid
        folder.mkdir(exist_ok=True)
        cv2.imwrite(str(folder / "source.jpg"), cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
        images = {"source": f"{sid}/source.jpg"}
        for name, mask in [("current", base), ("candidate", cand)]:
            img = rgb.copy()
            img[mask] = (img[mask] * 0.6 + np.array([40, 200, 120]) * 0.4).astype("uint8")
            cv2.imwrite(str(folder / f"{name}.jpg"), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
            images[name] = f"{sid}/{name}.jpg"
        context = sr.review_context(source, base, cand)
        geo = sr.geometrie_retiree(base, cand)
        entries.append(
            {
                "sceneId": sid,
                "question": (
                    "Le contour de cette démo est-il correct ? "
                    "Contexte : domaine précalibré réellement affiché."
                ),
                "acceptLabel": "Accepter le candidat / conserver si identique",
                "rejectLabel": "Refuser le candidat",
                "automaticState": r.etat,
                "automaticReason": ", ".join(r.raisons),
                "automaticRisk": r.risque,
                "automaticRemovedRatio": int((base & ~cand).sum()) / max(1, int(base.sum())),
                "candidatePixels": int((base & ~cand).sum()),
                "sourceResolution": {"width": base.shape[1], "height": base.shape[0]},
                "algorithmVersion": sr.ALGORITHM_VERSION,
                "candidateVersion": sr.CANDIDATE_VERSION,
                "candidateGeometry": geo,
                "candidateGeometryHash": sr.geometry_hash(geo),
                **context,
                "images": images,
            }
        )
    template = (ROOT / "scripts/templates/skirting_human_review.html").read_text(encoding="utf-8")
    (OUT / "compare.html").write_text(
        template.replace("/*SCENES*/[]", json.dumps(entries, ensure_ascii=False)), encoding="utf-8"
    )
    (OUT / "contexts.json").write_text(
        json.dumps(entries, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print("Prepared actual demo review contexts:", len(entries), flush=True)


if __name__ == "__main__":
    main()
