"""GET /health — le service répond-il ?

Volontairement pauvre. Un point de santé public ne dit ni la version de l'OS,
ni un chemin, ni un nom de machine, ni la liste des modèles chargés : ce sont
des renseignements gratuits pour qui cherche une prise.

Le front s'en sert pour une seule décision : proposer ou non l'analyse
automatique. Si le service ne répond pas, l'interface ne mentionne pas la
fonction — elle n'existe pas ce jour-là.

## LOT PHOTO.2 : `experimentalFloor`

Quand — et seulement quand — le service tourne avec `PPAI_EXPERIMENTAL_FLOOR`,
la réponse gagne un mot : `loading`, `ready` ou `error`. Pas le nom du
modèle, pas ses durées : seulement de quoi savoir si la première photo
attendra. Sans le drapeau, la réponse est exactement celle d'avant.

## V4 (A10, RT-F2) : `placementEngine`

Quand — et seulement quand — `PPAI_PLACEMENT_ENGINE_V1` est allumé, la
réponse gagne `placementEngine: "v1"`. Le front en a besoin pour une seule
décision : après un échec d'analyse, ouvrir un tracé VIERGE (moteur V1, la
photo peut être non prise en charge) ou le plan par défaut (comportement de
base). Drapeau éteint : réponse inchangée, octet pour octet.
"""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import SERVICE_NAME, get_settings
from app.services import model_warmup

router = APIRouter(tags=["service"])


class Health(BaseModel):
    """Réponse de `/health`."""

    model_config = ConfigDict(populate_by_name=True)

    status: Literal["ok"] = "ok"
    service: str = SERVICE_NAME
    experimental_floor: Literal["loading", "ready", "error", "idle"] | None = Field(
        default=None, alias="experimentalFloor"
    )
    placement_engine: Literal["v1"] | None = Field(default=None, alias="placementEngine")


@router.get(
    "/health",
    response_model=Health,
    response_model_exclude_none=True,
    response_model_by_alias=True,
    summary="État du service",
)
def health() -> Health:
    settings = get_settings()
    corps: dict[str, str] = {}
    if bool(getattr(settings, "placement_engine_v1", False)):
        corps["placementEngine"] = "v1"
    if not settings.experimental_floor:
        return Health.model_validate(corps)
    etat = model_warmup.status()
    # `disabled` côté préchauffage avec le drapeau allumé : préchauffage
    # désactivé, le modèle se chargera à la première photo.
    corps["experimentalFloor"] = "idle" if etat == "disabled" else etat
    return Health.model_validate(corps)
