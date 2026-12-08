"""Package the single-scene reference experiment, without changing production data."""

# Literal HTML/report templates retain long lines.
# ruff: noqa: E501
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "review/manual-mask-reference-v1"


def build() -> None:
    m = json.loads((OUT / "comparison-metrics.json").read_text(encoding="utf-8"))
    test = json.loads((OUT / "render-test.json").read_text(encoding="utf-8"))
    scene = json.loads((ROOT / "web/data/scenes/petite-piece.json").read_text(encoding="utf-8"))
    target = next(o for o in scene["occluders"] if o["id"] == "chaise-pied-avant-droit")
    m["storedOccluder"] = {
        "file": "web/data/scenes/petite-piece.json",
        "id": target["id"],
        "polygon": target["polygon"],
        "topWidthSourcePx": 19.2,
        "endRowSourcePx": 0.876 * 1067,
        "sceneSource": scene["source"],
    }
    m["conclusion"] = (
        "On this scene, the stored contour is too wide and too short. Correcting it restores the leg; the current Conservative stage adds a smaller old-floor fringe back. Same compositor can draw a substantially cleaner leg with the direct reference alpha. No conclusion about automatic OneFormer quality."
    )
    m["humanValidated"] = False
    (OUT / "comparison-metrics.json").write_text(
        json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    # All crops use the same source window. Enlargement is nearest-neighbour only.
    box = m["cropSourcePx"]
    items = [
        ("Source", "01-original.png", "source"),
        ("Actuel", "current-final.png", "before"),
        ("Contour corrige + protection auto", "correctedContourPipeline-final.png", "pipeline"),
        ("Reference directe, sans marge", "reference-final.png", "after"),
    ]
    strip = Image.new("RGB", (1280, 810), "white")
    d = ImageDraw.Draw(strip)
    for i, (label, file, key) in enumerate(items):
        image = Image.open(OUT / file).convert("RGB").crop(box)
        image = image.resize((image.width * 4, image.height * 4), Image.Resampling.NEAREST)
        image.save(OUT / f"{key}-400.png")
        strip.paste(image, (i * 320, 35))
        d.text((i * 320 + 4, 10), label, fill="black")
    strip.save(OUT / "comparison-four-400.png")
    report = f"""# Test de référence : pied de chaise de petite-piece

Le test montre deux causes distinctes sur cette photo : **un contour stocké incorrect**, puis **une protection Conservative qui remet une petite marge d’ancien sol autour du contour corrigé**.

## Ce qui a été comparé

1. Photo source 1600×1067.
2. Masque et rendu actuels.
3. Polygone corrigé envoyé dans le constructeur de masques existant (refiner + Conservative), puis rendu avec l’éclairement global figé.
4. Alpha de référence appliquée directement dans la zone du pied, après ces étapes automatiques, avec le même shader V4. Cette version distingue le problème de silhouette de la capacité du compositor à afficher l’objet.

Le contour a été tracé visuellement par l’assistant sur la photo agrandie, puis rasterisé avec une couverture de pixel à 8× dans une petite ROI. **C’est un candidat à valider par l’utilisateur, pas une annotation humaine ni une GT alpha certifiée.** Le pied est parfois mélangé à son ombre au niveau du contact ; sa limite subpixel reste discutable.

## Défaut trouvé dans les données

Fichier : `web/data/scenes/petite-piece.json`, objet `chaise-pied-avant-droit`.

Le polygone existant mesure 0,012×1600 ≈ **19,2 px de large** et s’arrête à 0,876×1067 ≈ **ligne 935**. Sur la source, ce pied mesure visuellement environ 5–7 px et descend vers la ligne 1028. Le masque actuel ne protège aucun pixel du cœur du pied de référence sur **91 lignes**, de 937 à 1027 incluses.

Cette scène indique `source: precalibrated` et charge des contours déjà présents dans son JSON. Ce test **ne démontre pas une défaillance d’OneFormer** : il démontre d’abord un défaut dans la représentation foreground actuellement fournie au renderer pour cette pièce de démonstration.

## Résultat visuel

Le contour corrigé rétablit le pied entier et retire la grosse bande de sol. Avec le constructeur de masques courant, un liseré plus fin réapparaît. Avec la référence directe, le même compositor affiche un pied beaucoup plus propre, sans reconstruction de couleur ni nouveau modèle.

Il peut rester des pixels mixtes et une limite de contact approximative : ce test ne garantit pas une qualité parfaite à 400 %, ni une généralisation à toutes les photos. Mais il fournit une preuve concrète que réécrire la projection ou ajouter un modèle n’est pas nécessaire pour supprimer le défaut principal de **ce pied**.

## Contrôles

- Même image, BTRPF39009, angle 0, paramètres d’éclairement et géométrie.
- Matrices métriques et hash des données light/source inchangés.
- Aucune nouvelle analyse du renderer entre les deux alphas directes : compteur {test["photoBuildsBefore"]} → {test["photoBuildsAfter"]}.
- Masque initial chargé dans le test identique au masque du simulateur actuel : écart maximal 0.
- {m["changedAlphaPixels"]} pixels alpha changés dans une zone de {m["regionPixels"]} pixels ; aucun changement alpha hors de cette zone pour la référence directe.
- Parmi ces changements : {m["removedProtectionPixels"]} pixels passent sous le seuil de protection et {m["restoredLegPixels"]} retrouvent une protection au seuil 128. Ces nombres ne sont pas des TP/FP sans référence humaine.
- Écart RGB source sur les pixels opaque du rendu direct : 0.
- Comparaison sans contact shadow, désactivée identiquement dans les deux diagnostics : aucun écart hors de la zone de masque.
- Comparaison V4 normale : les ombres de contact dépendent de l’alpha, leur support peut donc changer jusqu’à 24 px autour de la zone. Aucun écart hors de ce support. Les paramètres et la formule V4 restent identiques.

## Suite justifiée

Faire valider le contour candidat, puis corriger les contours stockés des pièces de démonstration et contrôler leur provenance. Tester séparément la marge Conservative sur les structures fines, sans éroder globalement tous les objets. Les photos importées nécessiteront ensuite leur propre évaluation de segmentation : cette expérience ne prouve pas que leur extraction automatique est résolue.

Les scènes de production n’ont pas été modifiées par cette expérience. Aucun modèle/dépendance installé ; aucune opération Git distante. Fichiers reproductibles : `scripts/manual_mask_reference_v1.py`, `tools/manual-mask-reference-v1.check.mjs`, `scripts/report_manual_mask_reference_v1.py`. Résultats privés sous `review/manual-mask-reference-v1/`.
"""
    (ROOT / "docs/manual-mask-reference-v1.md").write_text(report, encoding="utf-8")
    html = """<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Test du contour du pied de chaise</title><style>body{margin:24px;background:#f5f3ee;color:#25241f;font:16px system-ui;overflow-wrap:anywhere}h1{font-size:25px}p{line-height:1.6;max-width:1100px}nav{position:sticky;top:0;background:#f5f3ee;padding:12px 0;z-index:2;display:flex;gap:16px;align-items:center;flex-wrap:wrap}select{font:inherit;padding:10px;border:1px solid #bbb;border-radius:8px;background:white}.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}figure{min-width:0;margin:0;background:white;padding:10px;border-radius:12px}figcaption{min-height:48px;font-weight:600;line-height:1.4}img{display:block;width:100%;height:auto}.note{background:#fff2d8;padding:12px;border-radius:8px}a{color:#59422c}@media(max-width:900px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:500px){body{margin:12px}.grid{grid-template-columns:1fr}}</style><h1>Un même renderer, quatre vues du pied de chaise</h1><p>Le contour stocké est trop large et coupe le pied avant son extrémité. Le remplacer rétablit le pied ; la protection automatique recrée ensuite une petite marge d’ancien sol.</p><p class="note"><b>Contour candidat tracé par l’assistant, à valider visuellement.</b> Ce n’est pas une annotation humaine certifiée. Aucun changement activé dans les scènes du simulateur.</p><nav><label>Vue <select id="mode"><option value="crop">Gros plan</option><option value="full">Pièce entière</option><option value="alpha">Masques alpha</option></select></label><a href="04-source-contour-400.png">Vérifier le tracé cyan sur la source</a><a href="comparison-metrics.json">Mesures</a><a href="render-test.json">Contrôles du rendu</a></nav><main class="grid" id="grid"></main><p><b>Interprétation :</b> la colonne 3 utilise le contour corrigé avec le constructeur de masques existant. La colonne 4 applique directement la référence locale, sans marge ajoutée autour du pied. Caméra, parquet et lumière globale sont identiques. L’ombre de contact V4 reste calculée avec la même formule à partir du masque affiché.</p><script>const views={crop:[['Photo source','source-400.png'],['Rendu actuel','before-400.png'],['Contour corrigé + protection automatique','pipeline-400.png'],['Référence directe, sans marge ajoutée','after-400.png']],full:[['Photo source','01-original.png'],['Rendu actuel','current-final.png'],['Contour corrigé + protection automatique','correctedContourPipeline-final.png'],['Référence directe locale','reference-final.png']],alpha:[['Contour candidat cyan','04-source-contour-400.png'],['Alpha actuelle','02-current-alpha.png'],['Contour corrigé + protection automatique','correctedContourPipelineAlpha-final.png'],['Alpha de référence locale','03-reference-alpha.png']]};function show(){const grid=document.querySelector('#grid');grid.replaceChildren(...views[document.querySelector('#mode').value].map(([label,path])=>{const f=document.createElement('figure'),c=document.createElement('figcaption'),im=document.createElement('img');c.textContent=label;im.src=path;im.alt=label;im.loading='lazy';f.append(c,im);return f}))}document.querySelector('#mode').onchange=show;show()</script></html>"""
    (OUT / "index.html").write_text(html, encoding="utf-8")
    print("Reference comparison and report ready; human validation still pending")


if __name__ == "__main__":
    build()
