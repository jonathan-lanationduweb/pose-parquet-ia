"""Occlusion Halo V1 — backend flag plumbing + JS synthetic checks (pure modules)."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from app.core.config import Settings, get_settings

ROOT = Path(__file__).resolve().parents[1]


def test_flag_off_by_default() -> None:
    assert Settings().occlusion_halo_v1 is False


def test_scene_field_absent_by_default() -> None:
    from app.schemas.scene_data import SceneData

    assert SceneData.model_fields["occlusion_halo_policy"].default is None


@pytest.mark.parametrize("flag", [False, True])
def test_demo_scene_stamped_only_when_flag_on(flag: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from app.main import create_app

    monkeypatch.setenv("PPAI_OCCLUSION_HALO_V1", "1" if flag else "0")
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as client:
            body = client.get("/v1/demo-scenes/bureau-vide").json()
        assert (body.get("occlusionHaloPolicy") == "v1") is flag
    finally:
        get_settings.cache_clear()


def test_js_synthetic_checks_pass() -> None:
    """6 px antialiased leg on old parquet, leg + shadow, sofa, rug, fragmented / parallel legs."""
    out = subprocess.run(
        ["node", "tools/occlusion-halo-v1.check.mjs"], cwd=ROOT, capture_output=True, text=True
    )
    assert out.returncode == 0, out.stdout[-3000:] + out.stderr[-2000:]
    assert "ALL PASS" in out.stdout


def test_no_scene_ids_in_edge_policies() -> None:
    ids = [
        s["id"]
        for s in json.loads((ROOT / "web/data/rooms.json").read_text(encoding="utf-8"))["scenes"]
    ]
    # mask.js is excluded: its pre-existing French comments use common words ("couloir").
    for f in ("fine-occlusion.js", "conservative-occlusion.js"):
        src = (ROOT / "web/scene" / f).read_text(encoding="utf-8")
        for sid in ids:
            assert not re.search(rf"\b{re.escape(sid)}\b", src), (f, sid)


def test_policy_is_flag_gated_in_mask() -> None:
    """Without the flag, both edge policies are called exactly as before (no `halo` argument)."""
    src = (ROOT / "web/scene/mask.js").read_text(encoding="utf-8")
    assert "const halo=occlusionHaloEnabled(scene)?HALO_POLICY:null;" in src
    assert "...(halo?{halo,lowConfidence:haloLowConfidence}:{})" in src
    assert "protection=buildConservativeOcclusion(conservativeArgs);" in src
