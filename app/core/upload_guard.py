"""Garde d'entrée des envois de photos (avant toute lecture du corps).

Deux protections, posées en middleware ASGI pour agir AVANT que FastAPI ne lise le formulaire :

1. **Taille bornée en cours de réception.** Starlette lit tout le formulaire multipart avant
   d'appeler la route : sans cette garde, un envoi de plusieurs Go remplissait la mémoire ou le
   disque avant le contrôle de taille de la route. Un `Content-Length` trop grand est refusé
   d'emblée (413) ; un corps qui dépasse en route est coupé.
2. **Nombre d'envois simultanés borné.** Au-delà, réponse 429 immédiate, sans lire la photo.

Et la photo ne touche jamais le disque : le seuil au-delà duquel Starlette bascule un fichier
reçu dans un fichier temporaire est relevé au-dessus de la taille maximale acceptée.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

from starlette.formparsers import MultiPartParser

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

#: Marge pour l'enveloppe multipart et les petits champs (polygone, occultants).
FORM_OVERHEAD = 1024 * 1024


def keep_uploads_in_memory(max_bytes: int) -> None:
    """Aucun fichier temporaire disque pour une photo acceptée."""
    MultiPartParser.spool_max_size = max(MultiPartParser.spool_max_size, max_bytes + FORM_OVERHEAD)


async def _reply(send: Send, status: int, code: str, message: str) -> None:
    body = json.dumps({"detail": {"code": code, "message": message}}, ensure_ascii=False).encode()
    headers = [
        (b"content-type", b"application/json; charset=utf-8"),
        (b"content-length", str(len(body)).encode()),
        (b"cache-control", b"no-store"),
    ]
    if status == 429:
        headers.append((b"retry-after", b"5"))
    else:  # 413 : le reste du corps n'est pas lu, la connexion ne peut pas resservir.
        headers.append((b"connection", b"close"))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class UploadGuard:
    """`limits` : chemin POST → (octets maximum du corps, envois simultanés maximum)."""

    def __init__(self, app: ASGIApp, limits: dict[str, tuple[int, int]]) -> None:
        self.app = app
        self.limits = limits
        self.active: dict[str, int] = {path: 0 for path in limits}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or scope.get("method") != "POST" or path not in self.limits:
            await self.app(scope, receive, send)
            return
        max_bytes, max_active = self.limits[path]
        declared = dict(scope.get("headers") or []).get(b"content-length")
        if declared is not None:
            try:
                too_big = int(declared) > max_bytes
            except ValueError:
                too_big = True
            if too_big:
                await _reply(send, 413, "file_too_large", "Photo trop volumineuse.")
                return
        if self.active[path] >= max_active:
            # Le corps (déjà borné par Content-Length) est lu puis jeté, sans rien garder : sinon le
            # navigateur, encore en train d'envoyer, voit une coupure réseau au lieu du message.
            await _drain(receive, max_bytes)
            await _reply(
                send, 429, "busy", "Le simulateur est très sollicité. Réessayez dans un instant."
            )
            return
        self.active[path] += 1
        state = {"received": 0, "exceeded": False, "started": False}

        async def capped_receive() -> Message:
            message = await receive()
            if message["type"] == "http.request":
                state["received"] += len(message.get("body", b""))
                if state["received"] > max_bytes:
                    # Corps plus long qu'annoncé : on arrête de lire, le formulaire reste incomplet.
                    state["exceeded"] = True
                    raise _BodyTooLarge
            return message

        async def guarded_send(message: Message) -> None:
            if state["exceeded"]:
                # Quelle que soit la réponse prévue par l'application (400 d'analyse du
                # formulaire…), le client reçoit le vrai motif : 413.
                if message["type"] == "http.response.start" and not state["started"]:
                    state["started"] = True
                    await _reply(send, 413, "file_too_large", "Photo trop volumineuse.")
                return
            if message["type"] == "http.response.start":
                state["started"] = True
            await send(message)

        try:
            await self.app(scope, capped_receive, guarded_send)
        except _BodyTooLarge:
            if not state["started"]:
                await _reply(send, 413, "file_too_large", "Photo trop volumineuse.")
        finally:
            self.active[path] -= 1


async def _drain(receive: Receive, max_bytes: int) -> None:
    """Consomme le corps sans le conserver (au plus `max_bytes`)."""
    total = 0
    while total <= max_bytes:
        message = await receive()
        if message["type"] != "http.request":
            return
        total += len(message.get("body", b""))
        if not message.get("more_body"):
            return


class _BodyTooLarge(Exception):
    """Corps d'envoi au-delà de la limite (levée pendant la réception)."""
