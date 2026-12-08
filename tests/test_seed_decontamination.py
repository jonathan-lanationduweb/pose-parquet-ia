"""Foreground Seed Decontamination V1 — backend flag plumbing + JS synthetic checks."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from app.core.config import Settings, get_settings

ROOT = Path(__file__).resolve().parents[1]


def test_flag_off_by_default() -> None:
    assert Settings().seed_decontamination_v1 is False


def test_scene_field_absent_by_default() -> None:
    from app.schemas.scene_data import SceneData

    assert SceneData.model_fields["seed_decontamination_policy"].default is None


@pytest.mark.parametrize("flag", [False, True])
def test_demo_scene_stamped_only_when_flag_on(flag: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from app.main import create_app

    monkeypatch.setenv("PPAI_SEED_DECONTAMINATION_V1", "1" if flag else "0")
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as client:
            body = client.get("/v1/demo-scenes/bureau-vide").json()
        assert (body.get("seedDecontaminationPolicy") == "v1") is flag
    finally:
        get_settings.cache_clear()


def test_js_synthetic_checks_pass() -> None:
    """Over-wide seed, dark-on-dark, shadow, fragments, two legs, sofa, rug, joint, low contrast."""
    out = subprocess.run(
        ["node", "tools/seed-decontamination-v1.check.mjs"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert out.returncode == 0, out.stdout[-3000:] + out.stderr[-2000:]
    assert "ALL PASS" in out.stdout


def test_no_scene_ids_in_policy() -> None:
    src = (ROOT / "web/scene/fine-occlusion.js").read_text(encoding="utf-8")
    ids = [
        s["id"]
        for s in json.loads((ROOT / "web/data/rooms.json").read_text(encoding="utf-8"))["scenes"]
    ]
    for sid in ids:
        assert not re.search(rf"\b{re.escape(sid)}\b", src), sid


def test_policy_is_flag_gated_in_mask() -> None:
    """Without the flag, Fine is called exactly as before (no deconPolicy / seedProvenance)."""
    src = (ROOT / "web/scene/mask.js").read_text(encoding="utf-8")
    assert "const deconPolicy=seedDecontaminationEnabled(scene)?DECON_POLICY:null;" in src
    assert "...(deconPolicy?{deconPolicy,seedProvenance}:{})" in src
