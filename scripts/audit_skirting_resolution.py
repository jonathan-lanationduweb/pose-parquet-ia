"""Inventory every declared frozen parameter and implicit spatial stencil."""

import ast
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from app.services import skirting as sk

root = Path("review/skirting-resolution-v1")
root.mkdir(parents=True, exist_ok=True)
spatial = {
    "marge_horizon": ("reference y px", "geometric distance"),
    "hauteur_min_px": ("reference y px + source sampling floor", "projected edge separation"),
    "tolerance_bord_px": ("reference y px", "H0/H1 decision neighborhood"),
    "recherche_dessus_px": ("reference y px", "top/bottom search extent"),
    "saut_max_px": ("reference y px", "support segmentation jump"),
    "residu_angle_px": ("reference y px", "line fit residual"),
    "segment_min_colonnes": ("reference x columns", "relative wall support length"),
    "application_min_colonnes": (
        "reference x columns + source count floor",
        "relative actionable wall support",
    ),
}
rows = []
for key, value in asdict(sk.PARAMETRES).items():
    unit, dependency = spatial.get(
        key, ("dimensionless / configuration", "ratio, score, physical proportion, or policy")
    )
    rows.append(
        {
            "parameter": key,
            "currentUnit": unit,
            "currentValue": value,
            "resolutionDependence": dependency,
            "shouldScale": key in spatial,
            "category": "PROJECTED_GEOMETRY"
            if key in spatial
            else "PRODUCT_SAFETY"
            if key in ("retrait_max_fraction", "risque_max")
            else "NUMERIC_OR_DIMENSIONLESS",
        }
    )
implicit = [
    ("gradient Gaussian", "sigma=1 and 3 px", "2D spatial smoothing, scales X and Y", True),
    (
        "Sobel derivative",
        "3x3 px, /4 amplitude",
        "spatial derivative support; amplitude stays in reference-pixel units",
        True,
    ),
    ("_echantillon", "vertical +/-1 row", "rounding tolerance", True),
    ("e1m local max", "3x1 dilation", "vertical +/-1 row", True),
    ("ROI bounds", "-12 above / +30 below", "spatial buffer around projected band", True),
    ("band interior", "yt+2, max(yt+3,yb-1)", "interior sampling offsets", True),
    ("floor control strip", "yb+3, max(6,height)", "spatial offsets and sampling width", True),
    ("wall attachment", "yt-[1..5] px", "semantic sampling offset", True),
    (
        "wall/floor class samples",
        "5 samples between yt-3-height / yt-3 and yb+3 / yb+3+height",
        "offsets scale; number of samples does not",
        True,
    ),
    (
        "parallel joint search",
        "k=5..3*height+5, local maxima +/-1 row",
        "search extent and sampling stencil",
        True,
    ),
    ("near-floor edge search", "k=4..max(10,1.5*height)+4", "offset and minimum window", True),
    (
        "robust line inlier cutoff",
        "max(2 px, residual percentile 70)",
        "2 px scales; percentile does not",
        True,
    ),
    ("homogeneity smoothing", "31 columns", "horizontal spatial smoothing", True),
    (
        "aligned profile",
        "u=-0.6..3, step .05",
        "u is normalized by predicted band height; no extra scale",
        False,
    ),
    (
        "profile peak/neighbor windows",
        "+/- .1 / .2.. .4 height, interior .25.. .75",
        "fractions of projected band height",
        False,
    ),
    (
        "Lab thresholds",
        "12 deltaE, .5 / 1 / .001 stabilizers",
        "color/gradient magnitude, not spatial length",
        False,
    ),
    (
        "texture ratios",
        "0.3 orientation, ln(2), joint counts >=2",
        "dimensionless contrast/statistics",
        False,
    ),
    (
        "trace decimation",
        "n//40, minimum step1",
        "diagnostic sample count only; one grid step is numerical",
        False,
    ),
    (
        "round/ceil/clip",
        "integer index, nearest row",
        "numerical discretization; not a confidence threshold",
        False,
    ),
    ("segmentation recursion", "max depth3", "algorithmic work/partition bound", False),
    (
        "retirement hard cap",
        "3% of source baseline",
        "product safety, reapplied after mapping to source",
        False,
    ),
]
rows.extend(
    {
        "parameter": k,
        "currentUnit": u,
        "currentValue": u,
        "resolutionDependence": d,
        "shouldScale": v,
        "category": "SPATIAL_STENCIL" if v else "NUMERIC_OR_DIMENSIONLESS",
    }
    for k, u, d, v in implicit
)
(root / "parameter-audit.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
# Keep an exhaustive line-addressable literal inventory alongside the grouped audit.
source = Path("app/services/skirting.py").read_text(encoding="utf-8")
tree = ast.parse(source)
literals = [
    {"line": n.lineno, "value": n.value, "source": source.splitlines()[n.lineno - 1].strip()}
    for n in ast.walk(tree)
    if isinstance(n, ast.Constant) and type(n.value) in (int, float)
]
(root / "numeric-literals.json").write_text(json.dumps(literals, indent=2), encoding="utf-8")


def display(v: Any) -> str:
    if isinstance(v, (dict, list, tuple)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


text = [
    "# Audit des paramètres spatiaux Skirting V3",
    "",
    (
        "V3 gelée : aucun paramètre ci-dessous n’a été modifié. La variante "
        "transporte les données vers un raster de référence 1600 × 1067 ; elle "
        "n’applique pas aveuglément un multiplicateur aux scores."
    ),
    "",
    "| PARAMETER | CURRENT UNIT / VALUE | RESOLUTION DEPENDENCE | SHOULD SCALE |",
    "|---|---|---|---|",
]
for row in rows:
    text.append(
        "| "
        + row["parameter"]
        + " | "
        + display(row["currentValue"])
        + " ("
        + row["currentUnit"]
        + ") | "
        + row["resolutionDependence"]
        + " | "
        + ("YES — reference raster" if row["shouldScale"] else "NO")
        + " |"
    )
text += [
    "",
    (
        "Le minimum de 60 colonnes correspond à 3,75 % de la largeur de référence. "
        "À 800 px il représente 30 colonnes source, avec un plancher "
        "d’échantillonnage supplémentaire de 12 colonnes source. Le plancher "
        "statistique n’est pas une preuve calibrée de fiabilité."
    ),
    "",
    (
        "La bande doit encore posséder au moins les 4 pixels source exigés par le "
        "détecteur pour séparer ses arêtes et leurs voisinages. Le upsampling ne "
        "satisfait pas cette exigence."
    ),
    "",
    (
        "Les valeurs numériques epsilon, les proportions de hauteur, les "
        "coefficients de score et la limite 3 % restent sans dimension. Voir le "
        "manifeste exhaustif numeric-literals.json pour les constantes implicites "
        "et leurs lignes source."
    ),
]
Path("docs/skirting-resolution-parameter-audit.md").write_text(
    "\n".join(text) + "\n", encoding="utf-8"
)
print("Audited", len(rows), "parameter/window groups and", len(literals), "numeric literals.")
