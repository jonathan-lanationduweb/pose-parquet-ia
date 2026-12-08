"""`/health` et le moteur de placement — V4 (A10, RT-F2).

Ce que ces tests protègent : drapeau `PPAI_PLACEMENT_ENGINE_V1` éteint, la
réponse de `/health` est exactement celle d'avant ; allumé, elle gagne un seul
mot (`placementEngine: "v1"`), rien d'autre (ni version, ni modèle).
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import create_app
from app.services import model_warmup


@pytest.fixture(autouse=True)
def _neuf() -> Iterator[None]:
    get_settings.cache_clear()
    model_warmup._reset_for_tests()
    yield
    model_warmup.wait_ready(timeout=10)
    model_warmup._reset_for_tests()
    get_settings.cache_clear()


def test_moteur_eteint_health_inchange(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PPAI_EXPERIMENTAL_FLOOR", "0")
    monkeypatch.setenv("PPAI_PLACEMENT_ENGINE_V1", "0")
    with TestClient(create_app()) as client:
        assert client.get("/health").json() == {"status": "ok", "service": "pose-parquet-ai"}


def test_moteur_allume_un_seul_mot(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PPAI_EXPERIMENTAL_FLOOR", "0")
    monkeypatch.setenv("PPAI_PLACEMENT_ENGINE_V1", "1")
    with TestClient(create_app()) as client:
        assert client.get("/health").json() == {
            "status": "ok", "service": "pose-parquet-ai", "placementEngine": "v1",
        }


def test_moteur_allume_avec_sol_experimental(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PPAI_EXPERIMENTAL_FLOOR", "1")
    monkeypatch.setenv("PPAI_EXPERIMENTAL_FLOOR_CANDIDATE", "opencv")
    monkeypatch.setenv("PPAI_PLACEMENT_ENGINE_V1", "1")
    with TestClient(create_app()) as client:
        corps = client.get("/health").json()
        assert corps["placementEngine"] == "v1"
        assert corps["experimentalFloor"] in {"loading", "ready", "idle", "error"}
        assert set(corps) == {"status", "service", "placementEngine", "experimentalFloor"}
