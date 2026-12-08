"""Fine Occlusion V1 — backend flag plumbing (the trimap itself is a pure JS module:
tools/fine-occlusion-v1.check.mjs runs its synthetic fixtures)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.core.config import Settings, get_settings
from app.schemas.scene_data import SceneData

ROOT = Path(__file__).resolve().parents[1]


def test_flag_off_by_default() -> None:
    assert Settings().fine_occlusion_v1 is False


def test_scene_occlusion_policy_round_trip() -> None:
    raw = ROOT / "review/fine-occlusion-v1/scenes/user-import/bureau-vide.json"
    if not raw.exists():
        pytest.skip("frozen user-import scene not generated")
    scene = SceneData.model_validate_json(raw.read_text(encoding="utf-8"))
    assert scene.occlusion_policy is None
    assert "occlusionPolicy" not in scene.model_dump(by_alias=True, exclude_none=True)
    scene.occlusion_policy = "fine-v1"
    assert scene.model_dump(by_alias=True)["occlusionPolicy"] == "fine-v1"


@pytest.mark.parametrize("flag", [False, True])
def test_demo_scene_stamped_only_when_flag_on(flag: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from app.main import create_app

    monkeypatch.setenv("PPAI_FINE_OCCLUSION_V1", "1" if flag else "0")
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as client:
            body = client.get("/v1/demo-scenes/bureau-vide").json()
        assert (body.get("occlusionPolicy") == "fine-v1") is flag
    finally:
        get_settings.cache_clear()


def test_js_fixtures_pass() -> None:
    out = subprocess.run(
        ["node", "tools/fine-occlusion-v1.check.mjs"], cwd=ROOT, capture_output=True, text=True
    )
    assert out.returncode == 0, out.stderr[-2000:]
    assert "synthetic checks: OK" in out.stdout
