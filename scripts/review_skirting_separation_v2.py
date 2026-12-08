"""Revue de la séparation sol / plinthe V2 contre le masque courant et la V1.

    python -m scripts.review_skirting_separation_v2

Pour chaque photo de ``web/data/rooms.json`` : masque courant (passe globale +
bord ×2), V1 (figée, ``app.services.skirting_v1``), V2 (``app.services.skirting``).
Écrit sous ``review/skirting-separation-v2/`` (non versionné) :

* ``index.html`` : matrice des 24 scènes (CURRENT / V1 / V2 / état / pixels
  retirés / sol restauré / failsafe) et liens ;
* ``compare.html`` : outil source / masque courant / candidat V2 (curseur,
  bascule) avec Accepter / Refuser / Corriger. Le candidat est AUTOMATIQUE :
  ce n'est PAS une vérité terrain humaine ;
* par scène : ``07-diff.jpg`` (rouge = sol retiré par V2, vert = sol que la V1
  retirait et que la V2 restaure, gris = sol inchangé) ; par scène critique,
  les vues 01 à 10, dont le parquet rendu avec le masque courant et le masque
  V2 (même texture, même caméra, même lumière, même cadrage) ;
* ``report.json``.

Le rendu parquet est un rendu de REVUE en Python (homographie du carré de
référence de la scène, ombrage pris dans la photo) : il sert à comparer deux
masques à l'identique, pas à juger le moteur WebGL.
"""

from __future__ import annotations

import argparse
import html
import json
import pickle
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.services import skirting as v2
from app.services import skirting_v1 as v1

RACINE = Path(__file__).resolve().parents[1]
SORTIE = RACINE / "review/skirting-separation-v2"
TEXTURE_M = (1.2, 1.2)  # la texture de revue couvre 1,2 m × 1,2 m de sol
CRITIQUES = ["petite-piece", "sejour", "entree-cadree", "piece-claire", "premibel-piano"]

BLEU, JAUNE, CYAN = (40, 110, 255), (255, 220, 0), (0, 230, 255)
VERT, ROUGE, GRIS = (40, 210, 70), (235, 30, 30), (150, 150, 150)


def charger(cache: Path | None) -> dict[str, dict[str, Any]]:
    """Masque courant, horizon, quad, labels par scène (une inférence par photo)."""
    if cache and cache.exists():
        donnees: dict[str, dict[str, Any]] = pickle.loads(cache.read_bytes())
        return donnees
    from app.services import floor_semantic as fs
    from app.services.floor_highres import raffiner_bord
    from app.services.floor_scene import build_experimental_scene

    rooms = json.loads((RACINE / "web/data/rooms.json").read_text(encoding="utf-8"))
    eng = fs.OneFormerFloor()
    donnees = {}
    for sc in rooms["scenes"]:
        img = _photo(sc["image"])
        seg = eng.segment(img)
        m = raffiner_bord(img, seg.mask.astype(bool), eng.probabilite_sol).masque
        e = build_experimental_scene(m, img.shape[1], img.shape[0], image_rgb=img,
                                     quality_pass=True)
        g = e.geometry
        donnees[sc["id"]] = {"image": sc["image"], "mask": m,
                             "labels": None if seg.labels is None else seg.labels.astype(np.uint8),
                             "horizon": g.horizon if g else None, "quad": g.quad if g else None}
        print("analyse", sc["id"], flush=True)
    if cache:
        cache.write_bytes(pickle.dumps(donnees))
    return donnees


def _photo(nom: str) -> np.ndarray:
    bgr = cv2.imread(str(RACINE / "web/assets/images" / nom))
    if bgr is None:
        raise FileNotFoundError(nom)
    rgb: np.ndarray = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    return rgb


def _ecrire(nom: Path, rgb: np.ndarray) -> None:
    cv2.imwrite(str(nom), cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 87])


def _bord(m: np.ndarray) -> np.ndarray:
    m8 = m.astype(np.uint8)
    bord: np.ndarray = (m8 - cv2.erode(m8, np.ones((3, 3), np.uint8))) > 0
    return bord


def _teinte(img: np.ndarray, zone: np.ndarray, couleur: tuple[int, int, int], a: float
            ) -> np.ndarray:
    out = img.copy()
    out[zone] = (out[zone] * (1 - a) + np.array(couleur) * a).astype(np.uint8)
    return out


def _texte(img: np.ndarray, lignes: list[str]) -> np.ndarray:
    out = img.copy()
    taille = max(0.5, img.shape[1] / 1900)
    for i, t in enumerate(lignes):
        y = int(30 * taille / 0.8) * (i + 1)
        cv2.putText(out, t, (10, y), cv2.FONT_HERSHEY_SIMPLEX, taille, (0, 0, 0), 4)
        cv2.putText(out, t, (10, y), cv2.FONT_HERSHEY_SIMPLEX, taille, (255, 255, 255), 1)
    return out


def vue_masque(img: np.ndarray, m: np.ndarray, retire: np.ndarray | None, titre: list[str]
               ) -> np.ndarray:
    out = _teinte(img, m, (60, 200, 120), 0.35)
    if retire is not None:
        out = _teinte(out, retire, ROUGE, 0.85)
    out[_bord(m)] = BLEU
    return _texte(out, titre)


def vue_diff(img: np.ndarray, courant: np.ndarray, m1: np.ndarray, m2: np.ndarray) -> np.ndarray:
    """Rouge = retiré par V2 ; vert = retiré par V1 mais gardé par V2 ; gris = inchangé."""
    gris = cv2.cvtColor(cv2.cvtColor(img, cv2.COLOR_RGB2GRAY), cv2.COLOR_GRAY2RGB)
    out = (gris * 0.55).astype(np.uint8)
    out[courant & m2] = (out[courant & m2] * 0.4 + np.array(GRIS) * 0.6).astype(np.uint8)
    out[courant & ~m1 & m2] = VERT
    out[courant & ~m2] = ROUGE
    return out


def _polyligne(img: np.ndarray, pts: list[tuple[float, float]], couleur: tuple[int, int, int],
               ep: int) -> None:
    if len(pts) >= 2:
        arr = np.round(np.asarray(pts)).astype(np.int32).reshape(-1, 1, 2)
        cv2.polylines(img, [arr], False, couleur, ep, cv2.LINE_AA)


def vue_candidats(img: np.ndarray, courant: np.ndarray, sep: v2.SeparationPlinthe
                  ) -> np.ndarray:
    out = (img * 0.6).astype(np.uint8)
    out[_bord(courant)] = BLEU
    ep = max(2, img.shape[1] // 700)
    for s in sep.segments:
        _polyligne(out, [(x, yt) for x, _, yt, _ in s.trace], JAUNE, ep)
        _polyligne(out, [(x, yb) for x, _, _, yb in s.trace], CYAN, ep)
    return _texte(out, ["bleu = bord actuel  jaune = haut candidat  cyan = bas candidat",
                        f"V2 {sep.etat}  r={sep.ratio}  pic={sep.pic}"])


def vue_selection(img: np.ndarray, sep: v2.SeparationPlinthe) -> np.ndarray:
    out = (img * 0.6).astype(np.uint8)
    ep = max(2, img.shape[1] // 700)
    for s in sep.segments:
        if s.etat != v2.SKIRTING_CONFIDENT:
            _polyligne(out, [(x, yb) for x, _, _, yb in s.trace], ROUGE, ep)
            x, y = s.trace[len(s.trace) // 2][0], s.trace[len(s.trace) // 2][3]
            raison = (s.raisons or [s.etat])[0][:28]
            cv2.putText(out, raison, (int(x), int(y) + 22), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                        ROUGE, 1, cv2.LINE_AA)
    out[_bord(sep.masque)] = VERT
    return _texte(out, ["vert = contour retenu   rouge = candidat rejeté (raison)",
                        f"{sep.etat}  marge={sep.marge}  risque={sep.risque}  "
                        f"retirés={sep.pixels_retires}"])


_TEX: np.ndarray | None = None


def texture_revue(cote: int = 1200) -> np.ndarray:
    """Chêne procédural raccordable (déterministe) : lames de 12 cm, joints fins.

    Une texture de terrasse avait des vides noirs entre lames : elle masquait
    justement le liseré qu'on veut juger. Ici, rien que du bois continu.
    """
    rng = np.random.default_rng(11)
    tex = np.zeros((cote, cote, 3), np.float32)
    lame = cote // 10  # 12 cm
    grain = cv2.GaussianBlur(rng.normal(0, 1, (cote, cote)).astype(np.float32), (0, 0),
                             sigmaX=9, sigmaY=0.8)
    for i in range(10):
        y0 = i * lame
        x = int(rng.integers(0, cote))
        while x < 2 * cote:
            long = int(rng.integers(cote // 2, cote))
            teinte = np.array([170, 118, 72], np.float32) * rng.uniform(0.85, 1.12)
            xs = np.arange(x, min(x + long, 2 * cote)) % cote
            tex[y0:y0 + lame, xs] = teinte
            tex[y0:y0 + lame, xs[0]] *= 0.6  # joint de bout
            x += long
        tex[y0, :] *= 0.6  # joint long
    tex *= (1 + 0.10 * grain[..., None] / max(1e-6, float(grain.std())))
    resultat: np.ndarray = np.clip(tex, 0, 255)
    return resultat


def rendu_parquet(img: np.ndarray, m: np.ndarray, quad: list[tuple[float, float]] | None
                  ) -> np.ndarray | None:
    """Parquet posé sous `m` : même texture, caméra, lumière, cadrage pour tous les masques."""
    global _TEX
    if quad is None:
        return None
    if _TEX is None:
        _TEX = texture_revue()
    tex_src = _TEX
    h, w = m.shape
    dst = np.array([[x * w, y * h] for x, y in quad], np.float32)
    src = np.array([[0, 0], [4, 0], [4, 4], [0, 4]], np.float32)
    inv = np.linalg.inv(cv2.getPerspectiveTransform(src, dst))
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    den = inv[2, 0] * xs + inv[2, 1] * ys + inv[2, 2]
    den = np.where(np.abs(den) < 1e-6, 1e-6, den)
    u = (inv[0, 0] * xs + inv[0, 1] * ys + inv[0, 2]) / den
    v = (inv[1, 0] * xs + inv[1, 1] * ys + inv[1, 2]) / den
    th, tw = tex_src.shape[:2]
    mx = np.clip(u / TEXTURE_M[0] * tw, -1e6, 1e6).astype(np.float32)
    my = np.clip(v / TEXTURE_M[1] * th, -1e6, 1e6).astype(np.float32)
    tex = cv2.remap(tex_src, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
    gris = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_RGB2GRAY).astype(np.float32), (0, 0), 2)
    ref = float(np.median(gris[m])) if m.any() else 128.0
    ombre = np.clip(gris / max(ref, 1.0), 0.35, 1.6) ** 0.8
    out = img.astype(np.float32)
    out[m] = np.clip(tex[m] * ombre[m][:, None], 0, 255)
    resultat: np.ndarray = out.astype(np.uint8)
    return resultat


def _boite(zone: np.ndarray, marge: int, forme: tuple[int, int]) -> tuple[int, int, int, int]:
    ys, xs = np.nonzero(zone)
    h, w = forme
    return (max(0, ys.min() - marge), min(h, ys.max() + marge),
            max(0, xs.min() - marge), min(w, xs.max() + marge))


def vue_zoom(a: np.ndarray, b: np.ndarray, zone: np.ndarray, titres: tuple[str, str]
             ) -> np.ndarray:
    y0, y1, x0, x1 = _boite(zone, 40, zone.shape)
    # Une fenêtre de taille raisonnable autour de la zone (le pire endroit).
    if x1 - x0 > 700:
        cx = int(np.median(np.nonzero(zone)[1]))
        x0, x1 = max(0, cx - 350), min(zone.shape[1], cx + 350)
        sous = zone[:, x0:x1]
        if sous.any():
            ys = np.nonzero(sous)[0]
            y0, y1 = max(0, ys.min() - 40), min(zone.shape[0], ys.max() + 40)
    ech = min(3.0, 760 / max(1, x1 - x0))
    vues = []
    for img, t in zip((a, b), titres, strict=True):
        c = cv2.resize(img[y0:y1, x0:x1], None, fx=ech, fy=ech, interpolation=cv2.INTER_NEAREST)
        vues.append(_texte(c, [t]))
    sep = np.full((vues[0].shape[0], 8, 3), 255, np.uint8)
    return np.hstack([vues[0], sep, vues[1]])


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("--cache", type=Path, default=None,
                      help="pickle des analyses (évite de relancer OneFormer)")
    opts = args.parse_args()
    SORTIE.mkdir(parents=True, exist_ok=True)
    donnees = charger(opts.cache)
    v1.DEJA_AU_BAS = 0.7  # la V1 telle que livrée
    lignes: list[dict[str, Any]] = []
    for sid, d in donnees.items():
        img = _photo(d["image"])
        courant = d["mask"]
        ligne: dict[str, Any] = {"id": sid, "floorPixels": int(courant.sum())}
        if d["horizon"] is None:
            ligne.update(v2State="NO_HORIZON", identical=True, v1Removed=0, v2Removed=0,
                         restoredVsV1=0, failsafe=False)
            lignes.append(ligne)
            continue
        s1 = v1.separer_plinthe(courant, img, d["horizon"], d["labels"])
        s2 = v2.separer_plinthe_sure(courant, img, d["horizon"], d["labels"])
        m1, m2 = s1.masque, s2.masque
        diag = s2.diagnostic(img.shape[1], img.shape[0])
        ligne.update(
            v1Removed=int((courant & ~m1).sum()), v2Removed=int((courant & ~m2).sum()),
            restoredVsV1=int((courant & ~m1 & m2).sum()),
            v2OnlyRemoved=int((courant & m1 & ~m2).sum()),
            v2State=s2.etat, identical=bool(np.array_equal(m2, courant)),
            failsafe=s2.failsafe, risk=s2.risque, margin=s2.marge, ratio=s2.ratio,
            peak=s2.pic, reasons=s2.raisons, heightPx=diag["heightPx"],
            ms=s2.temps_ms, segments=[{k: v for k, v in s.items() if k != "trace"}
                                      for s in diag["segments"]])
        lignes.append(ligne)
        dossier = SORTIE / sid
        dossier.mkdir(exist_ok=True)
        _ecrire(dossier / "07-diff.jpg", vue_diff(img, courant, m1, m2))
        critique = sid in CRITIQUES or s2.applique
        if not critique:
            continue
        ligne["critical"] = True
        _ecrire(dossier / "01-original.jpg", img)
        _ecrire(dossier / "02-current-mask.jpg",
                vue_masque(img, courant, None, [f"{sid} - masque courant"]))
        _ecrire(dossier / "03-v1-mask.jpg", vue_masque(
            img, m1, courant & ~m1, [f"V1 - rouge = retiré ({ligne['v1Removed']} px)"]))
        _ecrire(dossier / "04-v2-mask.jpg", vue_masque(
            img, m2, courant & ~m2, [f"V2 {s2.etat} - rouge = retiré ({ligne['v2Removed']} px)"]))
        _ecrire(dossier / "05-candidates.jpg", vue_candidats(img, courant, s2))
        _ecrire(dossier / "06-selected.jpg", vue_selection(img, s2))
        p0 = rendu_parquet(img, courant, d["quad"])
        p2 = rendu_parquet(img, m2, d["quad"])
        if p0 is not None and p2 is not None:
            _ecrire(dossier / "08-current-parquet.jpg", _texte(p0, ["parquet - masque courant"]))
            _ecrire(dossier / "09-v2-parquet.jpg", _texte(p2, [f"parquet - masque V2 ({s2.etat})"]))
            zone = courant & ~m2
            titres = ("masque courant", "masque V2")
            if not zone.any():
                zone = courant & ~m1
                titres = ("courant = V2 (V1 aurait retiré la zone)", "V2")
            if not zone.any():
                zone = _bord(courant) & (np.arange(courant.shape[0])[:, None]
                                         > d["horizon"] * courant.shape[0])
            if zone.any():
                _ecrire(dossier / "10-zoom2.jpg", vue_zoom(p0, p2, zone, titres))
        print(sid, s2.etat, ligne["v2Removed"], flush=True)
    (SORTIE / "report.json").write_text(json.dumps(lignes, ensure_ascii=False, indent=2) + "\n",
                                        encoding="utf-8")
    (SORTIE / "index.html").write_text(page_index(lignes), encoding="utf-8")
    (SORTIE / "compare.html").write_text(page_compare(lignes), encoding="utf-8")


def page_index(lignes: list[dict[str, Any]]) -> str:
    vues = ["01-original", "02-current-mask", "03-v1-mask", "04-v2-mask", "05-candidates",
            "06-selected", "07-diff", "08-current-parquet", "09-v2-parquet", "10-zoom2"]
    rangs = []
    for li in lignes:
        sid = html.escape(li["id"])
        etat = html.escape(str(li.get("v2State")))
        classe = {"SKIRTING_CONFIDENT": "ok"}.get(li.get("v2State", ""), "")
        lien = f'<a href="#{sid}">{sid}</a>' if li.get("critical") else sid
        raisons = html.escape(", ".join(li.get("reasons", []) or []))
        rangs.append(
            f"<tr class='{classe}'><td>{lien}</td><td>{li['floorPixels']}</td>"
            f"<td>{li.get('v1Removed', 0)}</td><td>{etat}</td><td>{li.get('v2Removed', 0)}</td>"
            f"<td>{li.get('restoredVsV1', 0)}</td>"
            f"<td>{'oui' if li.get('identical') else 'non'}</td>"
            f"<td>{'oui' if li.get('failsafe') else ''}</td><td>{li.get('risk') or ''}</td>"
            f"<td>{li.get('ratio') or ''}</td><td>{raisons}</td>"
            f"<td><img loading=lazy src='{sid}/07-diff.jpg' alt=''></td></tr>"
            if (SORTIE / li["id"] / "07-diff.jpg").exists() else
            f"<tr><td>{sid}</td><td>{li['floorPixels']}</td><td>0</td><td>{etat}</td>"
            f"<td>0</td><td>0</td><td>oui</td><td></td><td></td><td></td><td></td><td></td></tr>")
    blocs = []
    for li in lignes:
        if not li.get("critical"):
            continue
        sid = html.escape(li["id"])
        images = "".join(
            f"<figure><img loading=lazy src='{sid}/{v}.jpg' alt='{v}'><figcaption>{v}</figcaption>"
            f"</figure>" for v in vues if (SORTIE / li["id"] / f"{v}.jpg").exists())
        blocs.append(f"<section id='{sid}'><h2>{sid} — {html.escape(li['v2State'])}</h2>"
                     f"<p>{html.escape(json.dumps(li.get('segments', []))[:1200])}</p>"
                     f"<div class=grille>{images}</div></section>")
    return f"""<!doctype html><html lang=fr><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Plinthe V2 — revue</title>
<style>body{{font:14px/1.45 system-ui,sans-serif;margin:16px;background:#fafaf7;color:#222}}
table{{border-collapse:collapse;width:100%}}
td,th{{border:1px solid #ccc;padding:4px 6px;vertical-align:top}}
td img{{width:180px}}tr.ok{{background:#e9f7ec}}.grille{{display:grid;
grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:8px}}figure{{margin:0}}
figure img{{width:100%}}section{{margin-top:28px}}
p{{font:11px monospace;word-break:break-all}}</style>
<h1>Séparation sol / plinthe V2 — revue</h1>
<p>CURRENT = masque courant (bord ×2) · V1 = séparation livrée (désactivée) · V2 = conservatrice.
07-diff : rouge = sol retiré par V2 · vert = sol que la V1 retirait et que la V2 restaure ·
gris = inchangé. <a href="compare.html">Outil de comparaison / acceptation</a>.
Les candidats V2 sont automatiques : ce ne sont PAS des vérités terrain humaines.</p>
<table><tr><th>scène</th><th>sol (px)</th><th>V1 retirés</th><th>état V2</th><th>V2 retirés</th>
<th>restaurés vs V1</th><th>identique</th><th>failsafe</th><th>floorRemovalRisk</th><th>r</th>
<th>raisons</th><th>diff</th></tr>{''.join(rangs)}</table>{''.join(blocs)}</html>"""


def page_compare(lignes: list[dict[str, Any]]) -> str:
    scenes = [li["id"] for li in lignes if li.get("critical")]
    return """<!doctype html><html lang=fr><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Plinthe V2 — comparaison</title>
<style>body{font:14px system-ui,sans-serif;margin:16px;background:#111;color:#eee}
.stage{position:relative;max-width:1400px}.stage img{width:100%;display:block}
#haut{position:absolute;inset:0;clip-path:inset(0 0 0 50%)}
button,select,input,textarea{font:inherit;min-height:40px;margin:4px 4px 4px 0}
.note{color:#fc6}</style>
<h1>Plinthe V2 — source / masque courant / candidat V2</h1>
<p class=note>Candidat AUTOMATIQUE à valider : ce n'est pas une vérité terrain humaine.</p>
<label>Scène <select id=scene></select></label>
<label>Gauche <select id=gauche></select></label><label>Droite <select id=droite></select></label>
<input id=curseur type=range min=0 max=100 value=50 aria-label="Curseur de comparaison">
<button id=bascule type=button>Basculer</button>
<div class=stage><img id=bas alt=""><img id=haut alt=""></div>
<p><button id=accepter type=button>Accepter le candidat V2</button>
<button id=refuser type=button>Refuser</button>
<button id=corriger type=button>Corriger (ouvrir l'annotateur)</button></p>
<textarea id=note rows=2 cols=60 placeholder="Commentaire (facultatif)"></textarea>
<p><button id=exporter type=button>Exporter les décisions (JSON)</button> <span id=etat></span></p>
<script>
const SCENES=""" + json.dumps(scenes) + """;
const VUES={'01-original':'Source','02-current-mask':'Masque courant','03-v1-mask':'V1',
'04-v2-mask':'Candidat V2','08-current-parquet':'Parquet courant','09-v2-parquet':'Parquet V2'};
const $=id=>document.getElementById(id),CLE='ppai-skirting-v2-decisions';
const lire=()=>{try{return JSON.parse(localStorage.getItem(CLE)||'{}')}catch{return {}}};
const ecrire=d=>{try{localStorage.setItem(CLE,JSON.stringify(d))}catch{}};
for(const s of SCENES)$('scene').add(new Option(s,s));
for(const [k,v] of Object.entries(VUES)){
 $('gauche').add(new Option(v,k));$('droite').add(new Option(v,k));}
$('gauche').value='02-current-mask';$('droite').value='04-v2-mask';
function maj(){const s=$('scene').value;$('bas').src=s+'/'+$('gauche').value+'.jpg';
 $('haut').src=s+'/'+$('droite').value+'.jpg';
 $('haut').style.clipPath='inset(0 0 0 '+$('curseur').value+'%)';
 const d=lire()[s];
 $('etat').textContent=d?('décision : '+d.decision+' ('+d.at+')'):'pas encore de décision';}
function decider(decision){const d=lire(),s=$('scene').value;
 d[s]={decision,note:$('note').value,at:new Date().toISOString(),
  candidate:'automatic-v2',humanGroundTruth:false};
 ecrire(d);maj();}
for(const id of ['scene','gauche','droite','curseur'])$(id).oninput=maj;
$('bascule').onclick=()=>{$('curseur').value=$('curseur').value>50?0:100;maj();};
$('accepter').onclick=()=>decider('accepted');$('refuser').onclick=()=>decider('rejected');
$('corriger').onclick=()=>{decider('needs_correction');window.open('../../tools/annotate.html','_blank');};
$('exporter').onclick=()=>{
 const b=new Blob([JSON.stringify(lire(),null,2)],{type:'application/json'});
 const a=document.createElement('a');a.href=URL.createObjectURL(b);
 a.download='skirting-v2-decisions.json';a.click();};
const q=new URLSearchParams(location.search).get('scene');
if(q&&SCENES.includes(q))$('scene').value=q;
maj();
</script></html>"""


if __name__ == "__main__":
    main()
