"""Native CPU RTMDet-Ins evaluation in the isolated Python3.11 environment."""

from __future__ import annotations

import argparse
import ctypes
import json
import sys
from pathlib import Path
from time import perf_counter
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "review/rtmdet-obstacle-eval"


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


def run(variant: str) -> list[dict[str, Any]]:
    cold = perf_counter()
    import cv2
    import mmcv
    import mmdet
    import numpy as np
    import torch
    from mmdet.apis import init_detector
    from mmdet.utils import register_all_modules
    from mmengine.config import Config
    from mmengine.dataset import Compose
    from PIL import Image

    from app.services.instance_obstacle_recovery import gate_instances

    torch.set_num_threads(2)
    register_all_modules()
    imports_ms = (perf_counter() - cold) * 1000
    config_root = Path(mmdet.__file__).parent / ".mim/configs/rtmdet"
    name = "tiny" if variant == "tiny" else "s"
    cfg = Config.fromfile(config_root / f"rtmdet-ins_{name}_8xb32-300e_coco.py")
    cfg.model.backbone.init_cfg = None
    cfg.model.test_cfg.score_thr = 0.60
    load = perf_counter()
    model = init_detector(cfg, str(OUT / "weights" / f"{variant}.pth"), device="cpu")
    load_ms = (perf_counter() - load) * 1000
    classes = model.dataset_meta["classes"]
    rows = []
    print(
        json.dumps(
            {
                "event": "MODEL_READY",
                "variant": variant,
                "importsMs": imports_ms,
                "weightsAndBuildMs": load_ms,
                "coldStartupMs": (perf_counter() - cold) * 1000,
                "torch": torch.__version__,
                "mmcv": mmcv.__version__,
                "mmdet": mmdet.__version__,
                "memory": memory(),
            }
        ),
        flush=True,
    )
    (OUT / f"{variant}-classes.json").write_text(json.dumps(list(classes)))
    cases = ["sofa", "thin-legs", "plant", "chambre", "petite-piece", "empty-control"]
    for scene in cases:
        p = (
            (ROOT / "review/rtmdet-obstacle-eval/empty-control/source")
            if scene == "empty-control"
            else ROOT / "review/conservative-occlusion-v1" / scene
        )
        rgb = np.array(Image.open(p / "01-original.png").convert("RGB"))
        floor = np.array(Image.open(p / "conservative-floor.png").convert("L")) > 127
        fg = np.array(Image.open(p / "current-confirmed.png").convert("L")) > 127
        h, w = fg.shape
        for resolution in [640, 960]:
            folder = OUT / scene / variant / str(resolution)
            folder.mkdir(parents=True, exist_ok=True)
            pipeline = Compose(
                [
                    {"type": "mmdet.LoadImageFromNDArray"},
                    {"type": "mmdet.Resize", "scale": (resolution, resolution), "keep_ratio": True},
                    {
                        "type": "mmdet.Pad",
                        "size": (resolution, resolution),
                        "pad_val": {"img": (114, 114, 114)},
                    },
                    {
                        "type": "mmdet.PackDetInputs",
                        "meta_keys": (
                            "img_id",
                            "img_path",
                            "ori_shape",
                            "img_shape",
                            "scale_factor",
                        ),
                    },
                ]
            )
            start = perf_counter()
            data = pipeline({"img": cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), "img_id": 0})
            batch = {"inputs": [data["inputs"]], "data_samples": [data["data_samples"]]}
            pipeline_ms = (perf_counter() - start) * 1000
            warmup_ms = 0.0
            if scene == cases[0] and resolution == 640:
                warm = perf_counter()
                with torch.inference_mode():
                    model.test_step(batch)
                warmup_ms = (perf_counter() - warm) * 1000
            start = perf_counter()
            with torch.inference_mode():
                prepared = model.data_preprocessor(batch, training=False)
                preprocess_ms = (perf_counter() - start) * 1000 + pipeline_ms
                clock = perf_counter()
                features = model.extract_feat(prepared["inputs"])
                head = model.bbox_head(features)
                inference_ms = (perf_counter() - clock) * 1000
                clock = perf_counter()
                metas = [s.metainfo for s in prepared["data_samples"]]
                import torch.nn.functional as functional

                resize_ms = 0.0
                interpolate = functional.interpolate

                def timed_interpolate(
                    *args: Any, _interpolate: Any = interpolate, **kwargs: Any
                ) -> Any:
                    nonlocal_resize = perf_counter()
                    result = _interpolate(*args, **kwargs)
                    nonlocal resize_ms
                    resize_ms += (perf_counter() - nonlocal_resize) * 1000
                    return result

                functional.interpolate = timed_interpolate
                try:
                    predictions = model.bbox_head.predict_by_feat(
                        *head, batch_img_metas=metas, rescale=True
                    )
                finally:
                    functional.interpolate = interpolate
                post_ms = (perf_counter() - clock) * 1000 - resize_ms
            # Native RTMDet postprocessing restores source-coordinate masks and boxes.
            instance = predictions[0].to("cpu")
            masks = instance.masks.numpy()
            scores = instance.scores.numpy()
            labels = instance.labels.numpy()
            boxes = instance.bboxes.numpy()
            data["data_samples"].metainfo["scale_factor"]
            entries = []
            for i in range(len(scores)):
                mask = masks[i].astype(np.uint8)
                delta = (h - mask.shape[0], w - mask.shape[1])
                if delta != (0, 0):
                    if not all(0 <= v <= 2 for v in delta):
                        raise ValueError(
                            f"Unexpected source mask shape {mask.shape} vs {(h, w)}; "
                            f"metadata {metas[0]}"
                        )
                    # RTMDet3.3 native rescaling can round a border one pixel short.
                    # Pad only the missing bottom/right border; never stretch its silhouette.
                    mask = np.pad(mask, ((0, delta[0]), (0, delta[1])), constant_values=0)
                assert mask.shape == (h, w)
                box = boxes[i].tolist()
                entries.append(
                    {
                        "id": i,
                        "classId": int(labels[i]),
                        "className": classes[int(labels[i])],
                        "score": float(scores[i]),
                        "bbox": box,
                        "mask": mask > 0,
                        "sourceBorderPadPx": list(delta),
                    }
                )
            gated = gate_instances(entries, rgb, floor, fg)
            total_ms = (perf_counter() - start) * 1000 + pipeline_ms
            np.savez_compressed(
                folder / "instances.npz", **{str(e["id"]): e["mask"] for e in entries}
            )
            Image.fromarray(gated["accepted"].astype("uint8") * 255).save(folder / "accepted.png")
            Image.fromarray(gated["recovered"].astype("uint8") * 255).save(folder / "recovered.png")
            row = {
                "scene": scene,
                "variant": variant,
                "resolution": resolution,
                "source": [w, h],
                "modelInput": list(prepared["inputs"].shape),
                "timing": {
                    "runtimeImportMs": imports_ms,
                    "modelBuildLoadMs": load_ms,
                    "coldStartupMs": imports_ms + load_ms,
                    "preprocessMs": preprocess_ms,
                    "inferenceMs": inference_ms,
                    "postprocessMs": post_ms,
                    "maskResizeMs": resize_ms,
                    "gateMs": gated["gateMs"],
                    "fusionMs": gated["fusionMs"],
                    "totalWarmMs": total_ms,
                    "firstFullInferenceWarmupMs": warmup_ms,
                },
                "memory": memory(),
                "instanceCount": len(entries),
                "acceptedCount": sum(x["decision"] == "ACCEPT" for x in gated["instances"]),
                "addedFloorPixels": gated["addedFloorPixels"],
                "additionalPreservedRatio": gated["additionalPreservedRatio"],
                "instances": gated["instances"],
                "sourceMaskBorderPadPx": entries[0]["sourceBorderPadPx"] if entries else [0, 0],
                "classSource": "official checkpoint dataset_meta COCO",
                "productionEnabled": False,
                "humanGT": False,
            }
            rows.append(row)
            (folder / "result.json").write_text(json.dumps(row, indent=2))
            (OUT / f"{variant}-results.json").write_text(json.dumps(rows, indent=2))
            print(json.dumps({k: v for k, v in row.items() if k != "instances"}), flush=True)
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--variant", choices=["tiny", "small"], required=True)
    args = p.parse_args()
    run(args.variant)
