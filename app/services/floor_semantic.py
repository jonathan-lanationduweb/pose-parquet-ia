"""Candidats sémantiques ADE20K — OneFormer et UPerNet.

**EXPLORATOIRE. AUCUN CHOIX DE MODÈLE.**

Deux points d'accès, tous deux dans la grille de licences vérifiée
(`docs/MODEL-LICENSES.md` §3.1) :

| candidat | point d'accès | poids | code |
| --- | --- | --- | --- |
| OneFormer | `shi-labs/oneformer_ade20k_swin_*` | MIT (fiche de modèle) | MIT |
| UPerNet + ConvNeXt | `openmmlab/upernet-convnext-small` | MIT (fiche de modèle) | Apache-2.0 |

## Un écart à déclarer

`MODEL-LICENSES.md` cite MMSegmentation comme code d'UPerNet. Ici, c'est
l'implémentation de `transformers` qui exécute **les poids d'OpenMMLab** :
installer MMSegmentation demanderait la chaîne `mmcv`/`mim`, sa compilation et
son épinglage de version, pour un candidat qu'on n'a pas encore choisi. La
traçabilité tient : les poids sont ceux du point d'accès officiel d'OpenMMLab,
et `transformers` est l'implémentation de référence de ce point d'accès. Ce
n'est pas MMSegmentation, et le dire compte — un jour où les deux
divergeraient, c'est ici qu'il faudrait revenir.

## Processeur seulement

Aucun CUDA sur cette machine (vérifié, pas supposé). Tout tourne sur
processeur, ce qui fixe le régime : on mesure des secondes, pas des
millisecondes, et les temps ne se comparent qu'entre eux.

## Chargement paresseux

Un modèle se charge une fois par processus, pas une fois par requête : le
chargement domine tout le reste. Le cache est un dictionnaire de module —
suffisant ici, et honnêtement insuffisant pour un service à plusieurs
travailleurs, ce qui n'est pas le sujet de cette passe.
"""

from __future__ import annotations

import os
import threading
import time
from contextlib import suppress
from typing import Any

import cv2
import numpy as np

from app.services.floor_segmentation import (
    FloorSegmentationResult,
    clean_mask,
    mask_boundary,
    semantic_to_floor_visible,
)

#: Emplacement des poids. Hors de Git (`.gitignore` : `models/`).
CACHE_DIR = "models/hf-cache"

#: Points d'accès retenus. Un seul par famille : télécharger trois variantes
#: du même modèle coûterait des gigaoctets pour une comparaison qu'on ne
#: cherche pas ici.
CHECKPOINTS = {
    "oneformer": "shi-labs/oneformer_ade20k_swin_tiny",
    "upernet": "openmmlab/upernet-convnext-small",
}

_charges: dict[str, Any] = {}


def _torch() -> Any:
    import torch

    return torch


def environnement() -> dict[str, object]:
    """Ce que la machine offre réellement. Rien n'est supposé."""
    torch = _torch()
    return {
        "torch": torch.__version__,
        "cuda_available": bool(torch.cuda.is_available()),
        "device": "cuda" if torch.cuda.is_available() else "cpu",
        "threads": int(torch.get_num_threads()),
    }


def _depuis_le_cache(classe: Any, checkpoint: str) -> Any:
    """Charge d'abord SANS réseau, et ne va au Hub que si le cache est vide.

    Vu en situation (LOT PHOTO.1) : avec les poids déjà sur le disque,
    `from_pretrained` interrogeait quand même huggingface.co à chaque premier
    chargement — commits, discussions, HEAD sur les fichiers — pendant
    l'analyse de la photo de quelqu'un. Aucun pixel ne part, mais une analyse
    de photo de domicile n'a pas à dépendre d'un service tiers, ni à échouer
    sans réseau quand tout est déjà là. Le téléchargement reste possible : il
    n'arrive que la première fois, et c'est alors une opération d'installation,
    pas d'analyse.
    """
    try:
        return classe.from_pretrained(checkpoint, cache_dir=CACHE_DIR, local_files_only=True)
    except OSError:
        return classe.from_pretrained(checkpoint, cache_dir=CACHE_DIR)


def semantic_labels_chunked(
    outputs: Any, target_shape: tuple[int, int], *, return_confidence: bool = False
) -> Any:
    """Same bilinear class argmax, without an H×W×150 probability volume.

    Keep only a small block of resized classes plus running maxima. This
    avoids large transient allocations and paging on the local CPU machine.
    """
    torch = _torch()
    classes = outputs.class_queries_logits.softmax(dim=-1)[..., :-1]
    masks = outputs.masks_queries_logits.sigmoid()
    scores = torch.einsum("bqc,bqhw->bchw", classes, masks)
    best = torch.full((scores.shape[0], *target_shape), -float("inf"), device=scores.device)
    labels = torch.zeros_like(best, dtype=torch.int64)
    for start in range(0, scores.shape[1], 16):
        resized = torch.nn.functional.interpolate(
            scores[:, start:start + 16], size=target_shape, mode="bilinear", align_corners=False
        )
        values, indices = resized.max(dim=1)
        update = values > best
        labels[update] = (indices + start)[update]
        best[update] = values[update]
    if return_confidence:
        probability = scores[:, 3] / scores.sum(dim=1).clamp_min(1e-8)
        probability = torch.nn.functional.interpolate(
            probability[:, None], size=target_shape, mode="bilinear", align_corners=False
        )[:, 0]
        return labels, probability
    return labels


#: Un modèle compilé n'accepte pas deux inférences simultanées : la passe
#: qualité (en arrière-plan) et une nouvelle analyse passent par ce verrou.
_VERROU_MODELE = threading.RLock()


class OneFormerFloor:
    """OneFormer ADE20K : segmentation sémantique à 150 classes."""

    name = "oneformer-ade20k"

    def __init__(self, checkpoint: str | None = None) -> None:
        self.checkpoint = checkpoint or CHECKPOINTS["oneformer"]

    def _charger(self) -> tuple[Any, Any, float]:
        from app.services.openvino_floor import OpenVinoOneFormer, available

        requested = os.environ.get("PPAI_INFERENCE_BACKEND", "auto")
        if requested not in {"auto", "torch", "openvino"}:
            raise ValueError("PPAI_INFERENCE_BACKEND must be auto, torch or openvino")
        use_ov = requested != "torch" and available(self.checkpoint)
        if requested == "openvino" and not use_ov:
            raise RuntimeError("Reviewed OpenVINO graph unavailable")
        cache_key = f"{self.checkpoint}|{'openvino' if use_ov else 'torch'}"
        if cache_key in _charges:
            return (*_charges[cache_key], 0.0)
        from transformers import OneFormerProcessor

        _torch().set_num_threads(max(1, min(8, int(os.environ.get("PPAI_TORCH_THREADS", "4")))))
        with suppress(RuntimeError):  # Process-wide pool may already be in use.
            _torch().set_num_interop_threads(1)
        t0 = time.perf_counter()
        processeur = _depuis_le_cache(OneFormerProcessor, self.checkpoint)
        modele: Any
        if use_ov:
            try:
                modele = OpenVinoOneFormer()
            except ImportError:
                if requested == "openvino":
                    raise
                use_ov = False
                cache_key = f"{self.checkpoint}|torch"
        if not use_ov:
            from transformers import OneFormerForUniversalSegmentation

            modele = _depuis_le_cache(OneFormerForUniversalSegmentation, self.checkpoint)
        device = os.environ.get("PPAI_INFERENCE_DEVICE", "cpu")
        if device not in {"cpu", "cuda"}:
            raise ValueError("PPAI_INFERENCE_DEVICE must be cpu or cuda")
        if device == "cuda" and not _torch().cuda.is_available():
            raise RuntimeError("CUDA requested but unavailable")
        if not use_ov:
            modele.to(device)
            modele.eval()
        elif device != "cpu":
            raise ValueError("This reviewed OpenVINO graph is CPU only")
        ms = (time.perf_counter() - t0) * 1000
        _charges[cache_key] = (processeur, modele)
        return processeur, modele, ms

    def probabilite_sol(self, entree_rgb: np.ndarray) -> np.ndarray:
        """Probabilité de sol pour une entrée déjà à la taille du modèle.

        Sert à la seconde passe haute résolution (`floor_highres`) : la tuile
        arrive aux dimensions d'entrée, sans réduction ni marge.
        """
        from PIL import Image

        torch = _torch()
        processeur, modele, _ = self._charger()
        entrees = processeur(
            images=Image.fromarray(entree_rgb), task_inputs=["semantic"],
            return_tensors="pt", do_resize=False,
        )
        entrees = {key: value.to(modele.device) for key, value in entrees.items()}
        with _VERROU_MODELE, torch.inference_mode():
            # Le profil compilé (paysage / carré) se choisit sous le verrou :
            # une autre analyse a pu le changer entre-temps.
            if hasattr(modele, "select_shape"):
                modele.select_shape(entree_rgb.shape[:2])
            sorties = modele(**entrees)
            if hasattr(sorties, "floor_probability"):
                return np.asarray(sorties.floor_probability[0], dtype=np.float32)
            _, probabilite = semantic_labels_chunked(
                sorties, entree_rgb.shape[:2], return_confidence=True
            )
        return np.asarray(probabilite[0].cpu().numpy(), dtype=np.float32)

    def classes_tuile(self, entree_rgb: np.ndarray) -> np.ndarray:
        """Top1 ADE20K labels for an input already at the model size (Foreground Evidence V1).

        Same compiled model and graph as `probabilite_sol`; only the argmax leaves (no scores).
        """
        from PIL import Image

        torch = _torch()
        processeur, modele, _ = self._charger()
        entrees = processeur(
            images=Image.fromarray(entree_rgb), task_inputs=["semantic"],
            return_tensors="pt", do_resize=False,
        )
        entrees = {key: value.to(modele.device) for key, value in entrees.items()}
        with _VERROU_MODELE, torch.inference_mode():
            if hasattr(modele, "select_shape"):
                modele.select_shape(entree_rgb.shape[:2])
            sorties = modele(**entrees)
            if hasattr(sorties, "semantic_labels"):
                return np.asarray(sorties.semantic_labels[0], dtype=np.int32)
            cartes = semantic_labels_chunked(sorties, entree_rgb.shape[:2])
        return np.asarray(cartes[0].cpu().numpy(), dtype=np.int32)

    def segment(self, image_rgb: np.ndarray) -> FloorSegmentationResult:
        from PIL import Image

        torch = _torch()
        processeur, modele, load_ms = self._charger()
        t0 = time.perf_counter()
        original_shape = image_rgb.shape[:2]
        requested_side = max(320, min(1280, int(os.environ.get("PPAI_INFERENCE_LONG_SIDE", "640"))))
        target_shape = (modele.select_shape(original_shape)
                        if hasattr(modele, "select_shape") else None)
        side = getattr(modele, "canonical_side", requested_side)
        ratio = (min(1.0, target_shape[0] / original_shape[0], target_shape[1] / original_shape[1])
                 if target_shape else min(1.0, side / max(original_shape)))
        small = (
            cv2.resize(
                image_rgb,
                (
                    max(1, round(original_shape[1] * ratio)),
                    max(1, round(original_shape[0] * ratio)),
                ),
                interpolation=cv2.INTER_AREA,
            )
            if ratio < 1
            else image_rgb
        )
        # Swin feature pyramid requires dimensions divisible by 32, including warmup.
        padded = cv2.copyMakeBorder(
            small, 0, (-small.shape[0]) % 32, 0, (-small.shape[1]) % 32, cv2.BORDER_REPLICATE
        )
        if hasattr(modele, "canonical_side"):
            assert target_shape is not None
            padded = cv2.copyMakeBorder(
                small, 0, target_shape[0] - small.shape[0], 0,
                target_shape[1] - small.shape[1], cv2.BORDER_REPLICATE
            )
        image = Image.fromarray(padded)
        resize_ms = (time.perf_counter() - t0) * 1000
        t0 = time.perf_counter()
        # The original stays in memory for rendering; only reduced pixels enter the model.
        entrees = processeur(
            images=image, task_inputs=["semantic"], return_tensors="pt", do_resize=False
        )
        entrees = {key: value.to(modele.device) for key, value in entrees.items()}
        preprocess_ms = (time.perf_counter() - t0) * 1000
        t0 = time.perf_counter()
        with _VERROU_MODELE, torch.inference_mode():
            # Même profil que celui choisi plus haut : la passe haute résolution
            # a pu le changer entre-temps, depuis un autre fil.
            if hasattr(modele, "select_shape"):
                modele.select_shape(original_shape)
            sorties = modele(**entrees)
        infer_ms = getattr(sorties, "inference_ms", (time.perf_counter() - t0) * 1000)
        t0 = time.perf_counter()
        # Never allocate a 150-class probability volume at original 4K resolution.
        if hasattr(sorties, "semantic_labels"):
            labels = sorties.semantic_labels[0][:small.shape[0], :small.shape[1]].astype(np.int32)
            probabilities = sorties.floor_probability[0][:small.shape[0], :small.shape[1]]
            floor_pixels = labels == 3
            floor_confidence = (float(probabilities[floor_pixels].mean())
                                if floor_pixels.any() else 0.0)
        else:
            cartes, probabilities = semantic_labels_chunked(
                sorties, padded.shape[:2], return_confidence=True
            )
            carte = cartes[0]
            floor_pixels = carte == 3
            floor_confidence = (float(probabilities[0][floor_pixels].mean())
                                if bool(floor_pixels.any()) else 0.0)
            labels = carte.cpu().numpy().astype(np.int32)[:small.shape[0], :small.shape[1]]
        if labels.shape != original_shape:
            labels = cv2.resize(
                labels, (original_shape[1], original_shape[0]), interpolation=cv2.INTER_NEAREST
            )
        postprocess_ms = ((time.perf_counter() - t0) * 1000
                          + getattr(sorties, "postprocess_ms", 0.0))
        t0 = time.perf_counter()
        masque = clean_mask(semantic_to_floor_visible(labels))
        clean_ms = (time.perf_counter() - t0) * 1000
        t0 = time.perf_counter()
        bord = mask_boundary(masque)
        boundary_ms = (time.perf_counter() - t0) * 1000
        post_ms = postprocess_ms + clean_ms + boundary_ms

        return FloorSegmentationResult(
            candidate=self.name,
            mask=masque,
            labels=labels,
            probability=None,
            boundary=bord,
            timings={
                "model_load": round(load_ms, 1),
                "resize": round(resize_ms, 1),
                "preprocess": round(preprocess_ms, 1),
                "postprocess": round(postprocess_ms, 1),
                "mask_clean": round(clean_ms, 1),
                "boundary": round(boundary_ms, 1),
                "inference": round(infer_ms, 1),
                "post": round(post_ms, 1),
                "total": round(load_ms + resize_ms + preprocess_ms + infer_ms + post_ms, 1),
            },
            metadata={
                "kind": "semantic",
                "backend": getattr(modele, "backend", "pytorch"),
                "floor_confidence": round(floor_confidence, 4),
                "confidence_source": "normalized semantic scores; not calibrated",
                "requested_long_side": requested_side,
                "fused_postprocess": bool(getattr(modele, "fused_post", False)),
                "postprocessing_backend": getattr(modele, "post_backend", "torch-chunks"),
                "learned": True,
                "checkpoint": self.checkpoint,
                "classes": "ADE20K 150",
                "adaptation": "floor(3) moins rug/carpet(28)",
                "inference_resolution": f"{small.shape[1]}x{small.shape[0]}",
                "tensor_shape": list(entrees["pixel_values"].shape),
                "original_resolution": list(original_shape),
                "labels_present": sorted({int(v) for v in np.unique(labels)}),
            },
        )


class UperNetFloor:
    """UPerNet + ConvNeXt, poids OpenMMLab, exécutés par `transformers`."""

    name = "upernet-convnext-ade20k"

    def __init__(self, checkpoint: str | None = None) -> None:
        self.checkpoint = checkpoint or CHECKPOINTS["upernet"]

    def _charger(self) -> tuple[Any, Any, float]:
        if self.checkpoint in _charges:
            return (*_charges[self.checkpoint], 0.0)
        from transformers import AutoImageProcessor, UperNetForSemanticSegmentation

        t0 = time.perf_counter()
        processeur = _depuis_le_cache(AutoImageProcessor, self.checkpoint)
        modele = _depuis_le_cache(UperNetForSemanticSegmentation, self.checkpoint)
        modele.eval()
        ms = (time.perf_counter() - t0) * 1000
        _charges[self.checkpoint] = (processeur, modele)
        return processeur, modele, ms

    def segment(self, image_rgb: np.ndarray) -> FloorSegmentationResult:
        from PIL import Image

        torch = _torch()
        processeur, modele, load_ms = self._charger()
        image = Image.fromarray(image_rgb)

        t0 = time.perf_counter()
        entrees = processeur(images=image, return_tensors="pt")
        with torch.no_grad():
            sorties = modele(**entrees)
        logits = torch.nn.functional.interpolate(
            sorties.logits, size=image_rgb.shape[:2], mode="bilinear", align_corners=False
        )
        probas = torch.softmax(logits, dim=1)[0]
        labels = probas.argmax(dim=0).cpu().numpy().astype(np.int32)
        infer_ms = (time.perf_counter() - t0) * 1000

        t1 = time.perf_counter()
        masque = clean_mask(semantic_to_floor_visible(labels))
        #: La probabilité de la classe `floor`, seule vraie confiance dont on
        #: dispose : elle vient du modèle, elle n'est pas fabriquée.
        proba_sol = probas[3].cpu().numpy().astype(np.float32)
        bord = mask_boundary(masque)
        post_ms = (time.perf_counter() - t1) * 1000

        return FloorSegmentationResult(
            candidate=self.name,
            mask=masque,
            labels=labels,
            probability=proba_sol,
            boundary=bord,
            timings={
                "model_load": round(load_ms, 1),
                "inference": round(infer_ms, 1),
                "post": round(post_ms, 1),
                "total": round(load_ms + infer_ms + post_ms, 1),
            },
            metadata={
                "kind": "semantic",
                "learned": True,
                "checkpoint": self.checkpoint,
                "classes": "ADE20K 150",
                "adaptation": "floor(3) moins rug/carpet(28)",
                "code": "transformers (poids OpenMMLab) — voir l'en-tête",
                "inference_resolution": f"{image_rgb.shape[1]}x{image_rgb.shape[0]}",
                "labels_present": sorted({int(v) for v in np.unique(labels)}),
            },
        )
