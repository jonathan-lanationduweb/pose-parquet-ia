"""HTTPS forcé : redirection, HSTS, proxy de confiance, exemptions locales."""

import asyncio

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.https_only import HttpsOnly, is_local_host


def _call(mw, host="simulateur.exemple.fr", scheme="http", method="GET", path="/tools/product-concept.html",
          query=b"", peer="203.0.113.5", headers=()):
    sent, reached = [], {"app": False, "body_read": False}

    async def app(scope, receive, send):
        reached["app"] = True
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
        await send({"type": "http.response.body", "body": b"ok"})

    async def receive():
        reached["body_read"] = True
        return {"type": "http.request", "body": b"secret", "more_body": False}

    async def send(message):
        sent.append(message)

    hdrs = [(b"host", host.encode())] + [(k.encode(), v.encode()) for k, v in headers]
    scope = {"type": "http", "scheme": scheme, "method": method, "path": path, "query_string": query,
             "client": (peer, 5000), "headers": hdrs}
    mw.app = app
    asyncio.run(mw(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    return start["status"], dict(start["headers"]), reached


def _mw(**kw):
    return HttpsOnly(None, **kw)


def test_http_redirige_vers_https_meme_adresse():
    status, headers, reached = _call(_mw(), path="/tools/product-concept.html", query=b"produit=POINF36005")
    assert status == 301
    assert headers[b"location"] == b"https://simulateur.exemple.fr/tools/product-concept.html?produit=POINF36005"
    assert not reached["app"]


def test_envoi_en_clair_308_sans_lire_le_corps():
    status, headers, reached = _call(_mw(), method="POST", path="/v1/kept-photos")
    assert status == 308
    assert headers[b"location"] == b"https://simulateur.exemple.fr/v1/kept-photos"
    assert not reached["app"] and not reached["body_read"]


def test_port_http_abandonne():
    _, headers, _ = _call(_mw(), host="simulateur.exemple.fr:8000", path="/")
    assert headers[b"location"] == b"https://simulateur.exemple.fr/"


def test_https_servi_avec_hsts():
    status, headers, reached = _call(_mw(), scheme="https")
    assert status == 200 and reached["app"]
    assert headers[b"strict-transport-security"] == b"max-age=31536000"
    _, headers, _ = _call(_mw(hsts_max_age=300), scheme="https")
    assert headers[b"strict-transport-security"] == b"max-age=300"


def test_x_forwarded_proto_lu_seulement_depuis_un_proxy_de_confiance():
    proto = [("x-forwarded-proto", "https")]
    # Tunnel / nginx local : la connexion vient de 127.0.0.1.
    assert _call(_mw(), peer="127.0.0.1", headers=proto)[0] == 200
    # Visiteur direct qui invente l'en-tête : toujours redirigé.
    assert _call(_mw(), peer="198.51.100.9", headers=proto)[0] == 301


def test_poste_local_et_sonde_exemptes():
    for host in ("localhost:8000", "127.0.0.1:8000", "[::1]:8000", "simulateur.localhost"):
        status, headers, _ = _call(_mw(), host=host)
        assert status == 200, host
        assert b"strict-transport-security" not in headers
    assert _call(_mw(), path="/health")[0] == 200
    assert is_local_host("127.0.0.1") and not is_local_host("exemple.fr")


def test_hote_hostile_refuse_sans_redirection():
    for host in ("evil.fr\r\nSet-Cookie: x=1", "a b.fr", "exemple.fr/evil"):
        status, headers, _ = _call(_mw(), host=host)
        assert status == 400, host
        assert b"location" not in headers


def test_chemin_encode_dans_la_redirection():
    _, headers, _ = _call(_mw(), path="/tools/a b<script>.html")
    assert headers[b"location"] == b"https://simulateur.exemple.fr/tools/a%20b%3Cscript%3E.html"


def test_desactive_par_defaut_et_branche_dans_l_application(monkeypatch):
    get_settings.cache_clear()
    try:
        from app.main import create_app

        client = TestClient(create_app(), base_url="http://simulateur.exemple.fr")
        assert client.get("/health").status_code == 200
        assert client.get("/v1/embed-config", follow_redirects=False).status_code != 301

        monkeypatch.setenv("PPAI_FORCE_HTTPS", "true")
        get_settings.cache_clear()
        client = TestClient(create_app(), base_url="http://simulateur.exemple.fr")
        r = client.get("/v1/embed-config", follow_redirects=False)
        assert r.status_code == 301
        assert r.headers["location"] == "https://simulateur.exemple.fr/v1/embed-config"
        secure = TestClient(create_app(), base_url="https://simulateur.exemple.fr")
        r = secure.get("/v1/embed-config")
        assert r.headers["strict-transport-security"] == "max-age=31536000"
        assert r.headers["x-content-type-options"] == "nosniff"
        local = TestClient(create_app(), base_url="http://127.0.0.1:8000")
        assert local.get("/v1/embed-config").status_code == 200
    finally:
        get_settings.cache_clear()


# --- Adresse officielle (www) ---------------------------------------------------------------------

def test_sans_www_redirige_vers_www_en_une_seule_etape():
    mw = _mw(canonical_host="www.simulateur.fr")
    status, headers, reached = _call(mw, host="simulateur.fr", scheme="http", query=b"produit=A")
    assert status == 301
    assert headers[b"location"] == b"https://www.simulateur.fr/tools/product-concept.html?produit=A"
    assert not reached["app"]
    # Déjà en HTTPS sur la mauvaise variante : redirigé aussi.
    assert _call(mw, host="simulateur.fr", scheme="https")[1][b"location"].startswith(b"https://www.simulateur.fr/")


def test_www_redirige_vers_sans_www():
    mw = _mw(canonical_host="simulateur.fr")
    _, headers, _ = _call(mw, host="WWW.simulateur.fr:443", scheme="https", path="/")
    assert headers[b"location"] == b"https://simulateur.fr/"
    status, _, _ = _call(mw, host="www.simulateur.fr", scheme="https", method="POST", path="/v1/kept-photos")
    assert status == 308


def test_adresse_officielle_servie_et_autres_noms_intacts():
    mw = _mw(canonical_host="www.simulateur.fr")
    status, headers, reached = _call(mw, host="www.simulateur.fr", scheme="https")
    assert status == 200 and reached["app"] and b"strict-transport-security" in headers
    # Tunnel de test, adresse interne : non redirigés vers l'adresse officielle.
    assert _call(mw, host="essai.trycloudflare.com", scheme="https")[0] == 200
    assert _call(mw, host="127.0.0.1:8000", scheme="http")[0] == 200
    assert _call(mw, host="simulateur.fr", path="/health")[0] == 200


def test_www_sans_https_force_garde_le_protocole():
    mw = _mw(canonical_host="www.simulateur.fr", force_https=False)
    _, headers, _ = _call(mw, host="simulateur.fr", scheme="http", path="/")
    assert headers[b"location"] == b"http://www.simulateur.fr/"
    status, headers, _ = _call(mw, host="www.simulateur.fr", scheme="http")
    assert status == 200 and b"strict-transport-security" not in headers


def test_adresse_officielle_invalide_refusee_au_demarrage(monkeypatch):
    import pytest

    from app.core.https_only import canonical_twin

    for bad in ("https://simulateur.fr", "simulateur.fr/page", "127.0.0.1", "localhost", "a b.fr", ""):
        with pytest.raises(ValueError):
            canonical_twin(bad)
    monkeypatch.setenv("PPAI_CANONICAL_HOST", "https://simulateur.fr")
    get_settings.cache_clear()
    try:
        from app.main import create_app

        with pytest.raises(ValueError):
            create_app()
    finally:
        get_settings.cache_clear()


def test_www_branche_dans_l_application(monkeypatch):
    monkeypatch.setenv("PPAI_FORCE_HTTPS", "true")
    monkeypatch.setenv("PPAI_CANONICAL_HOST", "www.simulateur.fr")
    get_settings.cache_clear()
    try:
        from app.main import create_app

        app = create_app()
        r = TestClient(app, base_url="http://simulateur.fr").get("/v1/embed-config?x=1", follow_redirects=False)
        assert r.status_code == 301
        assert r.headers["location"] == "https://www.simulateur.fr/v1/embed-config?x=1"
        r = TestClient(app, base_url="https://www.simulateur.fr").get("/v1/embed-config")
        assert r.status_code != 301 and "strict-transport-security" in r.headers
    finally:
        get_settings.cache_clear()
