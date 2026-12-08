"""Isolated dependency benchmarks; no app changes and no human GT generation."""

from __future__ import annotations

import argparse
import cProfile
import ctypes
import io
import json
import math
import pstats
import sys
from pathlib import Path
from time import perf_counter
from typing import Any

import cv2
import numpy as np
from PIL import Image

ROOT = Path("review/dependency-audit")


def memory_mb() -> dict[str, float]:
    if sys.platform != "win32":
        return {}
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
            (name, ctypes.c_size_t)
            for name in [
                "peak",
                "working",
                "pagedPeak",
                "paged",
                "nonpagedPeak",
                "nonpaged",
                "pagefile",
                "pagefilePeak",
            ]
        ]

    data = Counters()
    data.cb = ctypes.sizeof(data)
    get = ctypes.windll.psapi.GetProcessMemoryInfo
    get.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    if not get(wintypes.HANDLE(-1), ctypes.byref(data), data.cb):
        raise ctypes.WinError()
    return {"workingSetMB": data.working / 2**20, "peakWorkingSetMB": data.peak / 2**20}


def samples(fn: Any, runs: int = 6) -> dict[str, Any]:
    times = []
    for _ in range(runs):
        t = perf_counter()
        fn()
        times.append((perf_counter() - t) * 1000)
    return {
        "firstMs": times[0],
        "warmMedianMs": float(np.median(times[1:])),
        "warmP95Ms": float(np.percentile(times[1:], 95)),
        "timesMs": times,
    }


def prepare() -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    specs = [
        ("chair-leg", "thin-legs", [205, 370, 440, 650]),
        ("table-leg", "thin-legs", [540, 530, 750, 750]),
        ("plant-stem", "plant", [110, 250, 220, 460]),
        ("rug-fringe", "rug", [0, 430, 500, 730]),
        ("bed-fabric", "plant", [170, 490, 490, 760]),
        ("sofa-fabric", "sofa", [1130, 480, 1536, 760]),
    ]
    cases = []
    for name, scene, box in specs:
        source = cv2.imread(str(Path("review/foreground-mask-v5") / scene / "01-original.png"))
        if source is None:
            raise FileNotFoundError(f"Missing private source photo: {scene}")
        image = cv2.cvtColor(source, cv2.COLOR_BGR2RGB)
        mask = np.load(Path("review/foreground-mask-v5-1") / scene / "v51.npy", allow_pickle=False)
        x0, y0, x1, y1 = box
        rgb = image[y0:y1, x0:x1]
        coarse = mask[y0:y1, x0:x1]
        dest = ROOT / name
        dest.mkdir(exist_ok=True)
        Image.fromarray(rgb).save(dest / "source.png")
        np.save(dest / "logical.npy", coarse)
        (dest / "image.rgba").write_bytes(
            np.dstack([rgb, np.full(coarse.shape, 255, np.uint8)]).tobytes()
        )
        (dest / "coarse.bin").write_bytes((coarse.astype(np.uint8) * 255).tobytes())
        row = {
            "name": name,
            "sourceScene": scene,
            "sourceBox": box,
            "width": rgb.shape[1],
            "height": rgb.shape[0],
            "synthetic": False,
            "logicalMaskSource": "V5.1 model proposal, NOT human GT",
        }
        cases.append(row)
        (dest / "case.json").write_text(json.dumps(row), encoding="utf8")
    # Known synthetic alpha, separate from all human GT datasets.
    for name, blur in [("synthetic-thin", 0.65), ("synthetic-soft", 1.2)]:
        shape = (160, 240)
        hard = np.zeros(shape, np.uint8)
        cv2.rectangle(hard, (45, 20), (49, 145), 255, -1)
        cv2.rectangle(hard, (170, 20), (174, 145), 255, -1)
        cv2.rectangle(hard, (35, 15), (185, 30), 255, -1)
        alpha = cv2.GaussianBlur(hard.astype(np.float64) / 255, (0, 0), blur)
        f = np.array([35, 65, 45])
        b = np.array([190, 165, 125])
        rgb = np.rint(alpha[:, :, None] * f + (1 - alpha[:, :, None]) * b).astype(np.uint8)
        coarse = alpha >= 0.5
        dest = ROOT / name
        dest.mkdir(exist_ok=True)
        Image.fromarray(rgb).save(dest / "source.png")
        np.save(dest / "logical.npy", coarse)
        np.save(dest / "synthetic-alpha.npy", alpha)
        (dest / "image.rgba").write_bytes(np.dstack([rgb, np.full(shape, 255, np.uint8)]).tobytes())
        (dest / "coarse.bin").write_bytes((coarse.astype(np.uint8) * 255).tobytes())
        row = {
            "name": name,
            "width": 240,
            "height": 160,
            "synthetic": True,
            "scope": "known synthetic alpha, NOT human GT",
        }
        cases.append(row)
        (dest / "case.json").write_text(json.dumps(row), encoding="utf8")
    (ROOT / "cases.json").write_text(json.dumps(cases, indent=2), encoding="utf8")
    print(
        "Prepared", len(cases), "native crops / synthetic fixtures; no human GT written", flush=True
    )


def trimap(mask: np.ndarray, radius: int = 4) -> tuple[np.ndarray, np.ndarray]:
    inside = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5)
    outside = cv2.distanceTransform((~mask).astype(np.uint8), cv2.DIST_L2, 5)
    ridge = (
        (inside > 0)
        & (inside <= 3.1)
        & (inside >= cv2.dilate(inside, np.ones((3, 3), np.uint8)) - 0.01)
    )
    tri = np.full(mask.shape, 0.5, np.float64)
    tri[outside > radius] = 0
    tri[(inside > radius) | ridge] = 1
    return tri, ridge


def matting_case(name: str) -> None:
    dest = ROOT / name
    case = json.loads((dest / "case.json").read_text(encoding="utf8"))
    rgb = np.asarray(Image.open(dest / "source.png").convert("RGB"))
    logical = np.load(dest / "logical.npy", allow_pickle=False)
    before = memory_mb()
    tri, ridge = trimap(logical)
    if not (tri == 0).any() or not (tri == 1).any():
        raise ValueError("Insufficient trimap anchors")
    t = perf_counter()
    from pymatting import estimate_alpha_cf  # type: ignore[import-not-found]

    import_ms = (perf_counter() - t) * 1000
    image = rgb.astype(np.float64) / 255
    # A finite bound prevents an unconverged solver from running indefinitely.
    alpha = None

    def solve() -> None:
        nonlocal alpha
        alpha = estimate_alpha_cf(image, tri, cg_kwargs={"maxiter": 1000})

    timing = samples(solve, 5)
    assert alpha is not None and alpha.shape == logical.shape and np.isfinite(alpha).all()
    assert alpha.min() >= 0 and alpha.max() <= 1
    assert (alpha[tri == 0] == 0).all() and (alpha[tri == 1] == 1).all()
    assert (alpha[ridge] == 1).all()
    np.save(dest / "pymatting-alpha.npy", alpha)
    Image.fromarray(np.rint(alpha * 255).astype(np.uint8)).save(dest / "pymatting-alpha.png")
    Image.fromarray(np.rint(tri * 255).astype(np.uint8)).save(dest / "trimap.png")
    current = (
        np.frombuffer((dest / "current-alpha.bin").read_bytes(), np.uint8).reshape(logical.shape)
        / 255
    )
    Image.fromarray(np.rint(current * 255).astype(np.uint8)).save(dest / "current-alpha.png")
    unknown = tri == 0.5
    row = {
        **case,
        "importMs": import_ms,
        "timing": timing,
        "beforeImportMemory": before,
        "afterMemory": memory_mb(),
        "unknownPixels": int(unknown.sum()),
        "logicalMaskUnchanged": True,
        "currentVsCandidateMAEUnknown": float(np.abs(current - alpha)[unknown].mean()),
        "foregroundSeedPixels": int((tri == 1).sum()),
        "thinSeedPixelsRetained": int(ridge.sum()),
        "alphaGtAvailable": case["synthetic"],
        "v4Integrated": False,
    }
    if case["synthetic"]:
        gt = np.load(dest / "synthetic-alpha.npy", allow_pickle=False)
        row["syntheticMetrics"] = {
            kind: {
                "maeUnknown": float(np.abs(a - gt)[unknown].mean()),
                "maeAll": float(np.abs(a - gt).mean()),
                "backgroundSpill": float(a[gt < 0.001].sum()),
            }
            for kind, a in [("current", current), ("pymatting", alpha)]
        }
    (dest / "result.json").write_text(json.dumps(row, indent=2), encoding="utf8")
    print(name, round(timing["warmMedianMs"], 2), row["afterMemory"], flush=True)


def best_numpy(
    pixels: np.ndarray,
    yy: np.ndarray,
    xx: np.ndarray,
    nearest: np.ndarray,
    colors: np.ndarray,
    distances: np.ndarray,
    radius: int,
) -> tuple[np.ndarray, np.ndarray]:
    best = np.full(len(xx), np.inf, np.float32)
    chosen = np.zeros((len(xx), 3), np.float32)
    for dy in [-radius, 0, radius]:
        for dx in [-radius, 0, radius]:
            sy = (yy + dy).clip(0, nearest.shape[0] - 1)
            sx = (xx + dx).clip(0, nearest.shape[1] - 1)
            candidate = colors[nearest[sy, sx]]
            error = np.sum((pixels - candidate) ** 2, axis=1)
            error[distances[sy, sx] + np.hypot(dx, dy) > radius * 3] = np.inf
            take = error < best
            chosen[take] = candidate[take]
            best[take] = error[take]
    return chosen, best


def best_loop(
    pixels: np.ndarray,
    yy: np.ndarray,
    xx: np.ndarray,
    nearest: np.ndarray,
    colors: np.ndarray,
    distances: np.ndarray,
    radius: int,
) -> tuple[np.ndarray, np.ndarray]:
    best = np.full(len(xx), np.inf, np.float32)
    chosen = np.zeros((len(xx), 3), np.float32)
    for i in range(len(xx)):
        for dy in [-radius, 0, radius]:
            for dx in [-radius, 0, radius]:
                y = min(max(yy[i] + dy, 0), nearest.shape[0] - 1)
                x = min(max(xx[i] + dx, 0), nearest.shape[1] - 1)
                if np.float32(distances[y, x] + np.float32(math.hypot(dx, dy))) > radius * 3:
                    continue
                color = colors[nearest[y, x]]
                error = np.float32(0)
                for k in range(3):
                    delta = np.float32(pixels[i, k] - color[k])
                    error = np.float32(error + delta * delta)
                if error < best[i]:
                    best[i] = error
                    for k in range(3):
                        chosen[i, k] = color[k]
    return chosen, best


def numerics() -> None:
    from numba import njit  # type: ignore[import-not-found]
    from scipy import ndimage as ndi  # type: ignore[import-untyped]
    from skimage.measure import label  # type: ignore[import-not-found]
    from skimage.morphology import skeletonize  # type: ignore[import-not-found]

    from app.services.foreground_understanding import _nearest_colors, understand_foreground

    cv2.setNumThreads(2)
    mask = np.load("review/foreground-mask-v5-1/sofa/prior.npy", allow_pickle=False)
    rgb = np.asarray(Image.open("review/foreground-mask-v5/sofa/01-original.png").convert("RGB"))
    domain = np.load("review/foreground-mask-v5/sofa/support.npy", allow_pickle=False)
    results = {"sourceSize": list(mask.shape[::-1]), "memoryBefore": memory_mb()}
    for name, fn in [
        ("cvDistance5", lambda: cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5)),
        (
            "cvDistanceExact",
            lambda: cv2.distanceTransform(
                mask.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE
            ),
        ),
        ("scipyDistanceExact", lambda: ndi.distance_transform_edt(mask)),
        ("cvComponents", lambda: cv2.connectedComponents(mask.astype(np.uint8), connectivity=8)),
        ("skimageComponents", lambda: label(mask, connectivity=2)),
        ("skimageSkeleton", lambda: skeletonize(mask)),
    ]:
        results[name] = samples(fn)
    exact = ndi.distance_transform_edt(mask)
    cv_exact = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    chamfer = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5)
    results["distanceError"] = {
        "cvExactMax": float(np.max(np.abs(exact - cv_exact))),
        "cvChamferMax": float(np.max(np.abs(exact - chamfer))),
        "cvBytes": cv_exact.nbytes,
        "scipyBytes": exact.nbytes,
    }
    assert (
        abs(
            int(label(mask, connectivity=2).max())
            - (cv2.connectedComponents(mask.astype(np.uint8), connectivity=8)[0] - 1)
        )
        == 0
    )
    profile = cProfile.Profile()
    profile.runcall(understand_foreground, rgb, domain, mask)
    stream = io.StringIO()
    pstats.Stats(profile, stream=stream).sort_stats("cumtime").print_stats(15)
    (ROOT / "foreground-profile.txt").write_text(stream.getvalue(), encoding="utf8")
    radius = int(np.clip(round(max(mask.shape) / 90), 6, 18))
    inside = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5)
    outside = cv2.distanceTransform((~mask).astype(np.uint8), cv2.DIST_L2, 5)
    ridge = (
        (inside > 0)
        & (inside <= max(3.1, min(5.5, max(mask.shape) / 220)))
        & (inside >= cv2.dilate(inside, np.ones((3, 3), np.uint8)) - 0.01)
    )
    guide = cv2.cvtColor(cv2.bilateralFilter(rgb, 5, 20, 2), cv2.COLOR_RGB2LAB).astype(np.float32)
    nearest, colors, distances = _nearest_colors((inside > radius) | ridge, guide)
    yy, xx = np.nonzero(domain & (inside + outside <= radius))
    pixels = guide[yy, xx]
    args = (pixels, yy, xx, nearest, colors, distances, radius)
    # Deliberate prototype of the profiled hot loop; no njit on production code.
    compiled = njit(cache=True, fastmath=False)(best_loop)
    results["numpySeedSearch"] = samples(lambda: best_numpy(*args))
    results["numbaSeedSearch"] = samples(lambda: compiled(*args))
    a, b = best_numpy(*args), compiled(*args)
    results["numbaParity"] = {
        "colorElementsDifferent": int(np.count_nonzero(a[0] != b[0])),
        "errorElementsDifferent": int(np.count_nonzero(a[1] != b[1])),
    }
    results["memoryAfter"] = memory_mb()
    (ROOT / "numerics.json").write_text(json.dumps(results, indent=2), encoding="utf8")
    print(
        json.dumps({k: v for k, v in results.items() if k in ["distanceError", "numbaParity"]}),
        flush=True,
    )


def review() -> None:
    rows = []
    cards = []
    for case in json.loads((ROOT / "cases.json").read_text(encoding="utf8")):
        dest = ROOT / case["name"]
        if not (dest / "result.json").is_file():
            continue
        row = json.loads((dest / "result.json").read_text(encoding="utf8"))
        rows.append(row)
        figures = "".join(
            "<figure><figcaption>"
            + title
            + '</figcaption><img src="'
            + case["name"]
            + "/"
            + name
            + '"></figure>'
            for title, name in [
                ("Photo", "source.png"),
                ("Model-derived trimap, NOT GT", "trimap.png"),
                ("Current alpha", "current-alpha.png"),
                ("PyMatting CF alpha", "pymatting-alpha.png"),
            ]
        )
        cards.append(
            "<section><h2>"
            + case["name"]
            + "</h2><p>"
            + str(round(row["timing"]["warmMedianMs"], 2))
            + " ms warm; "
            + str(round(row["afterMemory"]["peakWorkingSetMB"], 1))
            + " MB peak process.</p><div>"
            + figures
            + "</div></section>"
        )
    (ROOT / "matting.json").write_text(json.dumps(rows, indent=2), encoding="utf8")
    (ROOT / "index.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>Dependency alpha audit</title><style>body'
        "{font:16px system-ui;margin:24px;background:#f5f3ef}section{padding:16px;background:w"
        "hite;margin:16px 0}section>div{display:grid;grid-template-columns:repeat(4,1fr);gap:1"
        "2px}figure{margin:0}img{width:100%;image-rendering:pixelated} @media(max-width:700px)"
        "{section>div{grid-template-columns:repeat(2,1fr)}}</style><h1>Alpha candidate audit</"
        "h1><p>Native photo crops, model-derived trimaps. No human GT. No V4 compositor change"
        " or activation. White=foreground alpha. Synthetic known-alpha tests are labelled sepa"
        "rately.</p>" + "".join(cards),
        encoding="utf8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--numerics", action="store_true")
    parser.add_argument("--matting-case")
    parser.add_argument("--review", action="store_true")
    args = parser.parse_args()
    ROOT.mkdir(parents=True, exist_ok=True)
    cv2.setNumThreads(2)
    if args.prepare:
        prepare()
    if args.numerics:
        numerics()
    if args.matting_case:
        matting_case(args.matting_case)
    if args.review:
        review()


if __name__ == "__main__":
    main()
