"""Garde d'entrée des envois de photos : taille, simultanéité, aucun fichier temporaire."""

import asyncio
import json

from starlette.formparsers import MultiPartParser

from app.core.config import get_settings
from app.core.upload_guard import UploadGuard
from app.main import REQUEST_ID_HEADER


def _run(guard, body_chunks, headers=()):
    """Appelle la garde comme le ferait le serveur ; renvoie (statut, corps, octets lus par l'app)."""
    sent, seen = [], {"bytes": 0}
    chunks = list(body_chunks)

    async def receive():
        if chunks:
            data = chunks.pop(0)
            return {"type": "http.request", "body": data, "more_body": bool(chunks)}
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "POST", "path": "/v1/analyze-room", "headers": list(headers)}
    asyncio.run(guard(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], body, seen


def _reading_app(seen):
    async def app(scope, receive, send):
        while True:
            message = await receive()
            seen["bytes"] += len(message.get("body", b""))
            if not message.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    return app


def test_content_length_trop_grand_refuse_sans_rien_lire():
    seen = {"bytes": 0}
    guard = UploadGuard(_reading_app(seen), {"/v1/analyze-room": (1000, 4)})
    status, body, _ = _run(guard, [b"x" * 10], headers=[(b"content-length", b"5000000000")])
    assert status == 413
    assert json.loads(body)["detail"]["code"] == "file_too_large"
    assert seen["bytes"] == 0


def test_corps_plus_long_qu_annonce_coupe_en_route():
    seen = {"bytes": 0}
    guard = UploadGuard(_reading_app(seen), {"/v1/analyze-room": (1000, 4)})
    status, _, _ = _run(guard, [b"x" * 600] * 10)  # 6 000 octets sans Content-Length
    assert status == 413
    assert seen["bytes"] <= 1200  # la lecture s'arrête dès le dépassement


def test_corps_dans_la_limite_passe():
    seen = {"bytes": 0}
    guard = UploadGuard(_reading_app(seen), {"/v1/analyze-room": (1000, 4)})
    status, body, _ = _run(guard, [b"x" * 400, b"y" * 400])
    assert (status, body) == (200, b"ok")
    assert guard.active["/v1/analyze-room"] == 0


def test_trop_d_envois_simultanes_refuses_sans_lecture():
    seen = {"bytes": 0}
    guard = UploadGuard(_reading_app(seen), {"/v1/analyze-room": (1000, 2)})
    guard.active["/v1/analyze-room"] = 2  # deux envois déjà en cours
    status, body, _ = _run(guard, [b"x" * 10])
    assert status == 429
    assert json.loads(body)["detail"]["code"] == "busy"
    assert seen["bytes"] == 0
    assert guard.active["/v1/analyze-room"] == 2


def test_aucun_fichier_temporaire_pour_une_photo_acceptee(client):
    # Starlette bascule un fichier reçu sur disque au-delà de spool_max_size.
    assert MultiPartParser.spool_max_size >= get_settings().max_upload_bytes


def test_gros_envoi_refuse_par_l_api(client):
    response = client.post(
        "/v1/analyze-room",
        content=b"x" * 10,
        headers={"content-type": "multipart/form-data; boundary=b", "content-length": str(10**10)},
    )
    assert response.status_code == 413


def test_identifiant_de_requete_hostile_remplace(client):
    for hostile in ("a" * 200, "abc def", "x<script>"):
        rid = client.get("/health", headers={REQUEST_ID_HEADER: hostile}).headers[REQUEST_ID_HEADER]
        assert rid != hostile and len(rid) <= 64
    assert client.get("/health", headers={REQUEST_ID_HEADER: "abc-123.x"}).headers[REQUEST_ID_HEADER] == "abc-123.x"
