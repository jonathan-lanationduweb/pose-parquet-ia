"""Limite d'envois par personne (par adresse IP), posée en middleware ASGI.

Complète `upload_guard` : la garde borne la taille et le nombre d'envois simultanés pour tout le
monde ; ici, chaque connexion a son propre quota glissant par action (analyse, conservation…).
Au-delà : 429 avec `Retry-After`, sans traiter la photo.

**Adresse du client.** Par défaut, l'adresse de la connexion TCP. Derrière un proxy (tunnel
Cloudflare, nginx…), toutes les requêtes arrivent de 127.0.0.1 : `client_header` désigne alors
l'en-tête qui porte la vraie adresse (`cf-connecting-ip`, `x-forwarded-for`…). Il n'est lu QUE
si la connexion vient d'un proxy de confiance (`trusted_proxies`, boucle locale par défaut) :
un visiteur direct ne peut pas se faire passer pour un autre en écrivant l'en-tête lui-même.
Les adresses IPv6 sont regroupées par /64 (un abonné reçoit souvent tout un /64).

Mémoire bornée : au plus `max_clients` adresses suivies ; les plus anciennes sont oubliées.
"""

from __future__ import annotations

import ipaddress
import json
import math
import time
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable, Iterable, MutableMapping
from dataclasses import dataclass
from typing import Any

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

#: Corps lu puis jeté avant un refus, pour que le navigateur reçoive le message (au-delà : coupure).
_DRAIN_MAX = 32 * 1024 * 1024


@dataclass(frozen=True)
class Rule:
    """`count` requêtes `method` sur `path` (ou sous `path` si `prefix`) par `window` secondes."""

    name: str
    method: str
    path: str
    count: int
    window: float
    prefix: bool = False

    def matches(self, method: str, path: str) -> bool:
        if method != self.method:
            return False
        return path.startswith(self.path) if self.prefix else path == self.path


def default_rules(scale: float = 1.0) -> list[Rule]:
    """Quotas par connexion. `scale` (réglage) les multiplie tous, par ex. 2 pour un salon."""

    def n(count: int) -> int:
        return max(1, math.ceil(count * scale))

    return [
        Rule("analyse", "POST", "/v1/analyze-room", n(30), 600),
        Rule("pose", "POST", "/v1/placement-constraints", n(60), 600),
        Rule("conservation", "POST", "/v1/kept-photos", n(10), 3600),
        Rule("suppression", "DELETE", "/v1/kept-photos/", n(30), 3600, prefix=True),
        Rule("qr", "POST", "/v1/photo-transfers", n(20), 3600),
        Rule("envoi-telephone", "PUT", "/v1/photo-transfers/", n(20), 3600, prefix=True),
    ]


def parse_networks(value: str | Iterable[str]) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    items = value.split(",") if isinstance(value, str) else list(value)
    return [ipaddress.ip_network(item.strip(), strict=False) for item in items if item.strip()]


def _client_key(ip: str) -> str:
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return "inconnu"
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network(f"{address}/64", strict=False))
    return str(address)


class RateLimit:
    def __init__(
        self,
        app: ASGIApp,
        rules: list[Rule],
        client_header: str = "",
        trusted_proxies: str | Iterable[str] = "127.0.0.1/32,::1/128",
        max_clients: int = 50_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.app = app
        self.rules = rules
        self.client_header = client_header.strip().lower().encode("latin-1")
        self.trusted = parse_networks(trusted_proxies)
        self.max_clients = max_clients
        self.clock = clock
        self.hits: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()

    def client_ip(self, scope: Scope) -> str:
        peer = (scope.get("client") or ("", 0))[0] or ""
        if not self.client_header or not self._trusted(peer):
            return peer
        for name, value in scope.get("headers") or []:
            if name == self.client_header:
                # X-Forwarded-For : la dernière adresse est celle vue par notre proxy (les
                # précédentes viennent du client et peuvent être inventées).
                candidate = value.decode("latin-1").split(",")[-1].strip()
                try:
                    ipaddress.ip_address(candidate)
                except ValueError:
                    return peer
                return candidate
        return peer

    def _trusted(self, peer: str) -> bool:
        try:
            address = ipaddress.ip_address(peer)
        except ValueError:
            return False
        return any(address in network for network in self.trusted)

    def _check(self, rule: Rule, client: str) -> float:
        """0 si la requête passe (et elle est comptée), sinon secondes avant de pouvoir réessayer."""
        now = self.clock()
        key = (rule.name, client)
        bucket = self.hits.get(key)
        if bucket is None:
            bucket = deque()
            self.hits[key] = bucket
            while len(self.hits) > self.max_clients:
                self.hits.popitem(last=False)
        else:
            self.hits.move_to_end(key)
        while bucket and bucket[0] <= now - rule.window:
            bucket.popleft()
        if len(bucket) >= rule.count:
            return bucket[0] + rule.window - now
        bucket.append(now)
        return 0.0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        method, path = scope.get("method", ""), scope.get("path", "")
        rule = next((r for r in self.rules if r.matches(method, path)), None)
        if rule is None:
            await self.app(scope, receive, send)
            return
        wait = self._check(rule, _client_key(self.client_ip(scope)))
        if wait <= 0:
            await self.app(scope, receive, send)
            return
        drained = await _drain(receive)
        await _reply(send, max(1, math.ceil(wait)), close=not drained)


def _wait_text(seconds: int) -> str:
    if seconds < 90:
        return "dans une minute"
    minutes = math.ceil(seconds / 60)
    return f"dans {minutes} minutes"


async def _reply(send: Send, retry_after: int, close: bool) -> None:
    message = f"Trop de demandes depuis votre connexion. Réessayez {_wait_text(retry_after)}."
    body = json.dumps(
        {"detail": {"code": "rate_limited", "message": message, "retryAfter": retry_after}},
        ensure_ascii=False,
    ).encode()
    headers = [
        (b"content-type", b"application/json; charset=utf-8"),
        (b"content-length", str(len(body)).encode()),
        (b"cache-control", b"no-store"),
        (b"retry-after", str(retry_after).encode()),
    ]
    if close:
        headers.append((b"connection", b"close"))
    await send({"type": "http.response.start", "status": 429, "headers": headers})
    await send({"type": "http.response.body", "body": body})


async def _drain(receive: Receive) -> bool:
    """Lit et jette le corps. Faux s'il dépasse `_DRAIN_MAX` (la connexion sera fermée)."""
    total = 0
    while True:
        message = await receive()
        if message["type"] != "http.request":
            return True
        total += len(message.get("body", b""))
        if not message.get("more_body"):
            return True
        if total > _DRAIN_MAX:
            return False
