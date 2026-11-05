"""Build reproducible before/after crops and the current local room review."""

# Literal report and HTML templates retain long lines.
# ruff: noqa: E501
from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
R = ROOT / "review/petit-bureau-contours-v2"
VIEW = ROOT / "review/manual-mask-reference-v1"


def build() -> None:
    old = json.loads((R / "before-scene.json").read_text(encoding="utf-8"))
    new = json.loads((ROOT / "web/data/scenes/petite-piece.json").read_text(encoding="utf-8"))
    a, b = copy.deepcopy(old), copy.deepcopy(new)
    for v in (a, b):
        v.pop("occluders")
        v.pop("note")
        for z in v["floorZones"]:
            z.pop("mask")
    assert a == b, "Data outside occluders, boundary and notes changed"
    assert (
        next(o for o in old["occluders"] if o["id"] == "chaise-pied-avant-droit")["polygon"]
        == next(o for o in new["occluders"] if o["id"] == "chaise-pied-avant-droit")["polygon"]
    )
    tests = json.loads((R / "render-tests.json").read_text(encoding="utf-8"))
    for product in ["BTRPF39009", "BTRP26000"]:
        before = next(r for r in tests if r.get("variant") == "before" and r["product"] == product)
        after = next(r for r in tests if r.get("variant") == "after" and r["product"] == product)
        assert before["geometry"] == after["geometry"]
    metrics = {
        "changedScene": "petite-piece",
        "source": [1600, 1067],
        "beforeOccluders": len(old["occluders"]),
        "afterOccluders": len(new["occluders"]),
        "sourceTracedContours": sum(
            o.get("contourPolicy") == "source-traced" for o in new["occluders"]
        ),
        "cameraPlanesLightingAndUnrelatedSceneDataUnchanged": True,
        "previouslyAcceptedFrontLegPolygonUnchanged": True,
        "projectionMatricesUnchangedForBothProducts": True,
        "humanAlphaGT": False,
        "products": ["BTRPF39009", "BTRP26000"],
        "catalogueViewports": [1440, 390],
    }
    (R / "data-tests.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    boxes = {
        "desk": [470, 770, 925, 1040],
        "radiator": [965, 820, 1460, 965],
        "left-plinth": [100, 895, 490, 1067],
    }
    for name, box in boxes.items():
        panel = Image.new("RGB", ((box[2] - box[0]) * 4, (box[3] - box[1]) * 2 + 30), "white")
        draw = ImageDraw.Draw(panel)
        for i, variant in enumerate(["before", "after"]):
            image = Image.open(R / f"{variant}-BTRPF39009/frame.png").convert("RGB").crop(box)
            image = image.resize((image.width * 2, image.height * 2), Image.Resampling.NEAREST)
            panel.paste(image, (i * image.width, 30))
            draw.text(
                (i * image.width + 8, 8),
                "Avant" if i == 0 else "Applique dans le simulateur",
                fill="black",
            )
            image.save(R / f"{name}-{variant}-200.png")
        panel.save(R / f"{name}-comparison-200.png")
    for tone, product in [("light", "BTRPF39009"), ("dark", "BTRP26000")]:
        for variant in ["before", "after"]:
            path = (
                R / f"{variant}-{product}/frame.png"
                if variant == "before"
                else R / f"catalogue-1440-{product}.png"
            )
            shutil.copyfile(path, VIEW / f"bureau-v2-{variant}-{tone}.png")
            for name in boxes:
                shutil.copyfile(
                    R / f"{name}-{variant}-200.png", VIEW / f"bureau-v2-{name}-{variant}.png"
                )
    archive = VIEW / "index-before-bureau-v2.html"
    if not archive.exists():
        shutil.copyfile(VIEW / "index.html", archive)
    html = """<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Petit bureau — contours corrigés</title><style>body{margin:24px;background:#f5f3ee;color:#25241f;font:16px system-ui;overflow-wrap:anywhere}h1{font-size:25px}p{line-height:1.6;max-width:1100px}nav{position:sticky;top:0;z-index:2;background:#f5f3ee;padding:12px 0;display:flex;gap:16px;align-items:center;flex-wrap:wrap}select{font:inherit;padding:10px;border:1px solid #ccc;border-radius:8px;background:white}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}figure{margin:0;min-width:0;background:white;padding:10px;border-radius:12px}figcaption{padding:6px;font-weight:600}img{display:block;width:100%;height:auto}a{color:#59442a}@media(max-width:650px){body{margin:12px}.grid{grid-template-columns:1fr}}</style><h1>Petit bureau : correction appliquée</h1><p>Les pieds du secrétaire et de la chaise sont repris sur la photo source, le pied arrière manquant est ajouté. Le masque du sol s’arrête désormais sous les plinthes et préserve le bas du radiateur. Ces corrections concernent cette pièce de démonstration ; elles ne constituent pas une nouvelle détection automatique des photos importées.</p><nav><label>Vue <select id="view"><option value="light">Parquet clair · pièce entière</option><option value="dark">Parquet foncé · pièce entière</option><option value="desk">Secrétaire et chaise · gros plan</option><option value="radiator">Radiateur · gros plan</option><option value="left-plinth">Plinthe gauche · gros plan</option></select></label><a href="http://127.0.0.1:8000/tools/product-concept.html">Ouvrir le simulateur</a><a href="index-before-bureau-v2.html">Test initial du premier pied</a></nav><main id="grid" class="grid"></main><p>Caméra, plans de projection et réglages de lumière conservés. Les cartes dérivées sont calculées depuis le masque corrigé. Tracés éditoriaux depuis la source, sans alpha GT humaine certifiée. Chargement catalogue vérifié à 1440 et 390 px, avec les deux parquets.</p><script>function show(){const v=document.querySelector('#view').value,whole=v==='light'||v==='dark';document.querySelector('#grid').replaceChildren(...['before','after'].map((state,i)=>{const f=document.createElement('figure'),c=document.createElement('figcaption'),im=document.createElement('img');c.textContent=i?'Correction appliquée':'Avant cette correction';im.src=whole?'bureau-v2-'+state+'-'+v+'.png':'bureau-v2-'+v+'-'+state+'.png';im.alt=c.textContent;im.loading='lazy';f.append(c,im);return f}))}document.querySelector('#view').onchange=show;show()</script></html>"""
    (VIEW / "index.html").write_text(html, encoding="utf-8")
    report = """# Petit bureau : contours source et plinthes, version 2

Correction activée dans `web/data/scenes/petite-piece.json`.

- Le secrétaire a un contour de corps repris et trois pieds source distincts, complets.
- Les pieds métalliques restants sont repris ; le pied arrière central absent est ajouté. Le premier pied validé conserve exactement son polygone ; seule sa ligne de contact est mise à jour.
- Deux petits tuyaux du radiateur sont préservés explicitement. Le corps du radiateur conserve sa politique existante : ses intervalles montrent du mur, que le nouveau domaine du sol exclut désormais du parquet.
- Le masque du sol a été repris sur la jonction visible sol/plinthe : l’ancien relevé suivait trop haut les plinthes et coupait aussi le bas du radiateur. Les portions cachées par le mobilier sont interpolées entre les segments visibles.

Il s’agit de données éditoriales pour cette photo de démonstration, sans modèle nouveau ni alpha GT humaine certifiée. Les contours précis utilisent la politique source-traced déjà ajoutée. Les paramètres CameraModel, FloorPlane, lumière et matériaux n’ont pas été modifiés. Le domaine de couverture du sol est distinct du plan de projection ; les matrices métriques sont vérifiées identiques avant/après, pour les deux matériaux.

La scène passe la validation Pydantic (12 occultations dont 10 source-traced). Les paramètres hors occluders, masque du sol et notes sont strictement inchangés. Les rendus utilisent BTRPF39009 (clair) et BTRP26000 / chene-brun (foncé), avec le placement V3 gelé. Un premier essai avait demandé la référence inexistante BTRPF26000 : aucun résultat de cet essai n’est présenté comme validé. Le contrôle a ensuite rencontré un timeout de chargement de page ; il a été borné à DOMContentLoaded et aux ressources locales avant la passe complète réussie.

Vérifications réussies : pixels opaques et pixels hors domaine sol égaux au RGB source, source et matrices inchangées avant/après, alpha et compteur de construction identiques au changement de produit, véritable chargement catalogue à 1440 et 390 px. Les cartes d’éclairement dérivées sont naturellement recalculées depuis le masque corrigé ; leurs paramètres et leur algorithme restent inchangés.

Aucun fichier moteur ou autre scène n’a été modifié dans ce lot. Aucun commit, push, merge ou rebase. Les modifications des lots précédents restent en place. Revue privée : `review/petit-bureau-contours-v2/`, avant/après clair/foncé, gros plans source 200 %, tracés cyan et bord de sol vert, `render-tests.json`, `data-tests.json`.

Reproduction : `scripts/refine_petit_bureau_contours_v2.py` reprend la baseline privée sans dupliquer les notes ; `tools/petit-bureau-contours-v2.check.mjs` génère les captures ; `scripts/report_petit_bureau_contours_v2.py` assemble le rapport et la revue existante sur 127.0.0.1:8777. Playwright core et Chrome doivent être disponibles ; aucune dépendance n’est installée par ces scripts. Le changement ne corrige pas automatiquement les autres photos du catalogue ou les imports.
"""
    (ROOT / "docs/petit-bureau-contours-v2.md").write_text(report, encoding="utf-8")
    print("Packaged before/after, data-scope checks and current review")


if __name__ == "__main__":
    build()
