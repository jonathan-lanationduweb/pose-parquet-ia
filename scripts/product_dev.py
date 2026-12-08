"""Démarrage local du visualiseur et de son analyse : python -m scripts.product_dev."""

from __future__ import annotations

import argparse
import json
import os
import socket
import urllib.error
import urllib.request
from pathlib import Path

import uvicorn


# Profil « produit » : uniquement des flags déjà validés (Gate 03, Fine, Halo).
# Seed Recovery / Seed Decontamination restent volontairement absents (OFF).
PRODUCT_PROFILE = {
    "PPAI_PLACEMENT_ENGINE_V1": "1",
    "PPAI_FINE_OCCLUSION_V1": "1",
    "PPAI_OCCLUSION_HALO_V1": "1",
    "PPAI_FLOOR_MASK_COHERENCE_V1": "1",
    "PPAI_MASK_QUALITY_VETO_V1": "1",
    "PPAI_PHOTO_REFINER_LOCAL_ENVELOPE_V1": "1",
    # Bords nets sous canapés, fauteuils, poufs, lits : le sol que le modèle haute résolution
    # voit sous leur débord redevient du parquet (passe limitée aux zones concernées).
    "PPAI_THICK_OBJECT_FLOOR_PRIORITY_V1": "1",
    # Sol entre les pieds de chaise : une jonction n'est un bord d'objet que s'il y a une vraie
    # marche de luminosité ou de teinte (les joints de parquet ne bloquent plus).
    "PPAI_PHOTO_REFINER_JUNCTION_STEP_V1": "1",
    # Bandes fines sous l'avant des canapés / fauteuils / poufs : le sol dans l'ombre redevient parquet.
    "PPAI_SOFT_OBJECT_BAND_RELEASE_V1": "1",
    # Sol peu visible (sous un îlot, derrière un canapé) : posé en proposition au lieu d'être rejeté.
    "PPAI_SMALL_FLOOR_PROPOSAL_V1": "1",
    # Sol encerclé d'objets (entre un jouet, un berceau et un tapis) : rendu au parquet si le modèle
    # le dit sol et que sa couleur est celle du sol visible.
    "PPAI_ENCLOSED_FLOOR_RELEASE_V1": "1",
    # Sol pris pour un meuble par le modèle (planches claires au bas de la photo « vues » comme une
    # table) : rendu au parquet si la photo montre la même surface que le sol visible, sans bord.
    "PPAI_MISLABELED_FLOOR_RELEASE_V1": "1", "PPAI_EDGE_RUG_RELEASE_V1": "1", "PPAI_FLOOR_SPECK_RELEASE_V1": "1",
    # Petites photos (web, messagerie) : analysées dès 320 px au lieu d'être refusées sous 640 px ;
    # le visualiseur calcule le parquet en haute définition (agrandissement local).
    "PPAI_MIN_LONG_SIDE": "320",
}


def port_is_available(port: int) -> bool:
    """Check before loading models; Windows must not share an occupied socket."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            listener.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def running_health(port: int) -> dict | None:
    """`/health` of our local service on this port, without system proxies; None otherwise."""
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/health", timeout=2) as response:
            health = json.load(response)
    except (OSError, ValueError, urllib.error.URLError):
        return None
    if (
        isinstance(health, dict)
        and health.get("service") == "pose-parquet-ai"
        and health.get("status") == "ok"
    ):
        return health
    return None


def is_product_server(port: int) -> bool:
    """Recognize our local service without using system proxies."""
    return running_health(port) is not None


def main() -> None:
    """Active le preset dans ce processus seulement, toujours sur le loopback."""
    parser = argparse.ArgumentParser(description="Visualiseur Parquet — développement local")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--candidate",
        choices=("oneformer", "upernet", "opencv"),
        default=os.environ.get("PPAI_EXPERIMENTAL_FLOOR_CANDIDATE", "oneformer"),
    )
    # Le profil produit est le comportement PAR DÉFAUT : lancée sans option, l'ancienne
    # configuration (tous les flags OFF) laissait des photos importées sans parquet et
    # des bords moins propres. `--base` la retrouve, pour comparer.
    profil = parser.add_mutually_exclusive_group()
    profil.add_argument(
        "--produit",
        dest="base",
        action="store_false",
        help=(
            "Profil produit (défaut) : moteur de placement V1 (AUTO / proposition à vérifier / "
            "non pris en charge), occlusion fine, halo et contrôle du masque. "
            "Une variable PPAI_* déjà définie garde la priorité."
        ),
    )
    profil.add_argument(
        "--base",
        dest="base",
        action="store_true",
        help="Ancien comportement, sans le profil produit (comparaison uniquement).",
    )
    parser.add_argument(
        "--embed-origin",
        action="append",
        default=[],
        metavar="URL",
        help="Site autorisé à intégrer le simulateur en iframe (répétable), "
        "ex. --embed-origin https://www.monsite.fr",
    )
    parser.set_defaults(base=False)
    args = parser.parse_args()
    if args.embed_origin:
        from app.core.embed import parse_embed_origins

        try:
            os.environ["PPAI_EMBED_ORIGINS"] = ",".join(parse_embed_origins(",".join(args.embed_origin)))
        except ValueError as exc:
            parser.error(f"--embed-origin : {exc}")
    if not 1 <= args.port <= 65535:
        parser.error("Le port doit être compris entre 1 et 65535.")
    if not port_is_available(args.port):
        if is_product_server(args.port):
            print("Le visualiseur est déjà démarré.", flush=True)
            health = running_health(args.port) or {}
            if not args.base and health and health.get("placementEngine") != "v1":
                # Piège mesuré le 01/12 : relancer la commande sans arrêter l'ancienne instance
                # laissait tourner un visualiseur SANS le profil produit (ancien code).
                print(
                    "ATTENTION : l'instance déjà démarrée n'a PAS le profil produit (ancien code ou "
                    "ancien lancement). Fermez sa fenêtre ou faites Ctrl+C dedans, puis relancez "
                    "cette commande.",
                    flush=True,
                )
            print(
                f"Visualiseur : http://127.0.0.1:{args.port}/tools/product-concept.html", flush=True
            )
            print(
                "Après une modification Python, arrêtez la première instance avec Ctrl+C, "
                "puis relancez cette commande.",
                flush=True,
            )
            return
        parser.error(
            f"Le port {args.port} est occupé par un autre service. "
            f"Utilisez --port {args.port + 1 if args.port < 65535 else 8001}."
        )
    # All weights are already installed on this workstation. Keep warmup independent
    # from Hub metadata requests; operators can opt out for initial installation.
    installed = Path("models/hf-cache/models--shi-labs--oneformer_ade20k_swin_tiny/snapshots")
    if args.candidate == "oneformer" and installed.exists():
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ["PPAI_DEV_SERVE_STATIC"] = "1"
    os.environ["PPAI_EXPERIMENTAL_FLOOR"] = "1"
    os.environ["PPAI_EXPERIMENTAL_FLOOR_WARMUP"] = "1"
    os.environ["PPAI_EXPERIMENTAL_FLOOR_CANDIDATE"] = args.candidate
    if not args.base:
        for name, value in PRODUCT_PROFILE.items():
            os.environ.setdefault(name, value)
        active = ", ".join(f"{name}={os.environ[name]}" for name in PRODUCT_PROFILE)
        print(f"Profil produit : {active}", flush=True)
    else:
        print("Profil de base (--base) : moteur de placement, occlusion fine et halo désactivés.", flush=True)
    # Avoid oversized default thread pools on the development CPU. Configurable for deployment.
    print(f"Visualiseur : http://127.0.0.1:{args.port}/tools/product-concept.html", flush=True)
    print("L'analyse se prépare en arrière-plan ; choisissez déjà votre photo.", flush=True)
    uvicorn.run("app.main:app", host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
