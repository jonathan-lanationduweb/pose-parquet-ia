"""Limite d'envois par personne : quota glissant par adresse, proxy de confiance, mémoire bornée."""

import asyncio
import json

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.rate_limit import RateLimit, Rule, default_rules


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


async def _ok_app(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


def _call(limiter, ip="203.0.113.5", method="POST", path="/v1/kept-photos", headers=(), body=b"x"):
    sent = []
    chunks = [body]

    async def receive():
        if chunks:
            return {"type": "http.request", "body": chunks.pop(), "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": method, "path": path, "client": (ip, 5000),
             "headers": [(k.encode(), v.encode()) for k, v in headers]}
    asyncio.run(limiter(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], dict(start["headers"]), body


def _limiter(count=3, window=60, clock=None, **kwargs):
    rules = [Rule("test", "POST", "/v1/kept-photos", count, window)]
    return RateLimit(_ok_app, rules, clock=clock or Clock(), **kwargs)


def test_quota_par_adresse_puis_429_avec_message():
    limiter = _limiter()
    assert [_call(limiter)[0] for _ in range(3)] == [200, 200, 200]
    status, headers, body = _call(limiter)
    assert status == 429
    assert headers[b"retry-after"] == b"60"
    detail = json.loads(body)["detail"]
    assert detail["code"] == "rate_limited"
    assert "Réessayez" in detail["message"]
    # Une autre personne n'est pas touchée.
    assert _call(limiter, ip="198.51.100.7")[0] == 200


def test_fenetre_glissante_libere_le_quota():
    clock = Clock()
    limiter = _limiter(count=2, window=60, clock=clock)
    _call(limiter)
    clock.now += 30
    _call(limiter)
    assert _call(limiter)[0] == 429
    clock.now += 31  # le premier envoi sort de la fenêtre
    assert _call(limiter)[0] == 200
    assert _call(limiter)[0] == 429


def test_les_autres_routes_et_methodes_ne_sont_pas_comptees():
    limiter = _limiter(count=1)
    _call(limiter)
    assert _call(limiter, method="GET")[0] == 200
    assert _call(limiter, path="/v1/kept-photos/config")[0] == 200
    assert _call(limiter, path="/health", method="GET")[0] == 200


def test_entete_proxy_lu_seulement_depuis_un_proxy_de_confiance():
    limiter = _limiter(count=1, client_header="cf-connecting-ip")
    # Via le tunnel (connexion locale) : chaque visiteur a son quota.
    assert _call(limiter, ip="127.0.0.1", headers=[("cf-connecting-ip", "203.0.113.1")])[0] == 200
    assert _call(limiter, ip="127.0.0.1", headers=[("cf-connecting-ip", "203.0.113.2")])[0] == 200
    assert _call(limiter, ip="127.0.0.1", headers=[("cf-connecting-ip", "203.0.113.1")])[0] == 429
    # Un visiteur direct qui invente l'en-tête reste compté sous sa vraie adresse.
    assert _call(limiter, ip="198.51.100.9", headers=[("cf-connecting-ip", "1.1.1.1")])[0] == 200
    assert _call(limiter, ip="198.51.100.9", headers=[("cf-connecting-ip", "1.1.1.2")])[0] == 429
    # En-tête illisible : adresse de la connexion.
    assert _call(limiter, ip="127.0.0.1", headers=[("cf-connecting-ip", "<script>")])[0] == 200


def test_x_forwarded_for_prend_la_derniere_adresse():
    limiter = _limiter(count=1, client_header="x-forwarded-for")
    xff = [("x-forwarded-for", "9.9.9.9, 203.0.113.4")]
    assert _call(limiter, ip="127.0.0.1", headers=xff)[0] == 200
    # Changer l'adresse inventée en tête ne donne pas un nouveau quota.
    assert _call(limiter, ip="127.0.0.1", headers=[("x-forwarded-for", "8.8.8.8, 203.0.113.4")])[0] == 429


def test_ipv6_regroupee_par_64():
    limiter = _limiter(count=1)
    assert _call(limiter, ip="2001:db8:1:2::1")[0] == 200
    assert _call(limiter, ip="2001:db8:1:2:ffff::9")[0] == 429
    assert _call(limiter, ip="2001:db8:1:3::1")[0] == 200


def test_memoire_bornee():
    limiter = _limiter(count=1, max_clients=100)
    for i in range(1000):
        _call(limiter, ip=f"10.0.{i // 256}.{i % 256}")
    assert len(limiter.hits) == 100


def test_refus_sans_appeler_la_route():
    called = {"n": 0}

    async def app(scope, receive, send):
        called["n"] += 1
        await _ok_app(scope, receive, send)

    limiter = RateLimit(app, [Rule("t", "POST", "/v1/kept-photos", 1, 60)], clock=Clock())
    _call(limiter)
    _call(limiter, body=b"0" * 100_000)
    assert called["n"] == 1


def test_echelle_des_quotas():
    base = {r.name: r.count for r in default_rules()}
    double = {r.name: r.count for r in default_rules(2)}
    assert all(double[k] == 2 * v for k, v in base.items())
    assert base["conservation"] == 10


def test_branche_dans_l_application(monkeypatch):
    monkeypatch.setenv("PPAI_RATE_LIMIT_SCALE", "0.1")  # 3 analyses par 10 min
    get_settings.cache_clear()
    try:
        from app.main import create_app

        client = TestClient(create_app())
        statuses = [client.post("/v1/analyze-room", files={"image": ("x.jpg", b"pas une image", "image/jpeg")}).status_code
                    for _ in range(4)]
        assert 429 not in statuses[:3]
        assert statuses[3] == 429
        assert client.get("/health").status_code == 200
    finally:
        get_settings.cache_clear()
