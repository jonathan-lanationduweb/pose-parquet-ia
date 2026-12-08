"""Isolated uLayout benchmark on OUR room photos (NOT product code, separate venv).

    experiments/room-layout-ulayout/.venv/Scripts/python.exe experiments/room-layout-ulayout/run_ulayout.py

For each photo:
  1. vertical alignment from the photo's own near-vertical lines (OpenCV LSD), focal prior 0.7 x width
     (uLayout's official perspective path needs PerspectiveFields for the horizon; not used here);
  2. photo -> gravity-aligned equirectangular 512x1024 (outside the photo = black, like uLayout's
     zero cube faces for perspective inputs);
  3. uLayout (LGT-Net, best_mp3d.pth) -> ceiling / floor boundary latitude per column + corner prob;
  4. boundaries mapped back to photo pixels -> experiments/room-layout-ulayout/outputs/<scene>.json in
     the internal RoomLayoutEvidence payload format (parsed by app/services/room_layout_evidence.py).
"""

from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import torch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE / "src"))
OUT = HERE / "outputs"
PANO_H, PANO_W = 512, 1024
FOCAL_PRIOR = 0.7


def load_model():
    from model.Swim_Transformer.lgt_net import LGT_Net

    net = LGT_Net(output_name="Horizon", decoder_name="SWG_Transformer", win_size=16, depth=8, dropout=0.0, ape="lr_parameter")
    state = torch.load(HERE / "ckpt/best_mp3d.pth", map_location="cpu")
    net.load_state_dict(state["state_dict"])
    return net.eval()


def vertical_direction(gray: np.ndarray, k: np.ndarray) -> np.ndarray:
    """Camera-frame unit vector of the world vertical (pointing DOWN), from near-vertical LSD lines."""
    lsd = cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD)
    lines = lsd.detect(gray)[0]
    rows = []
    if lines is not None:
        for x0, y0, x1, y1 in lines.reshape(-1, 4):
            ln = math.hypot(x1 - x0, y1 - y0)
            if ln < 0.06 * max(gray.shape) or math.degrees(math.atan2(abs(x1 - x0), abs(y1 - y0))) > 10:
                continue
            l = np.cross([x0, y0, 1.0], [x1, y1, 1.0])
            rows.append(l / np.linalg.norm(l[:2]) * math.sqrt(ln))
    if len(rows) < 3:
        return np.array([0.0, 1.0, 0.0])
    _, _, vt = np.linalg.svd(np.array(rows))
    vz = vt[-1]
    d = np.linalg.inv(k) @ vz
    d /= np.linalg.norm(d)
    return d if d[1] > 0 else -d


def frame(down: np.ndarray) -> np.ndarray:
    """Columns = world axes (x right, y down, z forward) expressed in camera coordinates."""
    y = down / np.linalg.norm(down)
    z = np.array([0.0, 0.0, 1.0]) - y[2] * y
    z /= np.linalg.norm(z)
    x = np.cross(y, z)
    return np.column_stack([x, y, z])


def pano_rays() -> np.ndarray:
    u = (np.arange(PANO_W) + 0.5) / PANO_W * 2 * np.pi - np.pi
    v = (np.arange(PANO_H) + 0.5) / PANO_H * np.pi - np.pi / 2
    th, ph = np.meshgrid(u, v)
    return np.stack([np.cos(ph) * np.sin(th), np.sin(ph), np.cos(ph) * np.cos(th)], -1)


def to_pano(rgb: np.ndarray, k: np.ndarray, m: np.ndarray) -> np.ndarray:
    h, w = rgb.shape[:2]
    cam = pano_rays() @ m.T
    z = cam[..., 2]
    with np.errstate(divide="ignore", invalid="ignore"):
        px = k[0, 0] * cam[..., 0] / z + k[0, 2]
        py = k[1, 1] * cam[..., 1] / z + k[1, 2]
    ok = (z > 1e-6) & (px >= 0) & (px < w - 1) & (py >= 0) & (py < h - 1)
    mapx = np.where(ok, px, -1).astype(np.float32)
    mapy = np.where(ok, py, -1).astype(np.float32)
    return cv2.remap(rgb, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)


def to_image(theta: float, phi: float, k: np.ndarray, m: np.ndarray) -> tuple[float, float] | None:
    ray = np.array([math.cos(phi) * math.sin(theta), math.sin(phi), math.cos(phi) * math.cos(theta)])
    c = m @ ray
    if c[2] <= 1e-6:
        return None
    p = k @ c
    return float(p[0] / p[2]), float(p[1] / p[2])


def main() -> None:
    OUT.mkdir(exist_ok=True)
    rooms = json.loads((ROOT / "web/data/rooms.json").read_text(encoding="utf-8"))["scenes"]
    wanted = set(sys.argv[1:])
    t0 = time.perf_counter()
    net = load_model()
    load_ms = (time.perf_counter() - t0) * 1000
    torch.set_num_threads(max(1, torch.get_num_threads()))
    report = {"modelLoadMs": round(load_ms), "scenes": {}}
    for s in rooms:
        sid = s["id"]
        if wanted and sid not in wanted:
            continue
        bgr = cv2.imread(str(ROOT / "web/assets/images" / s["image"]))
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]
        f = FOCAL_PRIOR * w
        k = np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1.0]])
        t = time.perf_counter()
        down = vertical_direction(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), k)
        m = frame(down)
        pano = to_pano(rgb, k, m)
        prep_ms = (time.perf_counter() - t) * 1000
        x = torch.from_numpy(pano.astype(np.float32) / 255.0).permute(2, 0, 1)[None]
        t = time.perf_counter()
        with torch.no_grad():
            bon, cor = net(x)
        infer_ms = (time.perf_counter() - t) * 1000
        bon = bon[0].numpy()  # (2, 1024) latitude radians: [ceiling, floor]
        corner = torch.sigmoid(cor[0]).numpy().ravel() if cor is not None else None
        theta = (np.arange(PANO_W) + 0.5) / PANO_W * 2 * np.pi - np.pi
        floor_pts, ceil_pts = [], []
        for i in range(PANO_W):
            for phi, dst in ((bon[1, i], floor_pts), (bon[0, i], ceil_pts)):
                p = to_image(theta[i], float(phi), k, m)
                if p and 0 <= p[0] < w and 0 <= p[1] < h:
                    dst.append([round(p[0], 2), round(p[1], 2)])
        corners = []
        if corner is not None and corner.size == PANO_W:
            for i in range(1, PANO_W - 1):
                if corner[i] > 0.5 and corner[i] >= corner[i - 1] and corner[i] >= corner[i + 1]:
                    p = to_image(theta[i], float(bon[1, i]), k, m)
                    if p and 0 <= p[0] < w:
                        corners.append(round(p[0], 2))
        hz = np.linalg.inv(k).T @ m[:, 1]  # image of the world horizon (normal = world vertical)
        hz = hz / np.linalg.norm(hz[:2])
        visible = [i for i in range(PANO_W) if to_image(theta[i], 0.0, k, m) and 0 <= to_image(theta[i], 0.0, k, m)[0] < w]
        payload = {
            "model": "ulayout-best_mp3d", "floorBoundary": floor_pts, "ceilingBoundary": ceil_pts or None,
            "corners": corners, "horizon": [float(v) for v in hz],
            "confidence": round(float(len(floor_pts)) / max(1, len(visible)), 3),
            "alignment": {"focalPx": f, "focalSource": "prior 0.7*width", "downCamera": down.round(4).tolist()},
            "timingsMs": {"prep": round(prep_ms), "inference": round(infer_ms)},
        }  # fmt: skip
        (OUT / f"{sid}.json").write_text(json.dumps(payload), encoding="utf-8")
        ov = bgr.copy()
        for pts, col in ((floor_pts, (0, 160, 255)), (ceil_pts, (255, 200, 0))):
            for a, b in zip(pts[:-1], pts[1:], strict=False):
                if abs(a[0] - b[0]) < 8:
                    cv2.line(ov, (int(a[0]), int(a[1])), (int(b[0]), int(b[1])), col, 3, cv2.LINE_AA)
        for xc in corners:
            cv2.line(ov, (int(xc), 0), (int(xc), h), (255, 255, 255), 2)
        y0, y1 = -hz[2] / hz[1], -(hz[0] * w + hz[2]) / hz[1]
        cv2.line(ov, (0, int(y0)), (w, int(y1)), (0, 230, 255), 2)
        cv2.imwrite(str(OUT / f"{sid}-overlay.jpg"), ov, [cv2.IMWRITE_JPEG_QUALITY, 88])
        cv2.imwrite(str(OUT / f"{sid}-pano.jpg"), cv2.cvtColor(pano, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 85])
        report["scenes"][sid] = {"prepMs": round(prep_ms), "inferenceMs": round(infer_ms), "floorPoints": len(floor_pts),
                                 "corners": len(corners), "confidence": payload["confidence"]}  # fmt: skip
        print(sid, report["scenes"][sid], flush=True)
    report["peakRssMB"] = None
    try:
        import psutil  # type: ignore[import-not-found]

        report["peakRssMB"] = round(psutil.Process().memory_info().peak_wset / 1e6)
    except Exception:  # noqa: BLE001
        pass
    (OUT / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
