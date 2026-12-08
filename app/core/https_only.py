"""HTTPS forcé (option `PPAI_FORCE_HTTPS`), posé en middleware ASGI le plus à l'extérieur.

- Une requête en `http://` est redirigée vers la même adresse en `https://` : 301 pour une
  lecture (GET, HEAD), 308 pour un envoi (le navigateur renvoie alors la même méthode et le même
  corps, sans le transformer en GET). Le corps d'un envoi en clair n'est jamais lu.
- Toute réponse servie en HTTPS porte `Strict-Transport-Security` (un an par défaut) : le
  navigateur refusera ensuite de revenir en `http`, même si l'on tape l'adresse sans le « s ».

**Derrière un proxy** (tunnel Cloudflare, nginx…), le service reçoit du `http` local ; le protocole
d'origine vient de `X-Forwarded-Proto`, lu seulement si la connexion vient d'un proxy de confiance
(uvicorn le fait déjà pour 127.0.0.1 ; ce module le relit au cas où `proxy_headers` serait coupé).

**Adresse officielle** (option `PPAI_CANONICAL_HOST`, ex. `www.simulateur.fr`) : la variante avec ou
sans `www` est redirigée vers elle (même chemin, même paramètres). Les autres noms ne sont pas
touchés (tunnel de test, adresse interne de l'hébergeur…).

**Exemptés** : `localhost`, `127.0.0.1`, `[::1]`, `*.localhost` (le poste de développement reste en
`http`) et `/health` (sondes de l'hébergeur, souvent en `http` interne).
"""

from __future__ import annotations

import ipaddress
from collections.abc import Awaitable, Callable, Iterable, MutableMapping
from typing import Any
from urllib.parse import quote

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

EXEMPT_PATHS = frozenset({"/health"})
_SAFE_METHODS = frozenset({"GET", "HEAD"})


def _host_name(host: str) -> str:
    """`exemple.fr:8443` → `exemple.fr` ; `[::1]:8000` → `::1`."""
    host = host.strip().lower()
    if host.startswith("["):
        return host[1:].split("]", 1)[0]
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def is_local_host(host: str) -> bool:
    name = _host_name(host)
    if name == "localhost" or name.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


def canonical_twin(host: str) -> str:
    """Nom officiel validé et sa variante avec/sans `www` (erreur si le nom est invalide)."""
    name = host.strip().lower().rstrip(".")
    if not _valid_host(name) or "." not in name or _is_ip(name):
        raise ValueError(f"PPAI_CANONICAL_HOST invalide : {host!r} (nom de domaine attendu, sans https:// ni /)")
    return name[4:] if name.startswith("www.") else f"www.{name}"


def _is_ip(name: str) -> bool:
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


class HttpsOnly:
    def __init__(
        self,
        app: ASGIApp,
        hsts_max_age: int = 31_536_000,
        trusted_proxies: Iterable[str] = ("127.0.0.1/32", "::1/128"),
        force_https: bool = True,
        canonical_host: str = "",
    ) -> None:
        self.app = app
        self.force_https = force_https
        self.canonical = canonical_host.strip().lower().rstrip(".")
        self.twin = canonical_twin(self.canonical) if self.canonical else ""
        self.hsts = f"max-age={int(hsts_max_age)}".encode()
        self.trusted = [ipaddress.ip_network(n, strict=False) for n in trusted_proxies]

    def _scheme(self, scope: Scope, headers: dict[bytes, bytes]) -> str:
        scheme = scope.get("scheme", "http")
        peer = (scope.get("client") or ("", 0))[0] or ""
        forwarded = headers.get(b"x-forwarded-proto")
        if forwarded and self._trusted(peer):
            # Plusieurs proxys : le premier protocole est celui du visiteur.
            scheme = forwarded.decode("latin-1").split(",")[0].strip().lower()
        return "https" if scheme in ("https", "wss") else "http"

    def _trusted(self, peer: str) -> bool:
        try:
            address = ipaddress.ip_address(peer)
        except ValueError:
            return False
        return any(address in network for network in self.trusted)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.lower(): v for k, v in scope.get("headers") or []}
        host = headers.get(b"host", b"").decode("latin-1")
        if not host or is_local_host(host) or scope.get("path") in EXEMPT_PATHS:
            await self.app(scope, receive, send)
            return
        scheme = self._scheme(scope, headers)
        if self.twin and _host_name(host) == self.twin:
            await self._redirect(scope, send, self.canonical, "https" if self.force_https else scheme)
            return
        if not self.force_https:
            await self.app(scope, receive, send)
            return
        if scheme == "https":
            await self.app(scope, receive, self._with_hsts(send))
            return
        await self._redirect(scope, send, host, "https")

    def _with_hsts(self, send: Send) -> Send:
        async def wrapped(message: Message) -> None:
            if message["type"] == "http.response.start":
                kept = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"strict-transport-security"]
                message["headers"] = [*kept, (b"strict-transport-security", self.hsts)]
            await send(message)

        return wrapped

    async def _redirect(self, scope: Scope, send: Send, host: str, scheme: str) -> None:
        name = _host_name(host)
        if not _valid_host(name):
            await _plain(send, 400, b"Adresse invalide.")
            return
        # Port explicite d'un http (ex. :80, :8000) : abandonné, HTTPS est sur 443.
        target_host = f"[{name}]" if ":" in name else name
        path = quote(scope.get("path", "/"), safe="/%:@!$&'()*+,;=-._~")
        query = scope.get("query_string", b"")
        location = f"{scheme}://{target_host}{path}" + (f"?{query.decode('latin-1')}" if query else "")
        status = 301 if scope.get("method") in _SAFE_METHODS else 308
        await send({
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"location", location.encode("latin-1", "replace")),
                (b"content-length", b"0"),
                (b"cache-control", b"no-store") if status == 308 else (b"cache-control", b"max-age=3600"),
                # Corps d'un envoi en clair non lu : la connexion ne resservira pas.
                (b"connection", b"close"),
            ],
        })
        await send({"type": "http.response.body", "body": b""})


def _valid_host(name: str) -> bool:
    """Nom DNS ou adresse IP ; rien qui puisse casser l'en-tête `Location`."""
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        pass
    if not name or len(name) > 253:
        return False
    allowed = set("abcdefghijklmnopqrstuvwxyz0123456789-.")
    return all(c in allowed for c in name) and not name.startswith((".", "-"))


async def _plain(send: Send, status: int, body: bytes) -> None:
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": [(b"content-type", b"text/plain; charset=utf-8"), (b"content-length", str(len(body)).encode())],
    })
    await send({"type": "http.response.body", "body": body})
