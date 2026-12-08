"""Le pipeline d'analyse : l'ordre des étages, et la décision finale.

C'est le seul module qui connaît l'enchaînement complet. Chaque étage est
appelé ici, chronométré ici, et son verdict remonte ici. Les étages, eux, ne
se connaissent pas entre eux : on doit pouvoir remplacer un modèle de
segmentation sans toucher à autre chose que sa propre fonction.

L'ordre n'est pas arbitraire. Le redressement EXIF vient en premier parce que
tout le reste mesure sur l'image droite. L'analyse d'objectif vient avant
toute géométrie parce qu'une distorsion non détectée entre dans tous les
relevés suivants sans plus rien qui la distingue.
"""

# Annotations differees : `numpy` et le schema experimental ne sont importes
# que pour la verification de types, et ce module doit rester importable sans
# torch ni transformers.
from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.timing import Timings
from app.core.warnings import BLOCKING, Warn
from app.schemas.analysis import AnalysisResult, AnalysisStatus, ImageInfo
from app.services import image_quality, lens_analysis, scene_builder
from app.services.image_loader import LoadedImage, load_image, luma

if TYPE_CHECKING:
    import numpy as np

    from app.schemas.analysis import ExperimentalOutputs

log = get_logger("services.pipeline")


@dataclass(frozen=True, slots=True)
class Analysis:
    """Résultat, plus ce que l'appelant a le droit de journaliser.

    Le résultat part au client, `log_fields` part dans les logs. Les séparer
    évite qu'on journalise un jour l'objet entier « parce qu'il est là » —
    avec, demain, une carte de masque en base64 dedans.
    """

    result: AnalysisResult
    log_fields: dict[str, object]


def _image_info(image: LoadedImage) -> ImageInfo:
    """Dimensions et format, après redressement."""
    return ImageInfo(
        width=image.width,
        height=image.height,
        aspect_ratio=round(image.width / image.height, 5),
        megapixels=round(image.width * image.height / 1e6, 3),
        format=image.format,
        exif_orientation_applied=image.exif_orientation_applied,
    )


def _decide_status(warnings: list[Warn], scene_present: bool) -> AnalysisStatus:
    """Traduit l'état des étages et des avertissements en un statut.

    La hiérarchie est volontairement pessimiste :

    * un avertissement bloquant (photo inexploitable) ferme le dossier —
      `rejected` ;
    * sans scène, on ne prétend pas avoir analysé la pièce —
      `analysis_incomplete` ;
    * avec une scène mais des avertissements, on demande une relecture
      humaine — `needs_manual_adjustment`.

    Le cas `success` n'est donc atteignable qu'avec une scène et aucun
    avertissement. C'est strict, et c'est le but : il est bien plus facile de
    détendre ce critère plus tard que de rattraper une géométrie fausse déjà
    montrée à quelqu'un.
    """
    if any(warning in BLOCKING for warning in warnings):
        return AnalysisStatus.REJECTED
    if not scene_present:
        return AnalysisStatus.ANALYSIS_INCOMPLETE
    return AnalysisStatus.NEEDS_MANUAL_ADJUSTMENT if warnings else AnalysisStatus.SUCCESS


def _segmentation_experimentale(
    rgb: np.ndarray, focal_35mm: float | None = None, *, progressive: bool = False
) -> ExperimentalOutputs | None:
    """Segmentation exploratoire du sol — **hors contrat, sur demande**.

    Trois refus tenus ici, et ils tiennent ensemble :

    * un echec ne casse jamais l'analyse. Un modele absent, une memoire
      insuffisante, une dependance manquante : l'analyse normale a deja
      reussi, et une sortie experimentale ne doit pas l'emporter avec elle ;
    * le champ officiel `sceneData` reste nul. Depuis le LOT PHOTO.1, une
      scene EXPERIMENTALE peut voyager dans `experimental.floor.sceneData`,
      avec sa confiance et son statut : c'est une proposition que le front
      montre comme telle, pas une detection validee ;
    * rien n'est renvoye quand le drapeau est faux, et c'est l'appelant qui
      l'a verifie avant d'entrer ici.
    """
    from app.schemas.analysis import ExperimentalFloor, ExperimentalOutputs
    from app.schemas.scene_data import Point

    try:
        candidat = get_settings().experimental_floor_candidate
        from app.services import model_warmup

        # LOT PHOTO.2 : si le préchauffage de démarrage est en cours, on
        # l'attend au lieu de charger le modèle une seconde fois en parallèle.
        model_warmup.wait_ready(timeout=300)
        moteur: Any = model_warmup.segmenter_pour(candidat)

        from app.services.floor_segmentation import mask_to_png_bytes

        resultat = moteur.segment(rgb)

        def bord_haute_resolution(masque: Any) -> tuple[Any, dict[str, Any]]:
            """Bord du sol relu sur tuiles fines (passe qualité seulement)."""
            # Un incident ici ne doit jamais faire perdre le sol déjà segmenté.
            try:
                reglages = get_settings()
                if not getattr(reglages, "highres_boundary", False) or not hasattr(
                    moteur, "probabilite_sol"
                ):
                    return masque, {"status": "disabled"}
                from app.services.floor_highres import raffiner_bord

                r = raffiner_bord(
                    rgb,
                    masque,
                    moteur.probabilite_sol,
                    echelle=getattr(reglages, "highres_boundary_scale", 2.0),
                )
            except Exception:
                log.exception("bord haute resolution indisponible")
                return masque, {"status": "error"}
            return r.masque, {
                "status": "applied",
                "scale": r.echelle,
                "tiles": r.tuiles,
                "changedPixels": r.changes,
                "ms": r.ms,
            }

        def votes_objets(masque: Any) -> tuple[Any, dict[str, Any]]:
            """Foreground Evidence V1 (flag): object votes of fine tiles, quality pass only."""
            try:
                reglages = get_settings()
                if not getattr(reglages, "foreground_evidence_v1", False) or not hasattr(
                    moteur, "classes_tuile"
                ):
                    return None, {"status": "disabled"}
                from app.services.foreground_evidence import tiled_object_votes

                votes, rapport = tiled_object_votes(
                    rgb,
                    masque,
                    moteur.classes_tuile,
                    scale=getattr(reglages, "foreground_evidence_scale", 1.0),
                )
            except Exception:
                log.exception("evidence objet indisponible")
                return None, {"status": "error"}
            return votes, {"status": "applied", **rapport}

        def sans_plinthe(
            masque: Any, horizon: float | None, geometry: Any = None
        ) -> tuple[Any, dict[str, Any]]:
            """Retire la plinthe du sol (V2, passe qualité) seulement si la preuve est forte.

            Analyse PHOTO : ne dépend d'aucun produit. Hors `SKIRTING_CONFIDENT`,
            le masque rendu est le masque reçu, inchangé.
            """
            # Comme le bord haute résolution : un incident ici garde le masque.
            try:
                if not getattr(get_settings(), "skirting_separation", False):
                    return masque, {"status": "disabled"}
                from app.services.skirting_resolution import geometry_evidence, guarded_skirting

                evidence = geometry_evidence(geometry)
                evidence["semanticConfidence"] = resultat.metadata.get("floor_confidence")
                sep = guarded_skirting(
                    masque,
                    rgb,
                    horizon,
                    resultat.labels,
                    evidence=evidence,
                    normalized=get_settings().skirting_resolution_normalized,
                )
                diag = sep.diagnostic(masque.shape[1], masque.shape[0])
            except Exception:
                log.exception("separation sol/plinthe indisponible")
                return masque, {
                    "status": "error",
                    "state": "SKIRTING_ERROR_FAILSAFE",
                    "fallbackReason": "ERROR_FAILSAFE",
                    "segments": [],
                    "fallbackMessage": "Erreur technique : masque initial conservé.",
                    "failsafe": True,
                }
            return sep.masque, {"status": "applied" if sep.applique else sep.etat, **diag}

        bord_hr: dict[str, Any] = {"status": "deferred" if progressive else "disabled"}
        plinthe: dict[str, Any] = {"status": "deferred" if progressive else "disabled"}
        if not progressive:
            import dataclasses

            from app.services.floor_segmentation import mask_boundary

            masque_hr, bord_hr = bord_haute_resolution(resultat.mask)
            if bord_hr.get("status") == "applied":
                resultat = dataclasses.replace(
                    resultat, mask=masque_hr, boundary=mask_boundary(masque_hr)
                )
        png = mask_to_png_bytes(resultat.mask)
        hauteur, largeur = resultat.mask.shape[:2]
        votes, votes_info = (None, {"status": "deferred" if progressive else "disabled"})
        if not progressive:
            votes, votes_info = votes_objets(resultat.mask)
        extra = {"object_votes": votes} if votes is not None else {}

        # LOT PHOTO.1 : du masque a une scene EXPERIMENTALE. Son echec est
        # separe de celui du masque : une geometrie impossible laisse le
        # masque visible et dit `no_floor`, elle n'efface pas la segmentation.
        scene_exp = None
        try:
            from app.services.floor_scene import build_experimental_scene

            scene_exp = build_experimental_scene(
                resultat.mask,
                largeur,
                hauteur,
                labels=resultat.labels,
                candidate=resultat.candidate,
                min_confidence=get_settings().experimental_floor_min_confidence,
                # LOT PHOTO.2 : l'horizon et la focale se lisent dans les
                # droites de la photo et dans son EXIF, pas seulement dans le
                # masque. L'image reste en mémoire, jamais écrite.
                image_rgb=rgb,
                floor_confidence=resultat.metadata.get("floor_confidence"),
                exif_focal_35mm=focal_35mm,
                quality_pass=not progressive,
                **extra,
            )
        except Exception:
            log.exception("scene experimentale indisponible")

        # Passe unique : la plinthe se retire une fois l'horizon connu, puis la
        # scène est reconstruite avec la MÊME perspective.
        if not progressive and (scene_exp is None or scene_exp.geometry is None):
            _, plinthe = sans_plinthe(resultat.mask, None, None)
        if not progressive and scene_exp is not None and scene_exp.geometry is not None:
            masque_p, plinthe = sans_plinthe(
                resultat.mask, scene_exp.geometry.horizon, scene_exp.geometry
            )
            if plinthe.get("status") == "applied":
                try:
                    import dataclasses

                    from app.services.floor_scene import build_experimental_scene
                    from app.services.floor_segmentation import mask_boundary

                    resultat = dataclasses.replace(
                        resultat, mask=masque_p, boundary=mask_boundary(masque_p)
                    )
                    png = mask_to_png_bytes(resultat.mask)
                    scene_exp = build_experimental_scene(
                        resultat.mask,
                        largeur,
                        hauteur,
                        labels=resultat.labels,
                        candidate=resultat.candidate,
                        min_confidence=get_settings().experimental_floor_min_confidence,
                        image_rgb=rgb,
                        floor_confidence=resultat.metadata.get("floor_confidence"),
                        exif_focal_35mm=focal_35mm,
                        quality_pass=True,
                        stable_perspective=scene_exp.geometry,
                        **extra,
                    )
                except Exception:
                    log.exception("scene sans plinthe indisponible")

        if scene_exp:
            scene_exp.provenance["skirting"] = plinthe
            scene_exp.provenance["highResBoundary"] = bord_hr
            scene_exp.provenance["objectEvidence"] = votes_info
            scene_exp.provenance["modelWarmupMs"] = model_warmup.report()["timingsMs"]
            resultat.timings.update(scene_exp.provenance.get("timingsMs", {}))
        walls = None
        if get_settings().enable_walls:
            from app.services.wall_regions import wall_regions

            try:
                walls = wall_regions(resultat.labels, rgb)
                resultat.timings["wall_regions"] = walls.get("timingMs", 0.0)
            except Exception:
                log.exception("wall regions unavailable")
        output = ExperimentalOutputs(
            walls=walls,
            floor=ExperimentalFloor(
                candidate=resultat.candidate,
                mask_png_base64=base64.b64encode(png).decode("ascii"),
                mask_width=largeur,
                mask_height=hauteur,
                coverage=round(resultat.coverage, 4),
                boundary=[[Point(x=x, y=y) for x, y in contour] for contour in resultat.boundary],
                timings_ms=resultat.timings,
                metadata=dict(resultat.metadata),
                scene_data=scene_exp.scene if scene_exp else None,
                scene_status=scene_exp.status if scene_exp else "no_floor",
                scene_confidence=scene_exp.confidence if scene_exp else None,
                perspective=scene_exp.perspective if scene_exp else {},
                rug=scene_exp.rug if scene_exp else {},
                scene_provenance=scene_exp.provenance if scene_exp else {},
            ),
        )
        if progressive and scene_exp is not None and scene_exp.scene is not None:
            from app.services import scene_refinement_jobs

            # Capture arrays once; the worker never calls segment() again.
            def refine() -> dict[str, Any]:
                assert scene_exp is not None
                # La passe qualité relit le bord du sol sur tuiles fines.
                masque_final, bord_final = bord_haute_resolution(resultat.mask)
                votes_final, votes_final_info = votes_objets(masque_final)
                masque_final, plinthe_final = sans_plinthe(
                    masque_final,
                    scene_exp.geometry.horizon if scene_exp.geometry is not None else None,
                    scene_exp.geometry,
                )
                final = build_experimental_scene(
                    masque_final,
                    largeur,
                    hauteur,
                    labels=resultat.labels,
                    candidate=resultat.candidate,
                    image_rgb=rgb,
                    floor_confidence=resultat.metadata.get("floor_confidence"),
                    exif_focal_35mm=focal_35mm,
                    stable_perspective=scene_exp.geometry,
                    **({"object_votes": votes_final} if votes_final is not None else {}),
                )
                final.provenance["modelWarmupMs"] = model_warmup.report()["timingsMs"]
                final.provenance["highResBoundary"] = bord_final
                final.provenance["skirting"] = plinthe_final
                final.provenance["objectEvidence"] = votes_final_info
                refined = output.model_copy(deep=True)
                assert refined.floor is not None
                if "applied" in (bord_final.get("status"), plinthe_final.get("status")):
                    refined.floor.mask_png_base64 = base64.b64encode(
                        mask_to_png_bytes(masque_final)
                    ).decode("ascii")
                refined.floor.scene_data = final.scene
                refined.floor.scene_status = final.status
                refined.floor.scene_confidence = final.confidence
                refined.floor.scene_provenance = final.provenance
                refined.floor.timings_ms.update(final.provenance.get("timingsMs", {}))
                refined.floor.scene_provenance["refinement"] = {"status": "complete"}
                return refined.model_dump(by_alias=True, exclude_none=False)

            token = scene_refinement_jobs.submit(refine)
            if output.floor is not None:
                output.floor.scene_provenance["refinement"] = (
                    {"status": "pending", "token": token}
                    if token
                    else {"status": "unavailable", "reason": "quality_worker_capacity"}
                )
        return output
    except Exception:
        # On ne dit rien de plus qu'ici : la sortie experimentale est absente,
        # l'analyse normale est intacte, et la trace reste dans les logs du
        # service — jamais dans la reponse.
        log.exception("segmentation experimentale indisponible")
        return None


def analyse_room(data: bytes, *, fast_preview: bool = False, progressive: bool = False) -> Analysis:
    """Analyse une photo de pièce, d'octets bruts à `AnalysisResult`.

    :raises ImageRejected: si la photo n'entre pas dans le pipeline. C'est la
        couche API qui traduit en code HTTP — pas ce module, qui n'a pas à
        savoir qu'il sert une API.
    """
    timings = Timings()

    with timings.measure("load_image"):
        with timings.measure("decode"):
            image = load_image(data)
        with timings.measure("luma"):
            luma01 = luma(image.rgb)

    info = _image_info(image)
    warnings: list[Warn] = []

    with timings.measure("quality_analysis"):
        quality = image_quality.analyse_quality(luma01)
    warnings += image_quality.quality_warnings(quality, info.width, info.height)

    # Une photo déjà rejetée n'a pas à payer l'analyse d'objectif : le verdict
    # ne changerait rien, et le suivi d'arêtes est l'étage le plus coûteux du
    # LOT 0.
    # The visualizer must try its detector on a decoded small upload as well.
    # Keep the resolution warning, but do not confuse it with a failed floor
    # detection. The regular diagnostic API keeps its original rejection policy.
    small_visualizer_preview = (
        fast_preview and get_settings().experimental_floor and Warn.IMAGE_TOO_SMALL in warnings
    )
    decision_warnings = [
        warning
        for warning in warnings
        if not (small_visualizer_preview and warning == Warn.IMAGE_TOO_SMALL)
    ]
    blocked = any(warning in BLOCKING for warning in decision_warnings)
    lens = None
    if not blocked and not fast_preview:
        with timings.measure("lens_analysis"):
            lens = lens_analysis.analyse_lens(luma01)
        warnings += lens_analysis.lens_warnings(lens)

    with timings.measure("scene_builder"):
        scene = scene_builder.build_scene_data()
    warnings += scene_builder.missing_stage_warnings()

    # L'etage experimental, et son defaut : RIEN. Sans le drapeau, le
    # pipeline se termine exactement comme avant le LOT C.0.
    experimental = None
    if get_settings().experimental_floor and not blocked:
        # L'etage `segmentation` etait declare depuis le LOT 0 et jamais
        # execute : c'est exactement celui-ci. On ne cree pas un nom de plus
        # pour la meme chose, et une duree mesuree ici dit enfin quelque
        # chose. Ce qu'elle ne dit pas : que la segmentation soit livree.
        with timings.measure("segmentation"):
            experimental = _segmentation_experimentale(
                image.rgb, image.focal_35mm, progressive=progressive
            )

    status = _decide_status(
        [
            warning
            for warning in warnings
            if not (small_visualizer_preview and warning == Warn.IMAGE_TOO_SMALL)
        ],
        scene is not None,
    )
    result = AnalysisResult(
        status=status,
        # Aucune confiance n'est publiée tant qu'aucun étage de géométrie
        # n'existe : c'est sur ce nombre que le front décide d'ouvrir ou non
        # l'écran de correction, et l'inventer serait le pire mensonge que ce
        # service puisse dire.
        confidence=None,
        warnings=warnings,
        image=info,
        quality=quality,
        lens=lens,
        scene_data=scene,
        timings=timings.as_dict(),
        experimental=experimental,
    )

    return Analysis(
        result=result,
        log_fields={
            "status": status.value,
            "width": info.width,
            "height": info.height,
            "format": info.format,
            "exif_applied": info.exif_orientation_applied,
            "warnings": [w.value for w in warnings],
            "total_ms": result.timings.get("total_ms"),
        },
    )
