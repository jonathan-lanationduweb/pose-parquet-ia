"""Private real-photo SAM2 annotation comparison. Never exports human GT."""

from __future__ import annotations

import ctypes
import hashlib
import json
from pathlib import Path
from time import perf_counter

import numpy as np
from PIL import Image

from scripts.foreground_annotation_v6 import SOURCES
from scripts.foreground_proposals_v6 import ProposalBank
from scripts.sam2_annotation_v6 import SamAnnotation, read_proposal

ROOT = Path("review/sam2-annotation-eval")
CASES = [
    ("sofa", "sofa", [1230, 450, 1], [920, 280, 1535, 690], [[1450, 630, 1], [900, 700, 0]], False),
    (
        "chair",
        "thin-legs",
        [420, 390, 1],
        [335, 245, 580, 630],
        [[485, 590, 1], [350, 600, 0]],
        False,
    ),
    (
        "thin-leg",
        "thin-legs",
        [487, 550, 1],
        [448, 485, 495, 623],
        [[486, 610, 1], [470, 580, 0]],
        True,
    ),
    (
        "plant",
        "plant",
        [175, 380, 1],
        [100, 120, 195, 440],
        [[145, 242, 1], [151, 330, 1], [120, 285, 0], [130, 400, 0]],
        True,
    ),
    ("rug", "rug", [160, 550, 1], [0, 475, 430, 615], [[280, 550, 1], [420, 630, 0]], False),
]


def memory() -> dict[str, float]:
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
            (n, ctypes.c_size_t) for n in ["peak", "working", "pp", "p", "np", "n", "pf", "pfp"]
        ]

    c = Counters()
    c.cb = ctypes.sizeof(c)
    ctypes.windll.psapi.GetProcessMemoryInfo(wintypes.HANDLE(-1), ctypes.byref(c), c.cb)
    return {"workingMiB": c.working / 2**20, "peakMiB": c.peak / 2**20}


def overlay(image: Image.Image, mask: np.ndarray, target: Path) -> None:
    pixels = np.asarray(image.convert("RGB")).copy()
    pixels[mask] = (pixels[mask] * 0.55 + np.array([255, 30, 30]) * 0.45).astype(np.uint8)
    Image.fromarray(pixels).save(target)


def run(variant: str, selected: str | None = None) -> None:
    engine = SamAnnotation(SOURCES, ROOT / variant)
    existing = ROOT / (variant + "-results.json")
    rows = (
        [r for r in json.loads(existing.read_text(encoding="utf8")) if r["case"] != selected]
        if selected and existing.is_file()
        else []
    )
    for name, ident, point, box, corrections, detail in CASES:
        if selected and name != selected:
            continue
        photo = SOURCES / ident / "01-original.png"
        with Image.open(photo) as im:
            image = im.convert("RGB")
        w, h = image.size
        scene = {
            "id": ident,
            "width": w,
            "height": h,
            "sha256": hashlib.sha256(photo.read_bytes()).hexdigest(),
        }
        folder = ROOT / variant / name
        folder.mkdir(parents=True, exist_ok=True)
        image.save(folder / "01-original.png")
        auto = ProposalBank(SOURCES).entries(scene)
        baseline = np.zeros((h, w), bool)
        for p in auto:
            baseline |= p["mask"]
        overlay(image, baseline, folder / "02-v51-proposal.png")
        start = perf_counter()
        first = engine.predict(scene, {"points": [point], "box": box, "detail": detail})
        initial = read_proposal(SOURCES, scene, first["proposal"])
        overlay(image, initial, folder / "03-sam-initial.png")
        corrected = engine.predict(
            scene, {"points": [point, *corrections], "box": box, "detail": detail}, initial
        )
        final = read_proposal(SOURCES, scene, corrected["proposal"])
        overlay(image, final, folder / "04-sam-corrected.png")
        Image.fromarray(final.astype(np.uint8) * 255).save(folder / "05-proposal-mask-NOT-GT.png")
        assert final.shape == (h, w) and final.dtype == bool
        row = {
            "case": name,
            "scene": ident,
            "variant": variant,
            "sourceSize": [w, h],
            "detail": detail,
            "points": [point, *corrections],
            "box": box,
            "initial": first["timing"],
            "corrected": corrected["timing"],
            "initialArea": int(initial.sum()),
            "correctedArea": int(final.sum()),
            "changedPixels": int((initial != final).sum()),
            "promptPixels": [bool(final[int(p[1]), int(p[0])]) for p in [point, *corrections]],
            "memory": memory(),
            "wallMs": (perf_counter() - start) * 1000,
            "humanGT": "PENDING_EXPLICIT_HUMAN_REVIEW",
        }
        rows.append(row)
        print(json.dumps(row), flush=True)
        (ROOT / (variant + "-results.json")).write_text(json.dumps(rows, indent=2), encoding="utf8")


def review() -> None:
    cards = []
    for variant in ["tiny", "small"]:
        for row in json.loads((ROOT / (variant + "-results.json")).read_text(encoding="utf8")):
            name = row["case"]
            figures = "".join(
                f'<figure><img src="{variant}/{name}/{file}"><figcaption>{title}</figcaption></figure>'  # noqa: E501
                for title, file in [
                    ("Original", "01-original.png"),
                    ("V5.1 AUTOMATIC_PROPOSAL", "02-v51-proposal.png"),
                    ("SAM INITIAL — NOT GT", "03-sam-initial.png"),
                    ("SAM CORRECTED — NOT GT", "04-sam-corrected.png"),
                ]
            )
            cards.append(
                f"<section><h2>{variant} / {name}</h2><div>{figures}</div><p>FINAL HUMAN GT : EN ATTENTE DE VALIDATION HUMAINE. Aucun fichier GT créé.</p><p>Embedding {row['initial']['embeddingMs']:.0f} ms ; correction {row['corrected']['clickMs']:.0f} ms ; pic processus {row['memory']['peakMiB']:.0f} MiB</p></section>"  # noqa: E501
            )
    (ROOT / "index.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>SAM2 annotation evaluation</title><style>body{font:16px system-ui;background:#f4f2ed;margin:24px}section{background:white;padding:16px;margin:20px 0}section>div{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}figure{margin:0}img{width:100%}figcaption{font-size:12px}@media(max-width:700px){section>div{grid-template-columns:1fr 1fr}}</style><h1>SAM2 · Annotation assistance only</h1><p>Test clicks are not human ground truth. No final human approval is simulated on real photos. Thin details need pixel-level human review.</p>'  # noqa: E501
        + "".join(cards),
        encoding="utf8",
    )


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--variant", choices=["tiny", "small"])
    p.add_argument("--review", action="store_true")
    p.add_argument("--case", choices=[c[0] for c in CASES])
    a = p.parse_args()
    if a.variant:
        run(a.variant, a.case)
    if a.review:
        review()
