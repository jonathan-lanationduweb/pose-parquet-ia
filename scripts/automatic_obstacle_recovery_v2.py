"""Bounded offline SAM2 recovery evaluation. No production API registration."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from time import perf_counter
from typing import Any

import numpy as np
from PIL import Image

from app.services.obstacle_recovery import automatic_signals, gate_proposals, point_grid

ROOT = Path("review/automatic-obstacle-recovery-v2")


Array = np.ndarray[Any, Any]


class SamAutomatic:
    def __init__(self) -> None:
        start = perf_counter()
        import torch
        from transformers import Sam2Model, Sam2Processor

        torch.set_num_threads(2)
        self.torch = torch
        path = Path("review/sam2-annotation-eval/tiny")
        self.processor = Sam2Processor.from_pretrained(path, local_files_only=True)
        self.model = Sam2Model.from_pretrained(path, local_files_only=True).eval().to("cpu")
        self.load_ms = (perf_counter() - start) * 1000
        self.key: str | None = None
        self.embedding = None
        self.embedding_count = 0
        print(json.dumps({"event": "MODEL_LOADED", "ms": self.load_ms}), flush=True)

    def embed(self, rgb: Array) -> float:
        key = hashlib.sha256(rgb.tobytes()).hexdigest()
        start = perf_counter()
        if key == self.key:
            return 0.0
        with self.torch.inference_mode():
            inputs = self.processor(images=Image.fromarray(rgb), return_tensors="pt")
            self.embedding = self.model.get_image_embeddings(inputs["pixel_values"])
            self.sizes = inputs["original_sizes"]
        self.key = key
        self.embedding_count += 1
        return (perf_counter() - start) * 1000

    def proposals(
        self, points: list[tuple[float, float, int]], deadline: float
    ) -> tuple[list[dict[str, Any]], float, bool]:
        output: list[dict[str, Any]] = []
        start = perf_counter()
        with self.torch.inference_mode():
            for j in range(0, len(points), 4):
                if perf_counter() > deadline:
                    return output, (perf_counter() - start) * 1000, True
                batch = points[j : j + 4]
                inputs = self.processor(
                    input_points=[[[[x, y]] for x, y, _ in batch]],
                    input_labels=[[[1] for _ in batch]],
                    original_sizes=self.sizes,
                    return_tensors="pt",
                )
                prediction = self.model(
                    **{k: v for k, v in inputs.items() if k != "original_sizes"},
                    image_embeddings=self.embedding,
                    multimask_output=True,
                )
                logits = prediction.pred_masks[0].cpu().numpy()
                scores = prediction.iou_scores[0].cpu().numpy()
                for k, (_, _, observation) in enumerate(batch):
                    # SAM alternatives remain proposals, not semantic classes.
                    for alternative in range(logits.shape[1]):
                        low = logits[k, alternative]
                        stability = float((low > 1).sum() / max(1, (low > -1).sum()))
                        masks = (
                            self.processor.post_process_masks(
                                prediction.pred_masks[:, k : k + 1, alternative : alternative + 1],
                                self.sizes,
                            )[0][0, 0]
                            .cpu()
                            .numpy()
                            .astype(bool)
                        )
                        output.append(
                            {
                                "id": len(output),
                                "mask": masks,
                                "iou": float(scores[k, alternative]),
                                "stability": stability,
                                "observation": int(observation),
                                "point": list(batch[k][:2]),
                            }
                        )
        return output, (perf_counter() - start) * 1000, perf_counter() > deadline


def memory() -> dict[str, float]:
    from scripts.benchmark_sam2_annotation import memory as mem

    return {str(k): float(v) for k, v in mem().items()}


def run(
    selected: list[str] | None = None, strategies: list[str] | None = None, budget: float = 20.0
) -> list[dict[str, Any]]:
    ROOT.mkdir(parents=True, exist_ok=True)
    sam = SamAutomatic()
    rows = []
    for name in selected or ["sofa", "thin-legs", "plant", "chambre", "petite-piece"]:
        src = Path("review/conservative-occlusion-v1") / name
        rgb = np.array(Image.open(src / "01-original.png").convert("RGB"))
        floor = np.array(Image.open(src / "conservative-floor.png").convert("L")) > 127
        fg = np.array(Image.open(src / "current-confirmed.png").convert("L")) > 127
        signals = automatic_signals(rgb, floor, fg)
        folder = ROOT / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "gate.json").write_text(json.dumps(signals, indent=2))
        print(json.dumps({"event": "GATE", "scene": name, **signals}), flush=True)
        # Force SKIP controls for benchmarking only; never implies production RUN.
        embed_ms = sam.embed(rgb)
        assert sam.embed(rgb) == 0.0
        print(json.dumps({"event": "EMBEDDING", "scene": name, "ms": embed_ms}), flush=True)
        for strategy in strategies or ["global", "floor", "targeted"]:
            points = point_grid(floor, signals, strategy)
            start = perf_counter()
            proposals, proposal_ms, timeout = sam.proposals(
                points, perf_counter() + max(0, budget - embed_ms / 1000)
            )
            result = gate_proposals(
                proposals, rgb, floor, fg, deadline=start + max(0, budget - embed_ms / 1000)
            )
            elapsed = (perf_counter() - start) * 1000 + embed_ms
            # A timed-out pass never publishes partial candidates as an accepted recovery.
            status = (
                "RECOVERY_TIMEOUT"
                if timeout or result.get("timedOut") or elapsed > budget * 1000
                else "EXPERIMENTAL_COMPLETE"
            )
            target = folder / strategy
            target.mkdir(exist_ok=True)
            experimental_accepted_count = sum(
                p["decision"] == "ACCEPT" for p in result["proposals"]
            )
            if status == "RECOVERY_TIMEOUT":
                Image.fromarray(result["accepted"].astype("uint8") * 255).save(
                    target / "timed-out-experimental-candidates.png"
                )
                result["accepted"] = np.zeros_like(fg)
                result["recovered"] = fg.copy()
            for key, mask in [("accepted", result["accepted"]), ("recovered", result["recovered"])]:
                Image.fromarray(mask.astype("uint8") * 255).save(target / (key + ".png"))
            np.savez_compressed(
                target / "proposals.npz", **{str(p["id"]): p["mask"] for p in proposals}
            )
            row = {
                "scene": name,
                "strategy": strategy,
                "status": status,
                "gate": signals["decision"],
                "forcedBenchmark": signals["decision"] == "SKIP_RECOVERY",
                "pointCount": len(points),
                "proposalCount": len(proposals),
                "gateAcceptedCount": experimental_accepted_count,
                "acceptedCount": 0 if status == "RECOVERY_TIMEOUT" else experimental_accepted_count,
                "rejectedCount": sum(p["decision"] == "REJECT" for p in result["proposals"]),
                "addedOccluderPixels": int((result["accepted"] & ~fg).sum()),
                "removedFloorVisibility": int((result["accepted"] & floor & ~fg).sum()),
                "additionalPreservedRatio": 0.0
                if status == "RECOVERY_TIMEOUT"
                else result["additionalPreservedRatio"],
                "timing": {
                    "modelLoadMs": sam.load_ms,
                    "embeddingMs": embed_ms,
                    "proposalsMs": proposal_ms,
                    "gateMs": result["gateMs"],
                    "fusionMs": result["fusionMs"],
                    "qualityPassMs": elapsed,
                },
                "embeddingCount": sam.embedding_count,
                "memory": memory(),
                "proposals": result["proposals"],
                "productionEnabled": False,
                "embeddingCacheReuseVerified": True,
                "timeoutFallback": "existing conservative mask"
                if status == "RECOVERY_TIMEOUT"
                else None,
                "automaticPrompts": points,
                "model": "SAM2.1 Hiera Tiny local FP32 CPU 2 threads",
            }
            (target / "result.json").write_text(json.dumps(row, indent=2))
            rows.append(row)
            (ROOT / "benchmark.json").write_text(json.dumps(rows, indent=2))
            print(
                json.dumps(
                    {k: v for k, v in row.items() if k not in ["proposals", "automaticPrompts"]}
                ),
                flush=True,
            )
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--worker", action="store_true")
    p.add_argument("--scene", action="append")
    p.add_argument("--strategy", action="append", choices=["global", "floor", "targeted"])
    p.add_argument("--budget", type=float, default=20)
    a = p.parse_args()
    if a.worker:
        run(a.scene, a.strategy, a.budget)
    else:
        try:
            r = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "scripts.automatic_obstacle_recovery_v2",
                    "--worker",
                    *sys.argv[1:],
                ],
                timeout=600,
                check=False,
            )
            sys.exit(r.returncode)
        except subprocess.TimeoutExpired:
            ROOT.mkdir(parents=True, exist_ok=True)
            (ROOT / "timeout.json").write_text(
                json.dumps(
                    {
                        "status": "RECOVERY_TIMEOUT",
                        "fallback": "existing conservative mask",
                        "workerKilled": True,
                    }
                )
            )
            print(
                "RECOVERY_TIMEOUT: worker stopped; production conservative mask unchanged",
                flush=True,
            )
            sys.exit(124)
