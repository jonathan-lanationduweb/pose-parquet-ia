"""Photos conservées avec consentement — outil d'administration (sur le serveur seulement).

    python -m scripts.photos_conservees cle                     nouvelle clé de chiffrement
    python -m scripts.photos_conservees liste                   codes, parquet, dates
    python -m scripts.photos_conservees exporter PQ-XXXX-XXXX DOSSIER   photo en clair (JPEG)
    python -m scripts.photos_conservees supprimer PQ-XXXX-XXXX
    python -m scripts.photos_conservees purger                  supprime ce qui a expiré

Lit les mêmes réglages que le service (variables PPAI_PHOTO_*). Aucune route web ne lit les photos.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

from app.core.config import get_settings
from app.services.kept_photos import REFERENCE_RE, new_key, store_from_settings

ROOT = Path(__file__).resolve().parent.parent


def _date(ts: int) -> str:
    return datetime.fromtimestamp(ts).strftime("%d/%m/%Y %H:%M")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.photos_conservees")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("cle")
    sub.add_parser("liste")
    sub.add_parser("purger")
    exp = sub.add_parser("exporter")
    exp.add_argument("reference")
    exp.add_argument("dossier")
    sup = sub.add_parser("supprimer")
    sup.add_argument("reference")
    args = parser.parse_args(argv)

    if args.action == "cle":
        print(new_key())
        print("À placer dans PPAI_PHOTO_STORAGE_KEY (jamais dans Git). Perdre la clé = perdre les photos.",
              file=sys.stderr)
        return 0
    store = store_from_settings(get_settings(), ROOT)
    if store is None:
        print("Option désactivée : PPAI_PHOTO_STORAGE=1 et PPAI_PHOTO_STORAGE_KEY sont requis.", file=sys.stderr)
        return 2
    if args.action == "liste":
        items = store.list()
        for m in items:
            print(f"{m['reference']}  parquet={m['productId'] or '-'}  conservée le {_date(m['createdAt'])}"
                  f"  supprimée le {_date(m['expiresAt'])}  {m['bytes'] // 1024} Ko")
        print(f"{len(items)} photo(s).")
        return 0
    if args.action == "purger":
        print(f"{store.purge()} photo(s) expirée(s) supprimée(s).")
        return 0
    reference = args.reference.strip().upper()
    if not REFERENCE_RE.fullmatch(reference):
        print("Code invalide (forme PQ-XXXX-XXXX).", file=sys.stderr)
        return 2
    if args.action == "supprimer":
        print("Supprimée." if store.delete(reference) else "Introuvable.")
        return 0
    try:
        meta, jpeg = store.read(reference)
    except KeyError:
        print("Introuvable ou expirée.", file=sys.stderr)
        return 1
    target = Path(args.dossier) / f"{reference}{'-' + meta['productId'] if meta['productId'] else ''}.jpg"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(jpeg)
    print(f"Exportée : {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
