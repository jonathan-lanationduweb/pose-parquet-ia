"""Local material intake tool (internal, NOT part of the client site).

    python -m scripts.material_intake_server            # http://127.0.0.1:8897/

Serves tools/material-intake.html and a small JSON API over scripts.material_acquisition.
Binds 127.0.0.1 only. Originals are stored read-only in datasets/private-real/ (never in Git).
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import cv2
import numpy as np

from app.services import material_acquisition as acq
from scripts import material_acquisition as m

ROOT = m.ROOT
PORT = int(os.environ.get("PPAI_INTAKE_PORT", "8897"))
VIEWER = os.environ.get("PPAI_BASE", "http://127.0.0.1:8000")
QUEUE = ROOT / "review/material-data-acquisition-v1/material-acquisition-queue.csv"
TESTS = ROOT / "review/material-data-acquisition-v1/visualizer-tests"
PLAYWRIGHT = os.environ.get(
    "PPAI_PLAYWRIGHT_CORE",
    "C:/Users/jonat/AppData/Local/npm-cache/_npx/9833c18b2d85bc59/node_modules/playwright-core",
)
JOBS: dict[str, dict[str, Any]] = {}
LOCK = threading.Lock()
PATHS = m.DEFAULT
if (
    os.environ.get("PPAI_INTAKE_DRYRUN") == "1"
):  # technical tests: nothing touches the real intake/manifest
    PATHS = m.Paths(
        intake=ROOT / "datasets/private-real/material-intake-v1-dryrun",
        web_assets=ROOT / "web/assets/products/premibel/controlled-dryrun",
        data=ROOT / "web/assets/products/premibel/controlled-dryrun/data",
        manifest_out=ROOT / "review/material-data-acquisition-v1/dryrun/manifest",
    )


def queue_rows() -> dict[str, dict[str, str]]:
    if not QUEUE.exists():
        m.write_queue(QUEUE)
    with QUEUE.open(encoding="utf-8") as fh:
        return {r["productId"]: r for r in csv.DictReader(fh)}


def imread(path: Path | str) -> Any:
    img = cv2.imread(str(path))
    if img is None:
        raise FileNotFoundError(path)
    return img


def preview_jpeg(rgb: Any, max_side: int) -> bytes:
    h, w = rgb.shape[:2]
    k = min(1.0, max_side / max(h, w))
    if k < 1:  # display only: down-sampled, never written to the asset
        rgb = cv2.resize(
            rgb, (max(1, int(w * k)), max(1, int(h * k))), interpolation=cv2.INTER_AREA
        )
    ok, buf = cv2.imencode(
        ".jpg", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 90]
    )
    return bytes(buf.tobytes()) if ok else b""


def run_visualizer_test(pid: str) -> None:
    """CURRENT vs NEW material on test-salon, everything else identical (capture tool)."""
    out = TESTS / pid
    env = {**os.environ, "PPAI_PLAYWRIGHT_CORE": PLAYWRIGHT, "PPAI_BASE": VIEWER}
    common = [
        "node",
        "tools/renderer-realism.capture.mjs",
        "",
        "--enriched",
        "--scenes=review/material-finish-v1/scenes-finish",
        f"--out={out.relative_to(ROOT).as_posix()}",
        f"--product={pid}",
        "--only=test-salon",
    ]
    try:
        new_query = "&materialassets=1"
        if PATHS != m.DEFAULT:  # dry run: point the viewer at the dry-run acquisition index
            new_query += "&acquisitionindex=" + m.web_relative(PATHS.data / "index.json")
        for label, query in (("CURRENT", ""), ("NEW", new_query)):
            with LOCK:
                JOBS[pid]["step"] = label
            cmd = list(common)
            cmd[2] = label
            if query:
                cmd.append(f"--query={query}")
            subprocess.run(cmd, cwd=ROOT, env=env, check=True, capture_output=True, timeout=900)
        result = compare_visualizer(pid)
        with LOCK:
            JOBS[pid].update(state="done", result=result)
    except Exception as e:  # noqa: BLE001 - report to the UI
        with LOCK:
            JOBS[pid].update(state="error", error=str(e)[-800:])


def compare_visualizer(pid: str) -> dict[str, Any]:
    base = TESTS / pid
    cur = imread(base / "CURRENT/test-salon/frame.png")
    new = imread(base / "NEW/test-salon/frame.png")
    info = json.loads((base / "NEW/test-salon/info.json").read_text(encoding="utf-8"))
    h, w = cur.shape[:2]
    fg = (slice(int(0.74 * h), int(0.99 * h)), slice(int(0.28 * w), int(0.62 * w)))
    a, b = cur[fg], new[fg]
    cv2.imwrite(str(base / "full.jpg"), np.hstack([cur, new]), [cv2.IMWRITE_JPEG_QUALITY, 90])
    cv2.imwrite(str(base / "crop-100.jpg"), np.hstack([a, b]), [cv2.IMWRITE_JPEG_QUALITY, 93])
    ch, cw = a.shape[:2]
    z = [
        cv2.resize(
            x[ch // 4 : ch // 4 + ch // 2, cw // 4 : cw // 4 + cw // 2],
            None,
            fx=2,
            fy=2,
            interpolation=cv2.INTER_NEAREST,
        )
        for x in (a, b)
    ]
    cv2.imwrite(str(base / "crop-200nn.png"), np.hstack(z))
    d = np.abs(cur.astype(int) - new.astype(int)).max(2)
    lab = [cv2.cvtColor(x, cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(float).mean(0) for x in (a, b)]
    mr = (info["presentation"].get("realism") or {}).get("materialResponse") or {}
    rel = base.relative_to(ROOT).as_posix()
    return {
        "identical": bool(d.max() == 0),
        "changedPct": round(100 * float((d > 2).mean()), 2),
        "foregroundColorDeltaLab": [round(float(x), 2) for x in lab[1] - lab[0]],
        "materialAsset": mr.get("materialAsset"),
        "errors": len(info["pageErrors"]) + len(info["consoleErrors"]),
        "images": {
            k: f"/api/file?path={rel}/{k}" for k in ("full.jpg", "crop-100.jpg", "crop-200nn.png")
        },
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "material-intake/1"

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: ARG002 - quiet server
        return

    def send(self, body: bytes, ctype: str = "application/json", status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def json(self, obj: Any, status: int = 200) -> None:
        self.send(
            json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"),
            "application/json; charset=utf-8",
            status,
        )

    def body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        if n > 400 * 1024 * 1024:
            raise ValueError("fichier trop volumineux (> 400 Mo)")
        return self.rfile.read(n)

    def do_GET(self) -> None:  # noqa: N802
        try:
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            parts = [unquote(p) for p in u.path.strip("/").split("/") if p]
            if not parts:
                return self.send(
                    (ROOT / "tools/material-intake.html").read_bytes(), "text/html; charset=utf-8"
                )
            if parts[:2] == ["api", "products"]:
                needle = q.get("q", "").upper()
                rows = [
                    r
                    for r in queue_rows().values()
                    if not needle
                    or needle in r["productId"].upper()
                    or needle in (r["name"] or "").upper()
                ]
                return self.json(rows[:60])
            if parts[:2] == ["api", "status"]:
                pid = parts[2]
                st = m.status(PATHS, pid)
                st["queue"] = queue_rows().get(pid)
                st["viewerUrl"] = (
                    f"{VIEWER}/tools/product-concept.html?dev=1&materialassets=1&initialProduct={pid}"
                )
                with LOCK:
                    st["visualizerTest"] = JOBS.get(pid)
                return self.json(st)
            if parts[:2] == ["api", "thumb"]:
                p = ROOT / "web/assets/products/premibel" / f"{parts[2]}.webp"
                return (
                    self.send(p.read_bytes(), "image/webp")
                    if p.exists()
                    else self.send(b"", status=404)
                )
            if parts[:2] == ["api", "image"]:
                pid, sid = parts[2], parts[3]
                if q.get("kind") == "rectified":
                    review = m.load_review(m.product_dir(PATHS, pid))
                    p = m.product_dir(PATHS, pid) / review["sources"][sid]["rectified"]["path"]
                    rgb = cv2.cvtColor(imread(p), cv2.COLOR_BGR2RGB)
                else:
                    rgb = m.working(PATHS, pid, sid)
                return self.send(preview_jpeg(rgb, int(q.get("max", "1800"))), "image/jpeg")
            if parts[:2] == ["api", "file"]:
                p = (ROOT / q.get("path", "")).resolve()
                allowed = (ROOT / "review/material-data-acquisition-v1").resolve()
                if not p.is_relative_to(allowed) or not p.is_file():
                    return self.send(b"", status=404)
                ctype = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}.get(
                    p.suffix, "application/octet-stream"
                )
                return self.send(p.read_bytes(), ctype)
            return self.send(b"not found", "text/plain", 404)
        except Exception as e:  # noqa: BLE001
            self.json({"error": str(e), "trace": traceback.format_exc()[-1200:]}, 400)

    def do_POST(self) -> None:  # noqa: N802
        try:
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            parts = [unquote(p) for p in u.path.strip("/").split("/") if p]
            kind, pid = parts[1], parts[2]
            if kind == "upload":
                rec = m.ingest(
                    PATHS,
                    pid,
                    q.get("name", "photo.jpg"),
                    self.body(),
                    capture_type=q.get("type", "ALBEDO_REFERENCE"),
                    source_type=q.get("source", "CONTROLLED_PHOTO"),
                    notes=q.get("notes", ""),
                )
                return self.json(rec)
            data = json.loads(self.body() or b"{}")
            if kind == "metadata":
                d = m.product_dir(PATHS, pid)
                meta = m.init_metadata(PATHS, pid)
                for k in (
                    "boardWidthMm",
                    "boardLengthMm",
                    "capturedBoardCount",
                    "photographer",
                    "captureDate",
                    "notes",
                ):
                    if k in data:
                        meta[k] = data[k]
                acq.save_metadata(d, meta)
                return self.json(meta)
            if kind == "frame":
                r = m.frame(
                    PATHS,
                    pid,
                    parts[3],
                    data["quad"],
                    boards=data.get("boards"),
                    visible_width_mm=data.get("widthMm"),
                    full_length=bool(data.get("fullLength", True)),
                )
                return self.json(r)
            if kind == "boards":
                return self.json(
                    m.review_boards(PATHS, pid, parts[3], data["xs"], data.get("excluded"))
                )
            if kind == "build":
                return self.json(m.build(PATHS, pid, accept_fail=bool(data.get("acceptFail"))))
            if kind == "visualizer":
                with LOCK:
                    if (JOBS.get(pid) or {}).get("state") == "running":
                        return self.json(JOBS[pid])
                    JOBS[pid] = {"state": "running", "step": "start"}
                threading.Thread(target=run_visualizer_test, args=(pid,), daemon=True).start()
                return self.json(JOBS[pid])
            return self.send(b"not found", "text/plain", 404)
        except Exception as e:  # noqa: BLE001
            self.json({"error": str(e), "trace": traceback.format_exc()[-1200:]}, 400)


def main() -> None:
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Material intake: http://127.0.0.1:{PORT}/  (visualiseur : {VIEWER})")
    srv.serve_forever()


if __name__ == "__main__":
    main()
