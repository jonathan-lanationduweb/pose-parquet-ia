"""Photos conservées avec consentement : déclaration, dépôt, suppression par le visiteur.

Aucune route ne permet de LIRE une photo conservée : la consultation se fait sur le serveur,
avec `python -m scripts.photos_conservees`. Option désactivée : toutes les routes répondent 404
sauf `/config`, qui dit `enabled: false` (le bouton n'apparaît pas).
"""

from __future__ import annotations

from fastapi import APIRouter, Form, HTTPException, Request, Response, UploadFile, File
from starlette.concurrency import run_in_threadpool

from app.api.analyze import _read_capped
from app.api.photo_transfer import normalize_photo
from app.services.kept_photos import CONSENT_VERSION, StoreFull, consent_text

router = APIRouter(prefix="/v1/kept-photos", tags=["photos-conservees"])
NO_STORE = {"Cache-Control": "no-store"}
MAX_BYTES = 20 * 1024 * 1024
#: Valeur exacte envoyée par la case cochée : jamais déduite d'un autre champ.
CONSENT_VALUE = "oui"


def _store(request: Request):
    store = getattr(request.app.state, "kept_photos", None)
    if store is None:
        raise HTTPException(404, "Option non disponible.")
    return store


@router.get("/config")
async def config(request: Request, response: Response) -> dict[str, object]:
    response.headers.update(NO_STORE)
    store = getattr(request.app.state, "kept_photos", None)
    if store is None:
        return {"enabled": False}
    return {
        "enabled": True,
        "retentionDays": store.retention_days,
        "consentVersion": CONSENT_VERSION,
        "consentText": consent_text(store.retention_days),
    }


@router.post("", status_code=201)
async def keep_photo(
    request: Request,
    response: Response,
    image: UploadFile = File(...),
    consent: str = Form(""),
    consentVersion: str = Form(""),  # noqa: N803 - nom du champ côté navigateur
    productId: str = Form(""),  # noqa: N803
) -> dict[str, object]:
    store = _store(request)
    if consent != CONSENT_VALUE or consentVersion != CONSENT_VERSION:
        raise HTTPException(422, "Consentement requis : cochez la case pour conserver la photo.")
    data = await _read_capped(image, MAX_BYTES)
    jpeg = await run_in_threadpool(normalize_photo, data)  # vérifie, oriente, retire EXIF/GPS
    try:
        result = await run_in_threadpool(store.keep, jpeg, productId or None)
    except StoreFull as exc:
        raise HTTPException(
            503, "La conservation est momentanément indisponible. Votre photo n’a pas été gardée."
        ) from exc
    response.headers.update(NO_STORE)
    return result


@router.delete("/{reference}", status_code=204)
async def delete_photo(reference: str, request: Request) -> Response:
    store = _store(request)
    key = request.headers.get("X-Delete-Key", "")
    if len(reference) > 32 or not key or len(key) > 128:
        raise HTTPException(404, "Photo introuvable ou déjà supprimée.")
    if not await run_in_threadpool(store.delete, reference, key):
        raise HTTPException(404, "Photo introuvable ou déjà supprimée.")
    return Response(status_code=204, headers=NO_STORE)
