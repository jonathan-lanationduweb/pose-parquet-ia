"""Revue de la séparation sol / plinthe V3 (modèle « bande ») contre la V2.

    python -m scripts.review_skirting_separation_v3 [--cache analyses.pkl]

V2 = ``ParametresPlinthe(modele_bande=False)`` ; V3 = réglages par défaut. Écrit
sous ``review/skirting-separation-v3/`` (non versionné) :

* ``index.html`` : matrice des 24 scènes (états V2 / V3, pixels retirés,
  restaurés, risque, confiance de bande) ;
* ``compare.html`` : SOURCE / V2 / CANDIDAT V3 (curseur, bascule), Accepter /
  Refuser / Corriger, export JSON. Les candidats sont AUTOMATIQUES et NON
  VALIDÉS (`automatic-unvalidated`) tant qu'un humain ne les a pas jugés ;
* par scène critique : 01-original … 11-zoom2 ;
* ``report.json``.

Le candidat V3 d'une scène en `SKIRTING_REVIEW_RECOMMENDED` n'est JAMAIS
appliqué par le pipeline : il n'existe que pour la revue.
"""

from __future__ import annotations

import argparse
import html
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.services import skirting as sk
from scripts.review_skirting_separation_v2 import (
    BLEU,
    CYAN,
    JAUNE,
    VERT,
    _bord,
    _ecrire,
    _photo,
    _polyligne,
    _teinte,
    _texte,
    charger,
    rendu_parquet,
    vue_zoom,
)

RACINE = Path(__file__).resolve().parents[1]
SORTIE = RACINE / "review/skirting-separation-v3"
CRITIQUES = ["petite-piece", "chambre", "sejour", "entree-cadree", "piece-claire",
             "premibel-piano"]
V2 = replace(sk.PARAMETRES, modele_bande=False)
ROUGE = (235, 30, 30)
VUES = ["01-original", "02-v2", "03-v3", "04-top-edge", "05-bottom-edge", "06-band",
        "07-texture", "08-diff", "09-render-v2", "10-render-v3", "11-zoom2"]


def _iou_reference(m: np.ndarray) -> float | None:
    """IoU contre la référence éditoriale du petit bureau (pas une vérité terrain certifiée)."""
    dossier = RACINE / "review/automatic-import-reference-v1"
    sol = cv2.imread(str(dossier / "reference-controlled-floor.png"), 0)
    alpha = cv2.imread(str(dossier / "reference-controlled-alpha.png"), 0)
    if sol is None or alpha is None or sol.shape != m.shape:
        return None
    ref = (sol > 127) & ~(alpha > 127)
    return round(float((ref & m).sum() / (ref | m).sum()), 4)


def vue_masque(img: np.ndarray, base: np.ndarray, m: np.ndarray, titre: list[str]
               ) -> np.ndarray:
    out = _teinte(img, m, (60, 200, 120), 0.35)
    out = _teinte(out, base & ~m, ROUGE, 0.85)
    out[_bord(m)] = BLEU
    return _texte(out, titre)


def vue_traces(img: np.ndarray, base: np.ndarray, sep: sk.SeparationPlinthe, quoi: str
               ) -> np.ndarray:
    """04 haut (jaune), 05 bas (cyan), 06 bande remplie, sur le bord actuel bleu."""
    out = (img * 0.6).astype(np.uint8)
    out[_bord(base)] = BLEU
    ep = max(2, img.shape[1] // 700)
    for s in sep.segments:
        if quoi == "haut":
            _polyligne(out, [(x, yt) for x, _, yt, _ in s.trace], JAUNE, ep)
        elif quoi == "bas":
            _polyligne(out, [(x, yb) for x, _, _, yb in s.trace], CYAN, ep)
        else:
            haut = [(x, yt) for x, _, yt, _ in s.trace]
            bas = [(x, yb) for x, _, _, yb in reversed(s.trace)]
            if len(haut) >= 2:
                couleur = VERT if s.etat == sk.SKIRTING_CONFIDENT else (
                    JAUNE if s.etat == sk.SKIRTING_REVIEW_RECOMMENDED else ROUGE)
                calque = out.copy()
                cv2.fillPoly(calque, [np.round(np.array(haut + bas)).astype(np.int32)], couleur)
                out = np.asarray(cv2.addWeighted(calque, 0.45, out, 0.55, 0), np.uint8)
    titres = {"haut": "TOP EDGE (jaune) - bord actuel bleu",
              "bas": "BOTTOM EDGE (cyan) - bord actuel bleu",
              "bande": "BAND : vert = coupée, jaune = revue, rouge = refusée"}
    return _texte(out, [titres[quoi], f"V3 {sep.etat}  r={sep.ratio}"])


def vue_profil(img: np.ndarray, horizon: float, sep: sk.SeparationPlinthe) -> np.ndarray:
    """07 : profil aligné du segment le plus long + indices de bande."""
    larg, haut_img = 900, 520
    out = np.full((haut_img, larg, 3), 250, np.uint8)
    segs = [s for s in sep.segments if s.bande]
    if not segs or sep.ratio is None:
        return _texte(out, ["pas de segment jugé"])
    s = max(segs, key=lambda q: q.x1 - q.x0)
    e1, _ = sk.gradient_vertical(sk._lab(img), 1.0, 1.0)
    xs = np.arange(s.x0, s.x1)
    tr = np.array(s.trace)
    a, b = np.polyfit(tr[:, 0], tr[:, 2], 1)
    prof = sk.profil_aligne(e1, xs, a * xs + b, sep.ratio, horizon * img.shape[0])
    u = sk.PROFIL_U
    x0, x1, y0, y1 = 60, larg - 20, 60, 330
    px = x0 + (u - u.min()) / (u.max() - u.min()) * (x1 - x0)
    py = y1 - prof / max(1e-6, float(prof.max())) * (y1 - y0)
    for uu, col in ((0.0, JAUNE), (1.0, CYAN)):
        xx = int(x0 + (uu - u.min()) / (u.max() - u.min()) * (x1 - x0))
        cv2.line(out, (xx, y0), (xx, y1), col, 2)
    cv2.polylines(out, [np.stack([px, py], 1).astype(np.int32).reshape(-1, 1, 2)], False,
                  (30, 30, 30), 2, cv2.LINE_AA)
    lignes = [f"segment x {s.x0}-{s.x1}  {s.etat}",
              "profil aligne : u=0 haut (jaune), u=1 bas predit (cyan)"]
    for k in ("DUAL_EDGE", "WALL_ATTACHMENT", "TEXTURE_DIFFERENCE", "GRADIENT_ORIENTATION",
              "INTERIOR_CONSISTENCY", "ALIGNED_JOINT", "BAND_CONFIDENCE"):
        lignes.append(f"{k} {s.bande.get(k)}")
    lignes.append(f"GEOMETRY {s.composantes.get('GEOMETRY')}  V2 conf {s.confiance}")
    for i, t in enumerate(lignes):
        cv2.putText(out, t, (14, 360 + 17 * i if i >= 2 else 22 + 20 * i),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (20, 20, 20), 1, cv2.LINE_AA)
    return out


def vue_diff(img: np.ndarray, base: np.ndarray, m2: np.ndarray, m3: np.ndarray) -> np.ndarray:
    """Rouge = retiré par V3 ; vert = retiré par V2 mais gardé par V3 ; gris = inchangé."""
    gris = cv2.cvtColor(cv2.cvtColor(img, cv2.COLOR_RGB2GRAY), cv2.COLOR_GRAY2RGB)
    out = (gris * 0.55).astype(np.uint8)
    out[base & m3] = (out[base & m3] * 0.4 + 150 * 0.6).astype(np.uint8)
    out[base & ~m2 & m3] = VERT
    out[base & ~m3] = ROUGE
    return out


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("--cache", type=Path, default=None)
    opts = args.parse_args()
    SORTIE.mkdir(parents=True, exist_ok=True)
    donnees = charger(opts.cache)
    lignes: list[dict[str, Any]] = []
    for sid, d in donnees.items():
        base = d["mask"]
        ligne: dict[str, Any] = {"id": sid, "floorPixels": int(base.sum())}
        if d["horizon"] is None:
            ligne.update(v2State="NO_HORIZON", v3State="NO_HORIZON", identical=True)
            lignes.append(ligne)
            continue
        img = _photo(d["image"])
        s2 = sk.separer_plinthe_sure(base, img, d["horizon"], d["labels"], V2)
        s3 = sk.separer_plinthe_sure(base, img, d["horizon"], d["labels"])
        m2, m3 = s2.masque, s3.masque
        cand = s3.candidat if s3.candidat is not None else m3
        confs = [s.bande.get("BAND_CONFIDENCE", 0.0) for s in s3.segments if s.bande]
        ligne.update(
            v2State=s2.etat, v3State=s3.etat, stateChanged=s2.etat != s3.etat,
            v2Removed=int((base & ~m2).sum()), v3Removed=int((base & ~m3).sum()),
            v3CandidateRemoved=int((base & ~cand).sum()),
            restoredVsV2=int((base & ~m2 & m3).sum()),
            identical=bool(np.array_equal(m3, base)), maskChangedVsV2=not np.array_equal(m2, m3),
            risk=s3.risque, failsafe=s3.failsafe, ratio=s3.ratio, reasons=s3.raisons,
            bandConfidenceMax=round(max(confs), 3) if confs else None,
            validation="automatic-unvalidated", ms=s3.temps_ms,
            segments=[{"x0": s.x0, "x1": s.x1, "state": s.etat, "reasons": s.raisons,
                       "v2Confidence": s.confiance, "margin": s.marge, "band": s.bande}
                      for s in s3.segments])
        if sid == "petite-piece":
            ligne["iouReference"] = {"current": _iou_reference(base), "v2": _iou_reference(m2),
                                     "v3": _iou_reference(m3),
                                     "v3Candidate": _iou_reference(cand)}
        lignes.append(ligne)
        dossier = SORTIE / sid
        dossier.mkdir(exist_ok=True)
        _ecrire(dossier / "08-diff.jpg", vue_diff(img, base, m2, cand))
        critique = (sid in CRITIQUES or ligne["stateChanged"] or ligne["maskChangedVsV2"]
                    or s3.etat == sk.SKIRTING_REVIEW_RECOMMENDED)
        if not critique:
            continue
        ligne["critical"] = True
        nom_cand = ("CANDIDAT V3 NON APPLIQUÉ" if s3.etat == sk.SKIRTING_REVIEW_RECOMMENDED
                    else "V3 appliqué")
        _ecrire(dossier / "01-original.jpg", img)
        _ecrire(dossier / "02-v2.jpg", vue_masque(
            img, base, m2, [f"V2 {s2.etat} - rouge = retiré ({ligne['v2Removed']} px)"]))
        _ecrire(dossier / "03-v3.jpg", vue_masque(
            img, base, cand, [f"{nom_cand} - {s3.etat}",
                              f"rouge = retiré ({ligne['v3CandidateRemoved']} px)"]))
        _ecrire(dossier / "04-top-edge.jpg", vue_traces(img, base, s3, "haut"))
        _ecrire(dossier / "05-bottom-edge.jpg", vue_traces(img, base, s3, "bas"))
        _ecrire(dossier / "06-band.jpg", vue_traces(img, base, s3, "bande"))
        _ecrire(dossier / "07-texture.jpg", vue_profil(img, d["horizon"], s3))
        _ecrire(dossier / "08-diff.jpg", vue_diff(img, base, m2, cand))
        r2 = rendu_parquet(img, m2, d["quad"])
        r3 = rendu_parquet(img, cand, d["quad"])
        if r2 is not None and r3 is not None:
            _ecrire(dossier / "09-render-v2.jpg", _texte(r2, ["parquet - masque V2"]))
            _ecrire(dossier / "10-render-v3.jpg", _texte(r3, [f"parquet - {nom_cand}"]))
            zone = (base & ~cand) | (base & ~m2)
            if not zone.any():
                zone = _bord(base) & (np.arange(base.shape[0])[:, None]
                                      > d["horizon"] * base.shape[0])
            if zone.any():
                _ecrire(dossier / "11-zoom2.jpg", vue_zoom(r2, r3, zone, ("V2", nom_cand)))
        print(sid, s2.etat, "->", s3.etat, ligne["v3CandidateRemoved"], flush=True)
    (SORTIE / "report.json").write_text(json.dumps(lignes, ensure_ascii=False, indent=2) + "\n",
                                        encoding="utf-8")
    (SORTIE / "index.html").write_text(page_index(lignes), encoding="utf-8")
    (SORTIE / "compare.html").write_text(page_compare(lignes), encoding="utf-8")


def page_index(lignes: list[dict[str, Any]]) -> str:
    rangs = []
    for li in lignes:
        sid = html.escape(li["id"])
        lien = f'<a href="#{sid}">{sid}</a>' if li.get("critical") else sid
        classe = "chg" if li.get("stateChanged") or li.get("maskChangedVsV2") else ""
        diff = (f"<img loading=lazy src='{sid}/08-diff.jpg' alt=''>"
                if (SORTIE / li["id"] / "08-diff.jpg").exists() else "")
        rangs.append(
            f"<tr class='{classe}'><td>{lien}</td><td>{html.escape(str(li.get('v2State')))}</td>"
            f"<td>{html.escape(str(li.get('v3State')))}</td><td>{li.get('v2Removed', 0)}</td>"
            f"<td>{li.get('v3Removed', 0)}</td><td>{li.get('v3CandidateRemoved', 0)}</td>"
            f"<td>{li.get('restoredVsV2', 0)}</td><td>{li.get('risk') or ''}</td>"
            f"<td>{li.get('bandConfidenceMax') or ''}</td>"
            f"<td>{html.escape(', '.join(li.get('reasons') or []))}</td><td>{diff}</td></tr>")
    blocs = []
    for li in lignes:
        if not li.get("critical"):
            continue
        sid = html.escape(li["id"])
        figures = "".join(
            f"<figure><img loading=lazy src='{sid}/{v}.jpg' alt='{v}'>"
            f"<figcaption>{v}</figcaption></figure>"
            for v in VUES if (SORTIE / li["id"] / f"{v}.jpg").exists())
        iou = (f"<p>IoU référence éditoriale : {html.escape(json.dumps(li['iouReference']))}</p>"
               if "iouReference" in li else "")
        blocs.append(f"<section id='{sid}'><h2>{sid} — V2 {html.escape(li['v2State'])} → V3 "
                     f"{html.escape(li['v3State'])}</h2>{iou}<div class=grille>{figures}</div>"
                     f"</section>")
    return f"""<!doctype html><html lang=fr><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Plinthe V3 — revue</title>
<style>body{{font:14px/1.45 system-ui,sans-serif;margin:16px;background:#fafaf7;color:#222}}
table{{border-collapse:collapse;width:100%}}
td,th{{border:1px solid #ccc;padding:4px 6px;vertical-align:top}}td img{{width:170px}}
tr.chg{{background:#fff4d6}}.grille{{display:grid;
grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:8px}}figure{{margin:0}}
figure img{{width:100%}}section{{margin-top:28px}}</style>
<h1>Séparation sol / plinthe — V2 contre V3 (modèle bande)</h1>
<p>Les candidats sont AUTOMATIQUES et NON VALIDÉS (<code>automatic-unvalidated</code>).
Une scène en <code>SKIRTING_REVIEW_RECOMMENDED</code> n'applique rien : son candidat
n'existe que pour la revue. 08-diff : rouge = retiré par le candidat V3 · vert = retiré
par V2 mais gardé par V3 · gris = inchangé.
<a href="compare.html">Comparer / accepter / refuser</a>.</p>
<table><tr><th>scène</th><th>état V2</th><th>état V3</th><th>V2 retirés</th>
<th>V3 retirés</th><th>V3 candidat</th><th>restaurés vs V2</th><th>risque</th>
<th>confiance bande max</th><th>raisons V3</th><th>diff</th></tr>{''.join(rangs)}</table>
{''.join(blocs)}</html>"""


def page_compare(lignes: list[dict[str, Any]]) -> str:
    scenes = [li["id"] for li in lignes if li.get("critical")]
    return """<!doctype html><html lang=fr><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Plinthe V3 — comparaison</title>
<style>body{font:14px system-ui,sans-serif;margin:16px;background:#111;color:#eee}
.stage{position:relative;max-width:1400px}.stage img{width:100%;display:block}
#haut{position:absolute;inset:0}
button,select,input,textarea{font:inherit;min-height:40px;margin:4px 4px 4px 0}
.note{color:#fc6}</style>
<h1>Plinthe V3 — SOURCE / V2 / CANDIDAT V3</h1>
<p class=note>Candidat AUTOMATIQUE, NON VALIDÉ : ce n'est pas une vérité terrain humaine.</p>
<label>Scène <select id=scene></select></label>
<label>Gauche <select id=gauche></select></label><label>Droite <select id=droite></select></label>
<input id=curseur type=range min=0 max=100 value=50 aria-label="Curseur de comparaison">
<button id=bascule type=button>Basculer</button>
<div class=stage><img id=bas alt=""><img id=haut alt=""></div>
<p><button id=accepter type=button>Accepter le candidat V3</button>
<button id=refuser type=button>Refuser</button>
<button id=corriger type=button>Corriger (ouvrir l'annotateur)</button></p>
<textarea id=note rows=2 cols=60 placeholder="Commentaire (facultatif)"></textarea>
<p><button id=exporter type=button>Exporter les décisions (JSON)</button> <span id=etat></span></p>
<script>
const SCENES=""" + json.dumps(scenes) + """;
const VUES={'01-original':'Source','02-v2':'V2','03-v3':'Candidat V3','06-band':'Bande',
'09-render-v2':'Parquet V2','10-render-v3':'Parquet candidat V3'};
const $=id=>document.getElementById(id),CLE='ppai-skirting-v3-decisions';
const lire=()=>{try{return JSON.parse(localStorage.getItem(CLE)||'{}')}catch{return {}}};
const ecrire=d=>{try{localStorage.setItem(CLE,JSON.stringify(d))}catch{}};
for(const s of SCENES)$('scene').add(new Option(s,s));
for(const [k,v] of Object.entries(VUES)){
 $('gauche').add(new Option(v,k));$('droite').add(new Option(v,k));}
$('gauche').value='02-v2';$('droite').value='03-v3';
function maj(){const s=$('scene').value;$('bas').src=s+'/'+$('gauche').value+'.jpg';
 $('haut').src=s+'/'+$('droite').value+'.jpg';
 $('haut').style.clipPath='inset(0 0 0 '+$('curseur').value+'%)';
 const d=lire()[s];
 $('etat').textContent=d?('décision : '+d.decision+' ('+d.at+')'):'automatic-unvalidated';}
function decider(decision){const d=lire(),s=$('scene').value;
 d[s]={decision,note:$('note').value,at:new Date().toISOString(),
  candidate:'automatic-v3',validation:'human',humanGroundTruth:false};
 ecrire(d);maj();}
for(const id of ['scene','gauche','droite','curseur'])$(id).oninput=maj;
$('bascule').onclick=()=>{$('curseur').value=$('curseur').value>50?0:100;maj();};
$('accepter').onclick=()=>decider('accepted');$('refuser').onclick=()=>decider('rejected');
$('corriger').onclick=()=>{decider('needs_correction');
 window.open('../../tools/annotate.html','_blank');};
$('exporter').onclick=()=>{
 const b=new Blob([JSON.stringify(lire(),null,2)],{type:'application/json'});
 const a=document.createElement('a');a.href=URL.createObjectURL(b);
 a.download='skirting-v3-decisions.json';a.click();};
const q=new URLSearchParams(location.search).get('scene');
if(q&&SCENES.includes(q))$('scene').value=q;
maj();
</script></html>"""


if __name__ == "__main__":
    main()
