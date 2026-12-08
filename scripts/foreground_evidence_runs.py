"""Foreground Evidence V1 — B identity check and flag ON runs (DEV ONLY).

    python -m scripts.foreground_evidence_runs [scene ...]

For each photo: plain `analyse_room` with PPAI_FOREGROUND_EVIDENCE_V1 OFF (compared to the traced
run of scripts.foreground_evidence_trace: must be identical except timings), then ON.
Writes review/foreground-evidence-v1/scenes/{off,on}/<scene>.json and runs.json.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "review/foreground-evidence-v1/scenes"
TIMING_KEYS = {"ms", "elapsedMs", "durationMs", "timings", "timingsMs", "generatedAt", "createdAt"}


def strip(o: Any) -> Any:
    if isinstance(o, dict):
        return {k: strip(v) for k, v in o.items() if k not in TIMING_KEYS and not k.endswith("Ms")}
    if isinstance(o, list):
        return [strip(v) for v in o]
    return o


def diff_paths(a: Any, b: Any, p: str = "") -> list[str]:
    if type(a) is not type(b):
        return [p]
    if isinstance(a, dict):
        out: list[str] = []
        for k in set(a) | set(b):
            out += diff_paths(a.get(k), b.get(k), f"{p}.{k}") if k in a and k in b else [f"{p}.{k}"]
        return out
    if isinstance(a, list):
        if len(a) != len(b):
            return [p + "[len]"]
        return [
            x
            for i, (u, v) in enumerate(zip(a, b, strict=True))
            for x in diff_paths(u, v, f"{p}[{i}]")
        ]
    return [] if a == b else [p]


def run(scene: str, flag: bool) -> tuple[dict[str, Any], float]:
    from app.core.config import get_settings
    from app.services.pipeline import analyse_room

    os.environ["PPAI_FOREGROUND_EVIDENCE_V1"] = "1" if flag else "0"
    get_settings.cache_clear()
    rooms = {
        s["id"]: s["image"]
        for s in json.loads((ROOT / "web/data/rooms.json").read_text(encoding="utf-8"))["scenes"]
    }
    data = (ROOT / "web/assets/images" / rooms[scene]).read_bytes()
    t0 = time.perf_counter()
    res = json.loads(analyse_room(data).result.model_dump_json(by_alias=True))
    return res["experimental"]["floor"]["sceneData"], (time.perf_counter() - t0) * 1000


def main() -> None:
    os.environ.setdefault("PPAI_PLACEMENT_ENGINE_V1", "1")
    os.environ.setdefault("PPAI_EXPERIMENTAL_FLOOR", "1")
    scenes = sys.argv[1:] or ["petite-piece", "premibel-chambre", "salle-a-manger-meublee"]
    report: dict[str, Any] = {}
    for scene in scenes:
        off, off_ms = run(scene, False)
        on, on_ms = run(scene, True)
        for tag, sc in (("off", off), ("on", on)):
            (OUT / tag).mkdir(parents=True, exist_ok=True)
            (OUT / tag / f"{scene}.json").write_text(json.dumps(sc), encoding="utf-8")
        traced_p = ROOT / "review/foreground-evidence-v1/trace" / scene / "scene.json"
        traced = json.loads(traced_p.read_text(encoding="utf-8")) if traced_p.exists() else None
        d_tr = diff_paths(strip(off), strip(traced)) if traced is not None else None
        d_on = diff_paths(strip(off), strip(on))
        report[scene] = {
            "offMs": round(off_ms),
            "onMs": round(on_ms),
            "offVsTraced": d_tr[:20] if d_tr is not None else None,
            "offVsTracedCount": len(d_tr) if d_tr is not None else None,
            "offVsOn": d_on[:30],
            "offVsOnCount": len(d_on),
        }
        print(scene, json.dumps(report[scene])[:1500])
    (OUT.parent / "runs.json").write_text(json.dumps(report, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
