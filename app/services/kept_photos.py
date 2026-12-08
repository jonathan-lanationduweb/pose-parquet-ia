"""Photos conservées AVEC le consentement du visiteur (désactivé par défaut).

Règles, toutes appliquées ici et testées dans `tests/test_kept_photos.py` :
- rien n'est écrit sans consentement explicite ; la preuve (version du texte, date) est gardée ;
- chaque photo est chiffrée (Fernet : AES-128-CBC + HMAC-SHA256) avant d'atteindre le disque ;
- la photo est réencodée sans ses métadonnées (GPS, appareil) par l'appelant ;
- suppression automatique après `retention_days` ; le visiteur peut supprimer avant, avec la clé
  de suppression reçue (seule son empreinte SHA-256 est gardée) ;
- on garde la photo et le parquet choisi, AUCUNE donnée de contact ;
- la lecture des photos ne passe par aucune route HTTP : seulement `scripts/photos_conservees.py`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

#: Sans 0/O, 1/I/L : un code lisible au téléphone.
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
REFERENCE_RE = re.compile(r"^PQ-[23456789ABCDEFGHJKMNPQRSTUVWXYZ]{4}-[23456789ABCDEFGHJKMNPQRSTUVWXYZ]{4}$")
PRODUCT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
SUFFIX = ".pqe"
#: Change dès que le texte de consentement affiché change (preuve de ce qui a été accepté).
CONSENT_VERSION = "2026-12-08"
DAY = 86_400


class StorageConfigError(ValueError):
    """Réglage invalide : le service refuse de démarrer plutôt que de stocker mal."""


class StoreFull(RuntimeError):
    """Plafond atteint : rien n'est écrasé."""


def consent_text(retention_days: int) -> str:
    return (
        "J’accepte que ma photo et le parquet choisi soient conservés, chiffrés, pour préparer "
        f"mon devis. Ils seront supprimés automatiquement après {retention_days} jours. "
        "Je peux les supprimer moi-même à tout moment avec mon code."
    )


def new_key() -> str:
    return Fernet.generate_key().decode()


def _hash(delete_key: str) -> str:
    return hashlib.sha256(delete_key.encode()).hexdigest()


@dataclass
class KeptPhotoStore:
    directory: Path
    key: str
    retention_days: int = 30
    max_items: int = 2000

    def __post_init__(self) -> None:
        try:
            self._fernet = Fernet(self.key.encode())
        except (ValueError, TypeError) as exc:
            raise StorageConfigError(
                "PPAI_PHOTO_STORAGE_KEY absente ou invalide (générez-la avec "
                "`python -m scripts.photos_conservees cle`)."
            ) from exc
        if not 1 <= self.retention_days <= 365:
            raise StorageConfigError("PPAI_PHOTO_RETENTION_DAYS doit être entre 1 et 365.")
        self.directory = Path(self.directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            self.directory.chmod(0o700)
        except OSError:
            pass

    # --- chemins -----------------------------------------------------------
    def _path(self, reference: str) -> Path:
        if not REFERENCE_RE.fullmatch(reference):
            raise KeyError(reference)
        return self.directory / f"{reference}{SUFFIX}"

    def _files(self) -> list[Path]:
        return [p for p in self.directory.glob(f"PQ-*{SUFFIX}") if REFERENCE_RE.fullmatch(p.stem)]

    # --- écriture ----------------------------------------------------------
    def keep(self, jpeg: bytes, product_id: str | None, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        self.purge(now)
        if len(self._files()) >= self.max_items:
            raise StoreFull
        product = product_id if product_id and PRODUCT_RE.fullmatch(product_id) else None
        delete_key = secrets.token_urlsafe(32)
        expires = now + self.retention_days * DAY
        for _ in range(20):
            reference = "PQ-" + "".join(secrets.choice(ALPHABET) for _ in range(4)) + "-" + "".join(
                secrets.choice(ALPHABET) for _ in range(4)
            )
            path = self._path(reference)
            if not path.exists():
                break
        else:  # pragma: no cover - 31^8 combinaisons
            raise StoreFull
        meta = {
            "reference": reference,
            "productId": product,
            "createdAt": int(now),
            "expiresAt": int(expires),
            "consent": {"version": CONSENT_VERSION, "at": int(now), "retentionDays": self.retention_days},
            "deleteKeySha256": _hash(delete_key),
        }
        blob = self._fernet.encrypt_at_time(json.dumps(meta).encode() + b"\0" + jpeg, int(now))
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
        os.replace(tmp, path)
        os.utime(path, (now, now))
        return {"reference": reference, "deleteKey": delete_key, "expiresAt": int(expires)}

    # --- lecture (outil d'administration uniquement) -------------------------
    def _open(self, path: Path, now: float | None = None) -> tuple[dict[str, Any], bytes]:
        now = time.time() if now is None else now
        data = self._fernet.decrypt_at_time(path.read_bytes(), self.retention_days * DAY, int(now))
        head, _, jpeg = data.partition(b"\0")
        meta = json.loads(head)
        if meta.get("expiresAt", 0) <= now:
            raise InvalidToken
        return meta, jpeg

    def read(self, reference: str, now: float | None = None) -> tuple[dict[str, Any], bytes]:
        path = self._path(reference)
        if not path.exists():
            raise KeyError(reference)
        try:
            return self._open(path, now)
        except InvalidToken as exc:
            raise KeyError(reference) from exc

    def list(self, now: float | None = None) -> list[dict[str, Any]]:
        out = []
        for path in sorted(self._files()):
            try:
                meta, jpeg = self._open(path, now)
            except (InvalidToken, ValueError, OSError):
                continue
            meta = {k: v for k, v in meta.items() if k != "deleteKeySha256"}
            meta["bytes"] = len(jpeg)
            out.append(meta)
        return out

    # --- suppression -------------------------------------------------------
    def delete(self, reference: str, delete_key: str | None = None) -> bool:
        """Avec `delete_key` (visiteur) : clé vérifiée. Sans (administrateur) : suppression directe."""
        try:
            path = self._path(reference)
        except KeyError:
            return False
        if not path.exists():
            return False
        if delete_key is not None:
            try:
                meta, _ = self._open(path)
            except (InvalidToken, ValueError, OSError):
                return False
            if not secrets.compare_digest(meta.get("deleteKeySha256", ""), _hash(delete_key)):
                return False
        path.unlink(missing_ok=True)
        return True

    def purge(self, now: float | None = None) -> int:
        """Supprime ce qui a dépassé la durée de conservation (date du fichier ; fichiers orphelins)."""
        now = time.time() if now is None else now
        limit = now - self.retention_days * DAY
        removed = 0
        for path in list(self.directory.glob(f"*{SUFFIX}")) + list(self.directory.glob("*.tmp")):
            try:
                stale = path.suffix == ".tmp" and path.stat().st_mtime < now - 3600
                if stale or path.stat().st_mtime <= limit:
                    path.unlink(missing_ok=True)
                    removed += 1
            except OSError:
                continue
        return removed


def store_from_settings(settings: Any, root: Path) -> KeptPhotoStore | None:
    """`None` si l'option est désactivée ; erreur (arrêt du service) si elle est mal réglée."""
    if not settings.photo_storage:
        return None
    directory = Path(settings.photo_storage_dir)
    if not directory.is_absolute():
        directory = root / directory
    resolved = directory.resolve()
    for served in ("tools", "web"):
        if resolved == (root / served).resolve() or (root / served).resolve() in resolved.parents:
            raise StorageConfigError("PPAI_PHOTO_STORAGE_DIR ne doit pas être dans un dossier servi.")
    return KeptPhotoStore(resolved, settings.photo_storage_key, settings.photo_retention_days,
                          settings.photo_storage_max_items)
