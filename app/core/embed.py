"""Intégration par iframe : la liste des sites autorisés à afficher le simulateur.

Une seule source de vérité, `PPAI_EMBED_ORIGINS` (origines séparées par des virgules). Elle sert à
DEUX choses, qui doivent rester identiques :

* l'en-tête `Content-Security-Policy: frame-ancestors` de la page du simulateur — le navigateur
  refuse d'afficher le simulateur dans un site absent de la liste ;
* la liste des origines avec lesquelles la page échange des messages `postMessage`
  (`GET /v1/embed-config`, lue par `web/integration/embed.js`).

Vide (défaut) : rien ne change, toutes les réponses gardent `X-Frame-Options: DENY`.

Une origine est `https://hôte[:port]`, sans chemin, sans identifiants, sans joker. `http://` n'est
admis que pour un hôte local (tests sur le poste). Une entrée invalide fait ÉCHOUER le démarrage :
une liste à moitié appliquée serait pire qu'un refus net.
"""

from __future__ import annotations

from urllib.parse import urlsplit

#: Pages du simulateur qui peuvent être encadrées. Toutes les autres réponses restent `DENY`.
EMBEDDABLE_PATHS: frozenset[str] = frozenset({"/tools/product-concept.html"})

#: Scripts publics du chargeur `widget.js` : un site tiers les importe comme modules, ce qui exige
#: un en-tête CORS. Code public sans donnée ; le reste du service n'est jamais ouvert ainsi.
PUBLIC_MODULE_PREFIX = "/web/integration/"

LOOPBACK_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1"})
#: Noms de développement local (WordPress sous WAMP : `site.local`, `site.test`).
LOCAL_SUFFIXES: tuple[str, ...] = (".localhost", ".local", ".test")
MAX_ORIGINS = 32


def _local_host(host: str) -> bool:
    return host in LOOPBACK_HOSTS or host.endswith(LOCAL_SUFFIXES)


def normalize_origin(value: str) -> str:
    """Origine canonique `scheme://host[:port]`, ou ValueError."""
    raw = value.strip()
    if not raw or any(c.isspace() for c in raw) or "*" in raw or ";" in raw or "'" in raw or '"' in raw:
        raise ValueError(f"origine invalide : {value!r}")
    parts = urlsplit(raw)
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError(f"port invalide : {value!r}") from exc
    host = (parts.hostname or "").lower()
    if (
        parts.scheme not in {"https", "http"}
        or not host
        or parts.username is not None
        or parts.password is not None
        or parts.path not in {"", "/"}
        or parts.query
        or parts.fragment
    ):
        raise ValueError(f"origine invalide (attendu https://hôte[:port]) : {value!r}")
    if parts.scheme == "http" and not _local_host(host):
        raise ValueError(f"HTTPS obligatoire hors poste local : {value!r}")
    shown = f"[{host}]" if ":" in host else host
    default = 443 if parts.scheme == "https" else 80
    return f"{parts.scheme}://{shown}" + (f":{port}" if port and port != default else "")


def parse_embed_origins(raw: str) -> list[str]:
    """Liste validée et dédoublonnée ; ValueError à la première entrée invalide."""
    out: list[str] = []
    for item in (raw or "").split(","):
        if not item.strip():
            continue
        origin = normalize_origin(item)
        if origin not in out:
            out.append(origin)
    if len(out) > MAX_ORIGINS:
        raise ValueError(f"trop d'origines d'intégration ({len(out)} > {MAX_ORIGINS})")
    return out


def frame_ancestors(origins: list[str]) -> str:
    return "frame-ancestors 'self' " + " ".join(origins)
