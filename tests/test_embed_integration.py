"""Intégration iframe : qui peut afficher le simulateur, et qui peut lui parler."""

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.embed import normalize_origin, parse_embed_origins
from app.main import create_app

PAGE = "/tools/product-concept.html"


@pytest.fixture
def app_with(monkeypatch):
    def build(origins: str | None, static: bool = True):
        if origins is None:
            monkeypatch.delenv("PPAI_EMBED_ORIGINS", raising=False)
        else:
            monkeypatch.setenv("PPAI_EMBED_ORIGINS", origins)
        monkeypatch.setenv("PPAI_DEV_SERVE_STATIC", "1" if static else "0")
        get_settings.cache_clear()
        return create_app()

    yield build
    get_settings.cache_clear()


def test_origins_are_strict():
    assert normalize_origin("https://Parquet.Example/") == "https://parquet.example"
    assert normalize_origin("https://parquet.example:443") == "https://parquet.example"
    assert normalize_origin("https://parquet.example:8443") == "https://parquet.example:8443"
    assert normalize_origin("http://localhost:8140") == "http://localhost:8140"
    assert normalize_origin("http://pose-parquet-dev.local") == "http://pose-parquet-dev.local"
    for bad in [
        "http://parquet.example",          # http hors poste local
        "https://*.parquet.example",       # joker
        "https://parquet.example/page",    # chemin
        "https://user:pw@parquet.example",
        "https://parquet.example?x=1",
        "javascript:alert(1)",
        "https://a.example https://b.example",
        "https://a.example;script-src *",  # injection dans l'en-tête
        "https://a.example'",
        "*",
        "'self'",
    ]:
        with pytest.raises(ValueError):
            normalize_origin(bad)
    assert parse_embed_origins(" https://a.example, https://a.example ,,https://b.example") == [
        "https://a.example",
        "https://b.example",
    ]


def test_default_is_unchanged_deny(app_with):
    with TestClient(app_with(None)) as client:
        r = client.get(PAGE)
        assert r.status_code == 200
        assert r.headers["x-frame-options"] == "DENY"
        assert "content-security-policy" not in r.headers
        assert client.get("/v1/embed-config").json() == {"parentOrigins": []}
        assert "access-control-allow-origin" not in client.get("/web/integration/widget.js").headers


def test_only_the_simulator_page_is_embeddable(app_with):
    with TestClient(app_with("https://www.parquet.example,http://pose-parquet-dev.local")) as client:
        r = client.get(PAGE)
        assert "x-frame-options" not in r.headers
        assert r.headers["content-security-policy"] == (
            "frame-ancestors 'self' https://www.parquet.example http://pose-parquet-dev.local"
        )
        # Toute autre réponse reste interdite d'encadrement.
        for path in ["/health", "/tools/phone-upload.html", "/v1/embed-config", "/web/integration/widget.js"]:
            other = client.get(path)
            assert other.headers["x-frame-options"] == "DENY", path
            assert "content-security-policy" not in other.headers, path
        # Le chargeur widget.js est importable par un site tiers ; rien d'autre n'est ouvert.
        assert client.get("/web/integration/message-protocol.js").headers["access-control-allow-origin"] == "*"
        for path in [PAGE, "/v1/embed-config", "/health", "/web/product/phone-transfer.js"]:
            assert "access-control-allow-origin" not in client.get(path).headers, path
        cfg = client.get("/v1/embed-config")
        assert cfg.headers["cache-control"] == "no-store"
        assert cfg.json() == {
            "parentOrigins": ["https://www.parquet.example", "http://pose-parquet-dev.local"]
        }


def test_invalid_list_stops_the_service(app_with):
    with pytest.raises(ValueError):
        app_with("https://ok.example,http://public-http.example")
