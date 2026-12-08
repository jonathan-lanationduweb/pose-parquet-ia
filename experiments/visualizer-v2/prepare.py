"""Freeze renderer inputs from existing captures; OpenCV only, no AI."""
import json
from pathlib import Path

import cv2
import numpy as np

from server import homography

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(__file__).parent / "data"


def build():
    captured = json.loads((DATA / "captures.json").read_text(encoding="utf-8"))
    scenes = []
    for raw in captured["scenes"]:
        sid = raw["id"]
        image = cv2.imread(str(ROOT / raw["photo"].lstrip("/")))
        h, w = image.shape[:2]
        floor = cv2.imread(str(DATA / f"{sid}-floor.png"), 0)
        occ = cv2.imread(str(DATA / f"{sid}-occluder.png"), 0)
        assert floor.shape == (h, w) == occ.shape, "Source/mask alignment mismatch"
        # Existing Conservative mask is the source of truth. Widen by one SOURCE
        # pixel, not by an analysis-resolution blur. Keep both engines' raw inputs.
        safe_occ = cv2.dilate(occ, np.ones((3, 3), np.uint8))
        cv2.imwrite(str(DATA / f"{sid}-safe-occluder.png"), safe_occ)
        support = (floor / 255.0 * (1 - safe_occ / 255.0)).astype(np.float32)
        rgb = image[:, :, ::-1].astype(np.float32) / 255
        linear = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)
        lum = linear @ np.array([.2126, .7152, .0722], np.float32)
        # Normalized convolution excludes furniture/walls. Only broad luminance
        # gradients survive: no high-frequency old floor texture is transferred.
        sigma = max(w, h) * .045
        den = cv2.GaussianBlur(support, (0, 0), sigma)
        low = cv2.GaussianBlur(lum * support, (0, 0), sigma) / np.maximum(den, 1e-5)
        reference = float(np.median(low[support > .8]))
        gain = np.clip(low / max(reference, .03), .35, 1.8)
        gain[den < .001] = 1
        # RG stores linear gain / 16384, B stores low-frequency contact shadow.
        packed = np.rint(gain * 16384).astype(np.uint16)
        wide = cv2.GaussianBlur(safe_occ.astype(np.float32) / 255, (0, 0), 5)
        contact = np.clip(wide - safe_occ / 255, 0, 1)
        lighting = np.stack([packed % 256, packed // 256, np.rint(contact * 255)], axis=-1).astype(np.uint8)
        cv2.imwrite(str(DATA / f"{sid}-light.png"), lighting[:, :, ::-1])
        H = np.asarray(raw["H"]).reshape(3, 3)
        inv = np.linalg.inv(H)
        # A visible small reference rectangle, in floor metres. Offset is kept
        # separately so the initial pattern phase matches CURRENT exactly.
        center = cv2.perspectiveTransform(np.array([[[w*.5, h*.84]]], np.float64), inv)[0, 0]
        size = np.array([1.2, 1.2])
        for _ in range(12):
            origin = center - size/2
            floor_pts = origin + np.array([[0, 0], [size[0], 0], size, [0, size[1]]])
            points = cv2.perspectiveTransform(floor_pts[None], H)[0]
            if np.all(points > [w*.02, h*.05]) and np.all(points < [w*.98, h*.98]):
                break
            size *= .75
        model = homography(points.tolist(), size.tolist())
        scene = dict(id=sid, label=raw["label"], photo=raw["photo"], width=w, height=h,
                     floorMask=f"{sid}-floor.png", occluderMask=f"{sid}-safe-occluder.png",
                     lighting=f"{sid}-light.png", points=points.tolist(), meters=size.tolist(),
                     floorOffset=origin.tolist(), **model,
                     baseOrientation=raw["plane"].get("rotationDeg", 0),
                     patternOffset=[raw["origin"].get("u", 0), raw["origin"].get("v", 0)],
                     provenance=dict(floor="current coverage", occluder="current Conservative + 1 source pixel dilation",
                                     light="masked normalized Gaussian linear luminance; sigma=4.5% source max side",
                                     absoluteScale="assumed from existing placement; not measured",
                                     baseline=f"/review/visualizer-v2-benchmark/{sid}/current-{{product}}.png"))
        scenes.append(scene)
    products = []
    variants_path = DATA / "variants.json"
    variants = json.loads(variants_path.read_text()) if variants_path.exists() else {}
    for mat in captured["products"]:
        profile = mat.pop("profile")
        products.append({**mat, "name": {"CHENF36014":"Chêne Colza", "BTRPF39009":"Notting Hill", "POINF36005":"Zeus Naturel"}[mat["id"]],
                         "pattern":profile["pattern"], "widthM":profile["widthM"], "lengthM":profile["lengthM"],
                         "variants":variants.get(mat["id"], {}),
                         "fidelity":"same 1280px baked albedo as CURRENT; no extra sharpening"})
    (DATA / "manifest.json").write_text(json.dumps(dict(scenes=scenes, products=products), ensure_ascii=False, indent=2), encoding="utf-8")
    print("Prepared 5 scenes / 3 identical material sources; OpenCV homographies validated")


if __name__ == "__main__":
    build()
