"""Optional local SAM2 annotation helper. Never imported by the production API."""

from __future__ import annotations

import base64
import hashlib
import io
import re
from importlib.util import find_spec
from pathlib import Path
from threading import Lock
from time import perf_counter
from typing import Any

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = ROOT / "review/sam2-annotation-eval/small"


def proposal_root(sources: Path) -> Path:
    return sources.parent / "sam2-annotation-proposals"


def digest(mask: np.ndarray, source: str) -> str:
    return hashlib.sha256(source.encode() + str(mask.shape).encode() + mask.tobytes()).hexdigest()


def read_proposal(sources: Path, scene: dict[str, Any], ref: Any) -> np.ndarray:
    if not isinstance(ref, dict) or ref.get("source") != "sam2":
        raise ValueError("Provenance SAM2 requise")
    ident = ref.get("id", "")
    if not isinstance(ident, str) or not re.fullmatch(r"[a-f0-9]{64}", ident):
        raise ValueError("Identifiant SAM2 invalide")
    with np.load(proposal_root(sources) / (ident + ".npz"), allow_pickle=False) as data:
        mask = data["mask"]
        source = str(data["sourceSha256"].item())
    if mask.dtype != bool or mask.shape != (scene["height"], scene["width"]):
        raise ValueError("Résolution de proposition SAM2 invalide")
    if source != scene["sha256"] or digest(mask, source) != ident or ref.get("hash") != ident:
        raise ValueError("Proposition SAM2 périmée ou modifiée")
    return np.asarray(mask, dtype=bool)


def publish(sources: Path, scene: dict[str, Any], mask: np.ndarray, model: str) -> dict[str, Any]:
    from scripts.foreground_proposals_v6 import ProposalBank

    mask = np.asarray(mask, dtype=bool)
    if mask.shape != (scene["height"], scene["width"]):
        raise ValueError("SAM2 doit renvoyer les pixels source")
    ident = digest(mask, scene["sha256"])
    root = proposal_root(sources)
    root.mkdir(parents=True, exist_ok=True)
    target = root / (ident + ".npz")
    if not target.exists():
        # Store immutable non-pickle arrays, distinct from the human dataset.
        temporary = root / (ident + ".tmp")
        with temporary.open("wb") as writer:
            np.savez_compressed(writer, mask=mask, sourceSha256=np.array(scene["sha256"]))
        temporary.replace(target)
    stream = io.BytesIO()
    Image.fromarray(mask.astype(np.uint8) * 255).save(stream, format="PNG")
    ys, xs = np.nonzero(mask)
    object_bounds = (
        [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1] if len(xs) else None
    )
    return {
        "objectBounds": object_bounds,
        "id": ident,
        "hash": ident,
        "source": "sam2",
        "model": model,
        "label": "AUTOMATIC_PROPOSAL",
        "bounds": [0, 0, scene["width"], scene["height"]],
        "png": "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode(),
        "runs": ProposalBank._runs(mask),
        "area": int(mask.sum()),
    }


class SamAnnotation:
    """One model and one embedding per local tool, serialized and optional."""

    def __init__(self, sources: Path, model_path: Path | None = None) -> None:
        self.sources = sources
        self.path = model_path if model_path is not None else DEFAULT_MODEL
        self.lock = Lock()
        self.model: Any = None
        self.processor: Any = None
        self.embedding: Any = None
        self.key: Any = None
        self.original_sizes: Any = None
        self.load_ms = 0.0

    def status(self) -> dict[str, Any]:
        available = all(
            (self.path / name).is_file()
            for name in ["model.safetensors", "config.json", "preprocessor_config.json"]
        ) and all(find_spec(name) is not None for name in ["torch", "transformers"])
        return {
            "available": available,
            "loaded": self.model is not None,
            "busy": self.lock.locked(),
            "model": self.path.name,
            "device": "cpu",
            "annotationOnly": True,
            "error": None
            if available
            else "Poids ou dépendances SAM2 absents ; outils manuels disponibles.",
        }

    def predict(
        self, scene: dict[str, Any], request: dict[str, Any], previous: np.ndarray | None = None
    ) -> dict[str, Any]:
        from scripts.foreground_annotation_v6 import number

        if not self.status()["available"]:
            raise ValueError("SAM2 indisponible : le mode manuel reste disponible")
        points = request.get("points", [])
        if not isinstance(points, list) or len(points) > 100:
            raise ValueError("Au maximum 100 clics SAM2")
        coordinates, labels = [], []
        for p in points:
            if not isinstance(p, list) or len(p) != 3 or p[2] not in (0, 1):
                raise ValueError("Clic SAM2 invalide")
            coordinates.append(
                [number(p[0], scene["width"] - 1), number(p[1], scene["height"] - 1)]
            )
            labels.append(p[2])
        box = request.get("box")
        if box is not None:
            if not isinstance(box, list) or len(box) != 4:
                raise ValueError("Boîte SAM2 invalide")
            box = [
                number(v, scene["width"] - 1 if i % 2 == 0 else scene["height"] - 1)
                for i, v in enumerate(box)
            ]
            if box[0] >= box[2] or box[1] >= box[3]:
                raise ValueError("Boîte SAM2 vide")
        if not coordinates and box is None and previous is None:
            raise ValueError("Cliquez sur l’objet ou dessinez une boîte")
        if not self.lock.acquire(blocking=False):
            raise ValueError("SAM2 occupé ; réessayez après la proposition en cours")
        try:
            import torch
            from transformers import Sam2Model, Sam2Processor

            torch.set_num_threads(2)
            if self.model is None:
                start = perf_counter()
                self.processor = Sam2Processor.from_pretrained(self.path, local_files_only=True)
                loaded: Any = Sam2Model.from_pretrained(self.path, local_files_only=True)
                self.model = loaded.eval().to("cpu")
                self.load_ms = (perf_counter() - start) * 1000
            # Optional human-selected detail crop, never a GT-derived ROI.
            crop = [0, 0, scene["width"], scene["height"]]
            if request.get("detail") is True and box is not None:
                margin = max(32, int(max(box[2] - box[0], box[3] - box[1]) * 0.25))
                crop = [
                    max(0, int(box[0]) - margin),
                    max(0, int(box[1]) - margin),
                    min(scene["width"], int(box[2]) + margin + 1),
                    min(scene["height"], int(box[3]) + margin + 1),
                ]
            x0, y0, x1, y1 = crop
            if any(not (x0 <= p[0] < x1 and y0 <= p[1] < y1) for p in coordinates):
                raise ValueError(
                    "Ce clic est hors du détail ; élargissez la boîte ou désactivez Détail"
                )
            source_path = self.sources / scene["id"] / "01-original.png"
            if hashlib.sha256(source_path.read_bytes()).hexdigest() != scene["sha256"]:
                raise ValueError("Photo source modifiée")
            key = (scene["sha256"], tuple(crop))
            embedding_ms = 0.0
            with torch.inference_mode():
                if self.key != key:
                    self.embedding = None
                    with Image.open(self.sources / scene["id"] / "01-original.png") as source:
                        if (
                            hashlib.sha256(
                                (self.sources / scene["id"] / "01-original.png").read_bytes()
                            ).hexdigest()
                            != scene["sha256"]
                        ):
                            raise ValueError("Photo source modifiée")
                        image = source.convert("RGB").crop(tuple(crop))
                    start = perf_counter()
                    inputs = self.processor(images=image, return_tensors="pt")
                    self.embedding = self.model.get_image_embeddings(inputs["pixel_values"])
                    self.original_sizes = inputs["original_sizes"]
                    self.key = key
                    embedding_ms = (perf_counter() - start) * 1000
                prompts: dict[str, Any] = {
                    "original_sizes": self.original_sizes,
                    "return_tensors": "pt",
                }
                if coordinates:
                    prompts.update(
                        input_points=[[[[p[0] - x0, p[1] - y0] for p in coordinates]]],
                        input_labels=[[labels]],
                    )
                if box is not None:
                    prompts["input_boxes"] = [
                        [[box[0] - x0, box[1] - y0, box[2] - x0, box[3] - y0]]
                    ]
                inputs = self.processor(**prompts)
                model_inputs = {k: v for k, v in inputs.items() if k != "original_sizes"}
                if previous is not None:
                    if previous.shape != (scene["height"], scene["width"]):
                        raise ValueError("Masque précédent hors résolution source")
                    # SAM2 dense prompts are logits, not a 0/1 RGB mask.
                    model_inputs["input_masks"] = torch.from_numpy(
                        np.where(previous[y0:y1, x0:x1], 8.0, -8.0).astype(np.float32)
                    )[None, None]
                start = perf_counter()
                output = self.model(
                    **model_inputs, image_embeddings=self.embedding, multimask_output=False
                )
                alpha = self.processor.post_process_masks(output.pred_masks, self.original_sizes)[0]
                local = alpha[0, 0].cpu().numpy().astype(bool)
                click_ms = (perf_counter() - start) * 1000
            full = np.zeros((scene["height"], scene["width"]), bool)
            full[y0:y1, x0:x1] = local
            result = publish(self.sources, scene, full, self.path.name)
            return {
                "proposal": result,
                "sourceSha256": scene["sha256"],
                "width": scene["width"],
                "height": scene["height"],
                "timing": {
                    "modelLoadMs": self.load_ms,
                    "embeddingMs": embedding_ms,
                    "clickMs": click_ms,
                },
                "crop": crop,
                "humanReviewed": False,
                "humanConfirmed": False,
            }
        finally:
            self.lock.release()
