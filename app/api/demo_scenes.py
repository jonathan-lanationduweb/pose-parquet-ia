"""Trusted catalogue resolution; upload analysis cannot inject review data."""

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from app.core.config import get_settings
from app.services.skirting_demo import resolve_demo

router = APIRouter()


@router.get("/v1/demo-scenes/{scene_id}")
def demo_scene(scene_id: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        scene = resolve_demo(
            scene_id,
            reviews_path=Path(settings.skirting_review_file)
            if settings.skirting_review_file
            else None,
            automatic=settings.skirting_separation,
            allow_test=settings.dev_serve_static and settings.skirting_allow_test_reviews,
        )
        if settings.fine_occlusion_v1:
            scene["occlusionPolicy"] = "fine-v1"
        if settings.foreground_seed_recovery_v1:
            scene["seedRecoveryPolicy"] = "v1"
        if settings.occlusion_halo_v1:
            scene["occlusionHaloPolicy"] = "v1"
        if settings.seed_decontamination_v1:
            scene["seedDecontaminationPolicy"] = "v1"
        return scene
    except KeyError as exc:
        raise HTTPException(404, "unknown demo") from exc
    except (ValueError, OSError) as exc:
        raise HTTPException(422, "invalid demo source") from exc
