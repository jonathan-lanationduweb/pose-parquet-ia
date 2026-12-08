"""Editorial contours for Petit bureau, traced in master-image pixel coordinates."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "web/data/scenes/petite-piece.json"
REVIEW = ROOT / "review/petit-bureau-contours-v2"
W, H = 1600, 1067
POLYGONS = {
    "bureau": [
        (497, 642),
        (579, 626),
        (905, 646),
        (907, 726),
        (889, 760),
        (850, 790),
        (774, 810),
        (716, 793),
        (714, 704),
        (566, 688),
        (497, 676),
    ],
    "bureau-pied-avant": [
        (794.5, 800),
        (819.7, 803),
        (823, 840),
        (826, 880),
        (830, 920),
        (833, 960),
        (835, 988),
        (834, 995),
        (831, 999),
        (825, 1000),
        (820, 997),
        (818, 988),
        (814, 952),
        (809, 912),
        (804.5, 873),
        (800, 835),
    ],
    "bureau-pied-arriere-droit": [
        (844, 794),
        (850, 813),
        (856.5, 834),
        (862.5, 855),
        (870, 876),
        (879, 896),
        (885, 905),
        (891, 908),
        (898, 907),
        (902, 903),
        (897, 887),
        (888, 859),
        (879, 830),
        (869, 799),
        (861, 782),
    ],
    "bureau-pied-gauche": [
        (524, 699),
        (533, 750),
        (524, 778),
        (515, 809),
        (506, 842),
        (498, 874),
        (495, 885),
        (492, 889),
        (488, 887),
        (486, 883),
        (489, 869),
        (496, 841),
        (504, 810),
        (512, 778),
        (519, 747),
    ],
    "chaise-pied-avant-gauche": [
        (542.5, 781),
        (549.5, 784),
        (543.5, 808),
        (534.2, 839),
        (524.3, 871),
        (515.3, 904),
        (505.8, 936),
        (497.8, 963),
        (495.5, 969.5),
        (493.4, 972),
        (490.2, 970.8),
        (489.5, 968),
        (493.5, 953),
        (501, 928),
        (511, 896),
        (520, 864),
        (530, 831),
    ],
    "chaise-pied-arriere-centre": [
        (618.6, 807),
        (624.8, 807),
        (624.3, 835),
        (623.3, 866),
        (622.6, 881),
        (620.8, 884.7),
        (617.6, 885.5),
        (616.2, 884),
        (616.6, 870),
        (617.4, 837),
    ],
    "chaise-pied-droit": [
        (717, 788),
        (724.3, 790),
        (728.4, 819),
        (733.3, 854),
        (737.6, 888),
        (742.6, 915),
        (743.4, 920.8),
        (741.8, 923.7),
        (738.1, 924.3),
        (735.9, 921.6),
        (734.8, 909),
        (730.7, 882),
        (726, 850),
        (721, 817),
    ],
    # Lower pipes slightly extend below the skirting; do not protect the surrounding floor.
    "radiateur-tuyau-gauche": [
        (1400, 907),
        (1406, 908),
        (1410, 927),
        (1413, 939),
        (1411, 944),
        (1406, 943),
        (1403, 934),
        (1401, 922),
    ],
    "radiateur-tuyau-droit": [
        (1420, 911),
        (1426, 912),
        (1426, 933),
        (1430, 941),
        (1428, 946),
        (1422, 945),
        (1420, 938),
    ],
}
# Visible floor/skirting junction. Occluded portions follow the adjoining visible line.
# Starts/ends at the image bottom: neither side wall nor the right post is a floor.
FLOOR = [
    (42, 1067),
    (125, 1034),
    (250, 984),
    (375, 932),
    (490, 887),
    (605, 845),
    (612, 845),
    (720, 871),
    (820, 891),
    (902, 909),
    (978, 865),
    (1100, 887),
    (1200, 909),
    (1320, 932),
    (1425, 950),
    (1450, 955),
    (1580, 1067),
]
LABELS = {
    "bureau-pied-avant": "Secrétaire, pied avant",
    "bureau-pied-arriere-droit": "Secrétaire, pied arrière droit",
    "bureau-pied-gauche": "Secrétaire, pied gauche",
    "chaise-pied-arriere-centre": "Chaise, pied arrière central",
    "radiateur-tuyau-gauche": "Radiateur, tuyau gauche",
    "radiateur-tuyau-droit": "Radiateur, tuyau droit",
}
CONTACTS = {
    "bureau-pied-avant": [(824, 999), (832, 999)],
    "bureau-pied-arriere-droit": [(890, 907), (898, 907)],
    "bureau-pied-gauche": [(488, 887), (494, 887)],
    "chaise-pied-avant-gauche": [(490.5, 970), (495, 970)],
    "chaise-pied-arriere-centre": [(617, 884), (622, 884)],
    "chaise-pied-droit": [(737, 923), (742, 923)],
    "chaise-pied-avant-droit": [(631, 1028), (635.5, 1028)],
}


def points(values: list[tuple[float, float]]) -> list[dict[str, float]]:
    return [{"x": x / W, "y": y / H} for x, y in values]


def apply() -> None:
    scene = json.loads((REVIEW / "before-scene.json").read_text(encoding="utf-8"))
    lookup = {o["id"]: o for o in scene["occluders"]}
    for ident, poly in POLYGONS.items():
        if ident not in lookup:
            o = {
                "id": ident,
                "label": LABELS[ident],
                "kind": "fixture" if ident.startswith("radiateur") else "furniture",
                "depth": 0.5,
            }
            scene["occluders"].append(o)
            lookup[ident] = o
        o = lookup[ident]
        o["polygon"] = points(poly)
        o["contourPolicy"] = "source-traced"
        if ident in CONTACTS:
            o["contact"] = points(CONTACTS[ident])
    lookup["chaise-pied-avant-droit"]["contact"] = points(CONTACTS["chaise-pied-avant-droit"])
    # Existing radiator stays automatic: with the correct floor domain its gaps are wall,
    # not a newly segmented floor. Only the protruding pipes need separate source traces.
    for zone in scene["floorZones"]:
        zone["mask"]["polygon"] = points(FLOOR)
        zone["mask"]["note"] = (
            "Bord sol/plinthe relevé sur la photo master ; "
            "portions masquées interpolées entre les segments visibles. "
            "Ne change pas le plan de projection."
        )
    scene["note"] += (
        "\n\nRévision des contours : pieds du secrétaire et de la chaise repris sur la source, "
        "pied arrière ajouté, tuyaux du radiateur préservés et domaine sol recadré sous "
        "les plinthes. Tracés éditoriaux, sans GT alpha humaine certifiée ; "
        "caméra et plans conservés."
    )
    DATA.write_text(json.dumps(scene, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (REVIEW / "traces-source-px.json").write_text(
        json.dumps(
            {
                "source": [W, H],
                "polygons": POLYGONS,
                "floor": FLOOR,
                "humanAlphaGT": False,
                "provenance": (
                    "assistant-authored from the master photo, visual verification required"
                ),
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print("Applied source contours, missing leg, pipes and visible floor boundary")


if __name__ == "__main__":
    apply()
