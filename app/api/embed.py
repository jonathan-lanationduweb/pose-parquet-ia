"""GET /v1/embed-config — les sites autorisés à intégrer le simulateur.

Lu par `web/integration/embed.js` (même origine) pour décider à qui la page peut envoyer ses
messages `postMessage`. C'est la MÊME liste que l'en-tête `frame-ancestors` : un site absent ne
peut ni afficher le simulateur, ni dialoguer avec lui. Aucune donnée privée : la liste est de
toute façon visible dans l'en-tête de la page.
"""

from fastapi import APIRouter, Request, Response

router = APIRouter(prefix="/v1", tags=["intégration"])


@router.get("/embed-config")
def embed_config(request: Request, response: Response) -> dict[str, list[str]]:
    response.headers["Cache-Control"] = "no-store"
    return {"parentOrigins": list(request.app.state.embed_origins)}
