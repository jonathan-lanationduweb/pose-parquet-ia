"""Revue HUMAINE des plinthes V3 : outil, matrices automatique / dÃ©mo, rendus.

    python -m scripts.skirting_human_review [--cache analyses.pkl] [--decisions revue.json]

* GÃ©nÃ¨re ``review/skirting-separation-v3/compare.html`` : les quatre scÃ¨nes Ã
  revoir (chambre, sejour, petite-piece, salon), leurs vues en rÃ©solution
  SOURCE, et les questions de revue. Rien n'est dÃ©cidÃ© ici.
* Ã‰crit la matrice A, AUTOMATIQUE seule (V3 gelÃ©e, limite de 3 % inchangÃ©e),
  et la compare au rapport V3 prÃ©cÃ©dent.
* Avec ``--decisions`` (export JSON de compare.html), Ã©crit la matrice B,
  PRODUIT DE DÃ‰MO avec donnÃ©es revues (contour humain â†’ V3 automatique â†’ dÃ©part),
  et les rendus parquet AVANT / APRÃˆS des scÃ¨nes dÃ©cidÃ©es. Les deux matrices
  ne sont jamais fusionnÃ©es.

Le rendu est celui de la revue Python (mÃªme carrÃ© de rÃ©fÃ©rence, mÃªme texture,
mÃªme ombrage pour AVANT et APRÃˆS) : il compare deux masques, il ne remplace pas
le moteur WebGL.
"""

from __future__ import annotations

import argparse
import html
import json
import time
from pathlib import Path
from typing import Any

import numpy as np

from app.services import skirting as sk
from app.services import skirting_review as sr
from scripts.review_skirting_separation_v2 import (
    _ecrire,
    _photo,
    _texte,
    charger,
    rendu_parquet,
    vue_masque,
    vue_zoom,
)
from scripts.review_skirting_separation_v3 import _iou_reference

RACINE = Path(__file__).resolve().parents[1]
V3 = RACINE / "review/skirting-separation-v3"
SORTIE = V3 / "human-review"
GABARIT = Path(__file__).resolve().parent / "templates/skirting_human_review.html"
A_REVOIR = ["chambre", "sejour", "petite-piece", "salon"]
#: ScÃ¨nes qui ont une rÃ©fÃ©rence Ã©ditoriale (review/automatic-import-reference-v1).
#: DonnÃ©e de revue, pas une rÃ¨gle de l'algorithme.
AVEC_REFERENCE = {"petite-piece"}
QUESTIONS = {
    "chambre": (
        "La coupe automatique de 1 228 px correspond-elle rÃ©ellement Ã  la plinthe ?",
        "Accepter la coupe",
        "Refuser la coupe",
    ),
    "sejour": (
        "Le masque actuel s'arrÃªte-t-il dÃ©jÃ  correctement Ã  la plinthe blanche ?",
        "Oui : garder le masque actuel (dÃ©jÃ  correct)",
        "Non : le masque est faux",
    ),
    "petite-piece": (
        "Le candidat V3, refusé automatiquement (limite dure de 3 %), correspond-il à la plinthe ?",
        "Accepter le candidat",
        "Refuser le candidat",
    ),
    "salon": (
        "Le petit candidat V3 de 197 px correspond-il Ã  la plinthe ?",
        "Accepter le candidat",
        "Refuser le candidat",
    ),
}


def _empreinte(m: np.ndarray) -> str:
    return sr.mask_hash(m)


def raison_auto(r: sk.SeparationPlinthe) -> str:
    if any(x.startswith("hard_safety_limit") for x in r.raisons):
        return "hard floor removal limit > 3% (" + r.raisons[0] + ")"
    return ", ".join(r.raisons) or "â€”"


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("--cache", type=Path, default=None)
    args.add_argument(
        "--decisions",
        type=Path,
        default=None,
        help="export JSON de compare.html (dÃ©cisions HUMAINES)",
    )
    args.add_argument(
        "--essai",
        type=Path,
        default=None,
        help="dossier d'ESSAI : matrices et rendus y sont Ã©crits, compare.html "
        "et la revue rÃ©elle ne sont pas touchÃ©s (dÃ©cisions de test)",
    )
    opts = args.parse_args()
    global SORTIE
    if opts.essai:
        SORTIE = opts.essai
    SORTIE.mkdir(parents=True, exist_ok=True)
    donnees = charger(opts.cache)
    revues = sr.charger_revues(opts.decisions.read_text(encoding="utf-8")) if opts.decisions else {}
    precedent = {}
    if (V3 / "report.json").exists():
        precedent = {li["id"]: li for li in json.loads((V3 / "report.json").read_text("utf-8"))}

    auto_lignes, demo_lignes, scenes_revue = [], [], []
    for sid, d in donnees.items():
        base = d["mask"]
        if d["horizon"] is None:
            auto_lignes.append(
                {
                    "id": sid,
                    "state": "NO_HORIZON",
                    "removedPx": 0,
                    "mask": _empreinte(base),
                    "unchangedVsPreviousV3": None,
                }
            )
            demo_lignes.append(
                {
                    "id": sid,
                    "source": "baseline",
                    "provenance": sr.PROV_BASE,
                    "removedPx": 0,
                    "reason": "no_horizon",
                }
            )
            continue
        img = _photo(d["image"])
        r = sk.separer_plinthe_sure(base, img, d["horizon"], d["labels"])
        retire = int((base & ~r.masque).sum())
        avant = precedent.get(sid, {})
        auto_lignes.append(
            {
                "id": sid,
                "state": r.etat,
                "removedPx": retire,
                "risk": r.risque,
                "failsafe": r.failsafe,
                "mask": _empreinte(r.masque),
                "unchangedVsPreviousV3": (avant.get("maskHash") == _empreinte(r.masque))
                if avant.get("maskHash")
                else None,
            }
        )
        cand = r.candidat if r.candidat is not None else r.masque
        context = sr.review_context(
            (RACINE / "web/assets/images" / d["image"]).read_bytes(), base, cand
        )
        produit = sr.masque_produit(
            sid, base, r.masque, r.applique, revues, context=context, allow_test=bool(opts.essai)
        )
        demo_lignes.append(
            {
                "id": sid,
                "source": produit.source,
                "provenance": produit.provenance,
                "removedPx": int((base & ~produit.masque).sum()),
                "reason": produit.raison,
            }
        )
        if sid not in A_REVOIR:
            continue
        cand = r.candidat if r.candidat is not None else r.masque
        geo = sr.geometrie_retiree(base, cand)
        h, w = base.shape
        dossier = SORTIE / sid
        dossier.mkdir(exist_ok=True)
        _ecrire(dossier / "source.jpg", img)
        _ecrire(dossier / "current.jpg", vue_masque(img, base, None, [f"{sid} - courant / V2"]))
        _ecrire(
            dossier / "candidate.jpg",
            vue_masque(
                img,
                cand,
                base & ~cand,
                [f"candidat V3 ({r.etat}) - rouge = retirÃ© ({int((base & ~cand).sum())} px)"],
            ),
        )
        images = {
            "source": f"human-review/{sid}/source.jpg",
            "current": f"human-review/{sid}/current.jpg",
            "candidate": f"human-review/{sid}/candidate.jpg",
        }
        p0, p1 = rendu_parquet(img, base, d["quad"]), rendu_parquet(img, cand, d["quad"])
        if p0 is not None and p1 is not None:
            _ecrire(dossier / "parquet-current.jpg", _texte(p0, ["parquet - courant / V2"]))
            _ecrire(dossier / "parquet-candidate.jpg", _texte(p1, ["parquet - candidat V3"]))
            images["parquet-current"] = f"human-review/{sid}/parquet-current.jpg"
            images["parquet-candidate"] = f"human-review/{sid}/parquet-candidate.jpg"
        question, oui, non = QUESTIONS[sid]
        entree: dict[str, Any] = {
            "sceneId": sid,
            "question": question,
            "acceptLabel": oui,
            "rejectLabel": non,
            "automaticState": r.etat,
            "automaticReason": raison_auto(r),
            "automaticRisk": r.risque,
            "automaticRemovedRatio": round(int((base & ~cand).sum()) / max(1, int(base.sum())), 4),
            "candidatePixels": int((base & ~cand).sum()),
            "sourceResolution": {"width": w, "height": h},
            "algorithmVersion": sr.ALGORITHM_VERSION,
            "candidateVersion": sr.CANDIDATE_VERSION,
            "candidateGeometry": geo,
            "candidateGeometryHash": sr.geometry_hash(geo),
            **context,
            "images": images,
        }
        if sid in AVEC_REFERENCE:
            entree["overlap"] = {
                "baseline": _iou_reference(base),
                "candidate": _iou_reference(cand),
            }
        scenes_revue.append(entree)
        if sid in revues:
            rendre_decision(sid, img, base, produit, d["quad"], dossier)

    scenes_revue.sort(key=lambda e: A_REVOIR.index(e["sceneId"]))
    page = GABARIT.read_text(encoding="utf-8").replace(
        "/*SCENES*/[]", json.dumps(scenes_revue, ensure_ascii=False)
    )
    if not opts.essai:
        (V3 / "compare.html").write_text(page, encoding="utf-8")
    (SORTIE / "automatic-matrix.json").write_text(
        json.dumps(auto_lignes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (SORTIE / "demo-matrix.json").write_text(
        json.dumps(
            {
                "decisionsFile": str(opts.decisions) if opts.decisions else None,
                "humanDecisions": len(revues),
                "rows": demo_lignes,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (SORTIE / "index.html").write_text(
        page_matrices(auto_lignes, demo_lignes, len(revues)), encoding="utf-8"
    )
    inchanges = sum(1 for li in auto_lignes if li["unchangedVsPreviousV3"] is True)
    print(
        f"matrice automatique : {inchanges}/{len(auto_lignes)} identités prouvées "
        "par hash avec le rapport V3 ; "
        f"dÃ©cisions humaines : {len(revues)}"
    )


def rendre_decision(
    sid: str, img: np.ndarray, base: np.ndarray, produit: sr.MasqueProduit, quad: Any, dossier: Path
) -> None:
    """AVANT (masque de dÃ©part) / APRÃˆS (masque produit revu) : mÃªme rendu, mÃªme cadrage."""
    t = time.perf_counter()
    avant, apres = rendu_parquet(img, base, quad), rendu_parquet(img, produit.masque, quad)
    if avant is None or apres is None:
        return
    _ecrire(dossier / "before.jpg", _texte(avant, ["AVANT - masque de dÃ©part"]))
    _ecrire(dossier / "after.jpg", _texte(apres, [f"APRÃˆS - {produit.provenance}"]))
    zone = base & ~produit.masque
    if zone.any():
        _ecrire(
            dossier / "before-after-zoom.jpg",
            vue_zoom(avant, apres, zone, ("AVANT", f"APRÃˆS {produit.provenance}")),
        )
    print(sid, produit.provenance, f"rendu {1000 * (time.perf_counter() - t):.0f} ms")


def page_matrices(auto: list[dict[str, Any]], demo: list[dict[str, Any]], n: int) -> str:
    def table(lignes: list[dict[str, Any]], cols: list[str]) -> str:
        tete = "".join(f"<th>{html.escape(c)}</th>" for c in cols)
        corps = "".join(
            "<tr>" + "".join(f"<td>{html.escape(str(li.get(c, '')))}</td>" for c in cols) + "</tr>"
            for li in lignes
        )
        return f"<table><tr>{tete}</tr>{corps}</table>"

    return f"""<!doctype html><html lang=fr><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Plinthe V3 â€” matrices</title>
<style>body{{font:14px/1.45 system-ui,sans-serif;margin:16px;background:#fafaf7;color:#222}}
table{{border-collapse:collapse;width:100%;margin-bottom:24px}}
td,th{{border:1px solid #ccc;padding:4px 6px}}</style>
<h1>Plinthe V3 â€” deux matrices SÃ‰PARÃ‰ES</h1>
<p><a href="../compare.html">Outil de revue humaine</a></p>
<h2>A. AUTOMATIC ONLY (V3 gelÃ©e, limite 3 %)</h2>
{table(auto, ["id", "state", "removedPx", "risk", "failsafe", "mask", "unchangedVsPreviousV3"])}
<h2>B. PRODUCT WITH HUMAN-REVIEWED DEMO DATA ({n} dÃ©cision(s) humaine(s) chargÃ©e(s))</h2>
{table(demo, ["id", "source", "provenance", "removedPx", "reason"])}
</html>"""


if __name__ == "__main__":
    main()
