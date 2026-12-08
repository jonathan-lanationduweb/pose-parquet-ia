"""Foreground Seed Recovery V1 — backend flag plumbing + JS fixtures (pure module)."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from app.core.config import Settings, get_settings

ROOT = Path(__file__).resolve().parents[1]


def test_flag_off_by_default() -> None:
    assert Settings().foreground_seed_recovery_v1 is False


@pytest.mark.parametrize("flag", [False, True])
def test_demo_scene_stamped_only_when_flag_on(flag: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from app.main import create_app

    monkeypatch.setenv("PPAI_FOREGROUND_SEED_RECOVERY_V1", "1" if flag else "0")
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as client:
            body = client.get("/v1/demo-scenes/bureau-vide").json()
        assert (body.get("seedRecoveryPolicy") == "v1") is flag
    finally:
        get_settings.cache_clear()


def test_js_fixtures_pass() -> None:
    out = subprocess.run(
        ["node", "tools/seed-recovery-v1.check.mjs"], cwd=ROOT, capture_output=True, text=True
    )
    assert out.returncode == 0, out.stderr[-2000:]
    assert "synthetic checks: OK" in out.stdout


def test_no_scene_ids_or_references_in_solver() -> None:
    import json

    src = (ROOT / "web/scene/seed-recovery.js").read_text(encoding="utf-8")
    ids = [
        s["id"]
        for s in json.loads((ROOT / "web/data/rooms.json").read_text(encoding="utf-8"))["scenes"]
    ]
    for sid in ids:
        assert not re.search(rf"\b{re.escape(sid)}\b", src), sid
    for word in ("references", "human", "oracle", "roi"):
        assert not re.search(rf"\b{word}\b", src, re.I), word
