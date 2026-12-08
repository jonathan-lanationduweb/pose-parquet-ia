"""Configuration du service, en un seul endroit.

Tout seuil numérique du projet est déclaré ici. La raison n'est pas
l'élégance : c'est qu'aucun de ces seuils n'est universel. Une variance de
Laplacien de 120 ne veut pas dire « photo nette » dans l'absolu — elle le veut
dire pour des photos d'intérieur ramenées à 1024 px de côté, et il faudra la
réviser quand le corpus sera assez grand pour la mesurer. Un seuil éparpillé
dans le code est un seuil qu'on ne révise jamais.
"""

from enum import StrEnum
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVICE_NAME = "pose-parquet-ai"

#: Formats acceptés, tels que Pillow les nomme après décodage.
#: On se fie au contenu décodé, jamais au `Content-Type` déclaré par le client.
ALLOWED_FORMATS: frozenset[str] = frozenset({"JPEG", "PNG", "WEBP"})

#: Types MIME annoncés dans la documentation de l'API, à titre indicatif.
ALLOWED_MIME_TYPES: tuple[str, ...] = ("image/jpeg", "image/png", "image/webp")


class BlurMethod(StrEnum):
    """Mesure de netteté active. Les trois sont toujours calculées et
    renvoyées ; ce réglage ne décide que de celle qui **conclut**.

    Voir `app/services/blur_analysis.py` pour ce que chacune vaut, et
    `docs/quality-methodology.md` pour la comparaison mesurée qui a fixé le
    défaut.
    """

    LAPLACIAN_VARIANCE = "laplacian_variance"
    REBLUR_RATIO = "reblur_ratio"
    EDGE_WIDTH = "edge_width"


class AutoPresentationMode(StrEnum):
    """Gate de présentation AUTO (`PPAI_PLACEMENT_MASK_QUALITY_GATE_V1`, handoff 03, R2).

    Ne décide que si un placement déjà choisi peut être PRÉSENTÉ comme automatique ; il ne change
    jamais le H rendu. Aucun de ces modes ne mesure la qualité du masque sol (handoff 05).
    """

    #: Désactivé (défaut) : comportement du moteur V1 inchangé.
    OFF = "0"
    #: PROJECTIVE_ONLY n'est jamais présenté comme automatique.
    PROJECTIVE_NEVER_AUTO = "1"
    #: En plus : aucun chemin automatique sans jonction sol/mur observée (boundary LOW).
    STRICT = "strict"


class LensMethod(StrEnum):
    """Détecteur de distorsion actif.

    `SAGITTA_MAGNITUDE` est le détecteur du LOT 0, conservé comme candidate A
    et comme base de comparaison — pas comme solution retenue.
    """

    SAGITTA_MAGNITUDE = "sagitta_magnitude"
    RADIAL_CONSISTENCY = "radial_consistency"
    K1_FIT = "k1_fit"


class Settings(BaseSettings):
    """Réglages lus depuis l'environnement, préfixe `PPAI_`.

    Voir `.env.example` pour la liste commentée.
    """

    model_config = SettingsConfigDict(
        env_prefix="PPAI_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Service ---------------------------------------------------------
    log_level: str = "INFO"
    log_format: str = Field(default="text", pattern="^(text|json)$")
    cors_origins: str = ""
    enable_walls: bool = False  # Floor-only by default; no wall post-processing.
    public_url: str = ""  # Public origin used by QR codes opened from localhost.
    #: Sites autorisés à afficher le simulateur dans une iframe (origines https séparées par des
    #: virgules). Vide : `X-Frame-Options: DENY` partout. Voir `app/core/embed.py`.
    embed_origins: str = ""

    # --- Photos conservées avec consentement (désactivé par défaut) ---------
    #: Sans ce drapeau, aucune photo n'est jamais conservée et l'option n'apparaît pas.
    photo_storage: bool = False
    #: Dossier des photos chiffrées. Jamais sous `tools/` ni `web/` (servis en statique).
    photo_storage_dir: str = "var/photos-conservees"
    #: Clé de chiffrement (Fernet, 44 caractères). Obligatoire si `photo_storage` est vrai :
    #: `python -m scripts.photos_conservees cle` en génère une. Ne jamais la mettre dans Git.
    photo_storage_key: str = ""
    #: Suppression automatique après ce nombre de jours (1 à 365).
    photo_retention_days: int = 30
    #: Plafond du nombre de photos conservées (au-delà : refus poli, rien d'écrasé).
    photo_storage_max_items: int = 2000

    # --- Développement -----------------------------------------------------
    #: Servir AUSSI les fichiers du visualiseur, en développement seulement.
    #:
    #: Deux serveurs pour regarder une photo dans une pièce, c'est deux
    #: serveurs à démarrer, deux ports à retenir, et une politique CORS à
    #: tenir. Avec ce drapeau, FastAPI sert `tools/`, `web/` et `datasets/`
    #: en plus de son API : le visualiseur et l'analyse partagent alors la
    #: MÊME ORIGINE, et il n'y a plus de CORS du tout.
    #:
    #: **Faux par défaut, et ce défaut compte.** En production ce service est
    #: un analyseur, pas un serveur de fichiers : c'est un rôle de plus,
    #: une surface d'attaque de plus, et des fichiers privés
    #: (`datasets/private-real/`) à un chemin devinable. Le mettre à vrai est
    #: une décision de poste de travail, jamais un défaut d'image.
    dev_serve_static: bool = False
    opencv_threads: int = Field(default=1, ge=1, le=8)

    #: Joindre à l'analyse une segmentation du sol **EXPÉRIMENTALE**.
    #:
    #: Faux par défaut, et le défaut est ici une garantie de contrat : sans ce
    #: drapeau, `POST /v1/analyze-room` répond exactement ce qu'il répondait
    #: avant le LOT C.0 — `sceneData` nul, aucun champ de plus.
    #:
    #: À vrai, la réponse gagne un bloc `experimental.floor`, clairement nommé,
    #: contenant un masque encodé et le candidat qui l'a produit. Ce bloc n'est
    #: **pas** une `sceneData` : il ne déclenche aucun rendu, et le visualiseur
    #: ne pose aucun parquet dessus. Il existe pour être REGARDÉ.
    #:
    #: Le coût est réel : le modèle se charge en dizaines de secondes et une
    #: inférence prend plusieurs secondes sur processeur. Ce n'est pas un
    #: réglage de production, c'est un réglage de poste de travail.
    experimental_floor: bool = False

    #: Le candidat utilisé quand le drapeau ci-dessus est vrai. Aucun n'est
    #: « choisi » au sens du LOT C : c'est celui qu'on veut regarder.
    experimental_floor_candidate: str = "oneformer"

    #: Confiance sous laquelle la scène expérimentale n'est PAS posée
    #: automatiquement : le front montre la photo, dit que le sol est
    #: approximatif, et propose d'ajuster. Au-dessus, le parquet se pose et
    #: reste corrigible. Le chiffre n'est pas calibré sur une vérité terrain —
    #: il n'y en a pas pour cette chaîne — c'est une borne de prudence.
    experimental_floor_min_confidence: float = Field(default=0.55, ge=0.0, le=1.0)

    #: Seconde passe haute résolution sur le bord du sol, dans la passe QUALITÉ
    #: seulement (la passe rapide n'est pas ralentie). Le modèle voit la photo
    #: à 512 px et rend ses masques sur une grille quatre fois plus petite :
    #: une case couvre 12,5 px d'une photo de 1 600 px. Relancé sur des tuiles
    #: du bord à l'échelle ×2, la case tombe à 8 px (mesuré le 3 novembre 2026
    #: sur le petit bureau : erreur de bord moyenne 10,1 → 7,1 px, pieds et
    #: tuyaux détectés 70 → 84 %). Voir docs/highres-boundary-v1.md.
    highres_boundary: bool = True
    highres_boundary_scale: float = Field(default=2.0, ge=1.0, le=3.0)

    #: Séparation sol / plinthe V3 (« bande »), passe QUALITÉ seulement : ne retire
    #: la plinthe du sol que sur preuve forte (segments, marge, double bord aligné,
    #: garde-fous) ; sinon masque inchangé bit pour bit. DÉSACTIVÉE par défaut
    #: jusqu'à revue humaine. Voir docs/skirting-separation-v3.md.
    skirting_separation: bool = False
    skirting_resolution_normalized: bool = False
    skirting_review_file: str = ""
    skirting_allow_test_reviews: bool = False

    #: Renderer realism V1 : l'analyse photo ajoute `light.realismV1` (illumination,
    #: teinte locale bornée, ombres de contact) à la scène de la passe qualité.
    #: Le front ne change de rendu que si ces cartes sont présentes. OFF par défaut
    #: jusqu'à validation visuelle. Voir docs/renderer-realism-v1.md.
    renderer_realism_v1: bool = False
    #: Material Response V1 (après Realism V1) : la scène porte `light.materialResponseV1`
    #: et le front ajoute rugosité, spéculaire GGX/Fresnel, micro-normale très faible,
    #: anisotropie par lame et épaule tonale. Sans effet si les cartes Realism manquent.
    #: OFF par défaut, expérimental. Voir docs/material-response-v1.md.
    material_response_v1: bool = False
    #: Specular separation V1 : ajoute à `light.realismV1` une illumination DIFFUSE et une
    #: évidence DIRECTIONNELLE séparées (anti double comptage avec Material Response).
    #: OFF par défaut, expérimental. Voir docs/specular-separation-v1.md.
    specular_separation_v1: bool = False
    #: Material Finish V1 : le marqueur Material Response demande au front d'utiliser la finition
    #: RÉELLE du produit (catalogue finish/aspect) au lieu de SATIN. OFF par défaut.
    #: Voir docs/material-finish-v1.md.
    material_finish_v1: bool = False
    #: Material Assets V1 : le marqueur Material Response demande au front d'utiliser le descripteur
    #: d'asset matière RÉEL du produit (web/data/material-assets-v1) ; seul effet de rendu :
    #: atténuation de la micro-normale proxy si le détail source n'est pas fiable. OFF par défaut.
    #: Voir docs/material-assets-v1.md.
    material_assets_v1: bool = False
    #: Placement Engine V1 : placement PROJECTIF du sol à partir de plusieurs sources
    #: (droites, sémantique sol/mur, a priori focale, room layout optionnel). OFF : pipeline
    #: actuel strictement reproduit. ON : nouveau solveur, repli CURRENT s'il n'est pas fiable.
    #: Voir docs/placement-engine-v1.md.
    placement_engine_v1: bool = False
    #: Gate 03 (R2) : présentation AUTO, uniquement avec le moteur V1. `0` (défaut), `1` ou `strict`
    #: (voir `AutoPresentationMode`). Valeur invalide : erreur de configuration au démarrage.
    placement_mask_quality_gate_v1: AutoPresentationMode = AutoPresentationMode.OFF
    #: Fine Occlusion V1 : trimap CORE / UNKNOWN_EDGE / FLOOR et résolution locale des bords
    #: d'objets (pieds fins, contacts) côté renderer. OFF : politique Conservative inchangée.
    #: ON : la scène porte occlusionPolicy="fine-v1". Voir docs/fine-occlusion-v1.md.
    fine_occlusion_v1: bool = False
    #: Foreground Seed Recovery V1 : prolongement prudent des structures fines déjà présentes
    #: dans le seed foreground (pieds partiels). OFF : seed identique. ON : seedRecoveryPolicy="v1".
    #: Voir docs/foreground-seed-recovery-v1.md.
    foreground_seed_recovery_v1: bool = False
    #: Foreground Evidence V1 : conserve l'évidence OBJET que OneFormer produit déjà (labels top1 de
    #: tuiles fines du domaine sol) ; la photo décide de la forme ; le masque sol n'est pas touché.
    #: OFF : pipeline strictement identique. Voir docs/foreground-evidence-v1.md.
    foreground_evidence_v1: bool = False
    foreground_evidence_scale: float = Field(default=1.0, ge=0.5, le=3.0)
    #: Occlusion Halo V1 : bande source minimale autour des structures FINES (pieds) dans le
    #: renderer (Conservative et Fine). La scène porte occlusionHaloPolicy="v1". OFF : identique.
    #: Voir docs/occlusion-halo-v1.md.
    occlusion_halo_v1: bool = False
    #: Foreground Seed Decontamination V1 : bande intérieure du seed classée KEEP / UNKNOWN / FLOOR
    #: avant Fine (axe médian protégé). Scène : seedDecontaminationPolicy="v1". OFF : identique.
    #: Voir docs/seed-decontamination-v1.md.
    seed_decontamination_v1: bool = False
    #: Photo Refiner Local Envelope V1 : une 2e coupe GrabCut sans l'enveloppe convexe propose le
    #: sol ouvert absorbé par une instance fusionnée ; il n'est libéré que s'il CONTINUE le sol
    #: visible (contact + jonction sans contour photo). OFF : identique.
    photo_refiner_local_envelope_v1: bool = False
    #: Photo Refiner Junction Step V1 : avec l'enveloppe locale, une jonction n'est un contour
    #: d'objet (refus) que si les deux côtés diffèrent vraiment (marche de luminance ou de
    #: chromaticité) ; les joints de parquet le long de la jonction ne bloquent plus le sol entre
    #: les pieds d'une chaise. OFF : identique.
    photo_refiner_junction_step_v1: bool = False
    #: Enclosed Floor Release V1 : avec l'enveloppe locale, un sol ENCERCLÉ d'objets (entre un
    #: jouet, un berceau, une commode et un tapis) ne touche aucun sol visible ; il est libéré si
    #: le modèle le dit sol (≥ 85 %) et que sa couleur est celle du sol visible. OFF : identique.
    enclosed_floor_release_v1: bool = False
    #: Mislabeled Floor Release V1 : un « meuble » (jamais un tapis) qui touche le bas de la photo et
    #: dont la jonction avec le sol visible n'est pas un contour (ni arête, ni marche de luminance ou
    #: de teinte), de même couleur et texture que le sol, est rendu au sol. OFF : identique.
    mislabeled_floor_release_v1: bool = False
    #: Edge Rug Release V1 : un tapis coupé par le bas de la photo, réduit à une fine bande, reçoit
    #: le parquet (décision produit du 07/12) ; un tapis entier reste visible. OFF : identique.
    edge_rug_release_v1: bool = False
    #: Floor Speck Release V1 : petites taches restées « objet » que le modèle appelle sol et qui ont
    #: la couleur du sol voisin (bords de tapis déchiquetés) rendues au sol. OFF : identique.
    floor_speck_release_v1: bool = False
    #: Shadowed Floor Release V1 : sol que le modèle appelle sol, laissé de côté parce qu'il est dans
    #: l'ombre (sous un meuble suspendu), relié au sol visible et plus sombre que lui → sol. OFF : identique.
    shadowed_floor_release_v1: bool = False
    #: Thick Object Floor Priority V1 : là où le sol raffiné haute résolution contredit les labels
    #: objet basse résolution DANS le corps épais d'un objet (tapis, canapé, pouf), le sol gagne ;
    #: les branches fines (pieds) gardent le label objet. Supprime les liserés de vieux sol au
    #: bord des objets plats/épais. OFF : identique.
    thick_object_floor_priority_v1: bool = False
    #: Soft Object Band Release V1 (avec Thick Object Floor Priority) : la bande FINE sous l'avant
    #: d'un canapé / fauteuil / pouf / lit (sol dans l'ombre couvert par le label basse résolution)
    #: est libérée elle aussi, pas seulement le corps épais. Tapis et meubles durs : jamais. OFF : identique.
    soft_object_band_release_v1: bool = False
    #: Small Floor Proposal V1 : un sol réel mais peu visible (0,4 % à 3 % de l'image) n'est plus
    #: rejeté en `no_floor` ; il est posé en proposition à vérifier. OFF : identique.
    small_floor_proposal_v1: bool = False
    #: Floor Mask Coherence V1 : signal seul (aucun changement de masque, de H ni de gate) —
    #: part du sol vu par le modèle mais NON peint (`unpaintedSemanticFrac`, seuil gelé 0,05).
    #: Provenance `floorMaskQuality`. OFF : JSON strictement identique. Voir
    #: app/services/floor_mask_coherence.py.
    floor_mask_coherence_v1: bool = False
    #: Mask Quality Veto V1 (présentation seule, implique le signal) : un chemin AUTO à cohérence
    #: LOW devient MANUAL_RECOMMENDED (« Proposition à vérifier ») ; la passe rapide (masque non
    #: vérifié) n'est jamais présentée comme AUTO. H et status inchangés. OFF : JSON identique.
    mask_quality_veto_v1: bool = False

    #: Préchauffer le candidat expérimental au démarrage, en arrière-plan.
    #: Sans effet quand `experimental_floor` est faux. Le serveur répond
    #: pendant le chargement ; `/health` dit `experimentalFloor: loading`.
    experimental_floor_warmup: bool = True

    # --- Limites d'upload ------------------------------------------------
    #: 20 Mo, aligné sur le contrat du front (docs/future-ai-api-contract.md).
    max_upload_bytes: int = 20 * 1024 * 1024
    #: Envois de photo traités ou en attente en même temps (analyse, contraintes de pose).
    #: Au-delà : 429 immédiat, sans lire la photo (protège mémoire et disque).
    max_active_uploads: int = 4
    #: Limite d'envois par personne (adresse IP) : analyses, photos conservées, QR code…
    #: Quotas dans `app/core/rate_limit.py` ; `rate_limit_scale` les multiplie tous.
    rate_limit: bool = True
    rate_limit_scale: float = Field(default=1.0, gt=0)
    #: Derrière un proxy (tunnel Cloudflare : `cf-connecting-ip` ; nginx : `x-forwarded-for`),
    #: en-tête portant la vraie adresse du visiteur. Lu seulement si la connexion vient d'un
    #: proxy de confiance. Vide : adresse de la connexion (sans proxy).
    rate_limit_client_header: str = ""
    rate_limit_trusted_proxies: str = "127.0.0.1/32,::1/128"

    # --- HTTPS (production) ----------------------------------------------
    #: Redirige tout `http://` vers `https://` et envoie HSTS. Sans effet sur localhost/127.0.0.1
    #: et `/health`. Les proxys de confiance sont ceux de `rate_limit_trusted_proxies`.
    force_https: bool = False
    #: Durée HSTS en secondes (un an). Commencer petit (300) lors d'une première mise en ligne.
    hsts_max_age: int = Field(default=31_536_000, ge=0)
    #: Adresse officielle (ex. `www.simulateur.fr` ou `simulateur.fr`, sans https:// ni /) : la
    #: variante avec/sans `www` y est redirigée. Vide : pas de redirection d'adresse.
    canonical_host: str = ""
    #: Garde-fou anti bombe de décompression : un PNG de 40 ko peut décoder
    #: en plusieurs gigaoctets. Pillow refuse au-delà de cette limite.
    max_image_pixels: int = 50_000_000
    #: En dessous, la photo est trop petite pour qu'un relevé de géométrie
    #: ait un sens. Seule limite bloquante du LOT 0.
    min_long_side: int = 640
    #: Au-delà, l'image est un panorama ou une bande : ce n'est pas une pièce
    #: photographiée, et la perspective n'y est pas exploitable.
    max_aspect_ratio: float = 3.0

    # --- Qualité d'image -------------------------------------------------
    #: Côté long auquel l'image est ramenée avant la mesure de flou. La
    #: variance du Laplacien dépend fortement de la résolution : sans taille
    #: de travail fixe, deux tirages de la même photo donnent deux scores.
    blur_working_side: int = 1024
    #: Méthode qui conclut sur la netteté. Les trois mesures sont calculées
    #: dans tous les cas : changer ce réglage ne change pas ce qui est
    #: mesuré, seulement ce qui est déduit.
    blur_method: BlurMethod = BlurMethod.REBLUR_RATIO
    #: Candidate A — variance du Laplacien au-dessus de laquelle on classe
    #: « net ». Conservé pour pouvoir rejouer le comportement du LOT 0.
    blur_sharp_min: float = 120.0
    # Chaque candidate a DEUX bornes, pas un seuil. Entre les deux, la
    # netteté est déclarée **indéterminée** plutôt que tranchée au hasard.
    # Les bornes sont posées sur les bords des groupes réellement mesurés
    # (`python -m benchmarks.compare_candidates`), pas au milieu : un seuil
    # unique placé au centre d'une marge étroite tranche des cas que la mesure
    # ne sépare pas.
    #
    #: Candidate B (**retenue**) — rapport de reflou. Bords mesurés sur le
    #: corpus : nets <= 0,358, flous >= 0,478. Marge 0,120, séparation 0,142.
    #: Les images rééchantillonnées par une distorsion tombent dans la bande,
    #: donc en « indéterminé » plutôt qu'en « floue » — c'est exactement ce
    #: que la bande sert à éviter.
    blur_reblur_sharp_max: float = 0.3583
    blur_reblur_blurry_min: float = 0.4778
    #: Candidate C — largeur médiane de transition, ramenée à
    #: `blur_working_side`. **Écartée par la mesure** : sur le corpus complet
    #: sa marge est NÉGATIVE (−1,0 px), les deux cas de bougé aligné sur un
    #: axe tombant à 8,0 px, dans l'intervalle des images nettes. Aucune borne
    #: ne peut donc les séparer. Les valeurs ci-dessous sont celles du corpus
    #: avant ces deux cas, conservées pour rejouer la comparaison.
    blur_edge_width_sharp_max: float = 9.0
    blur_edge_width_blurry_min: float = 12.0
    #: Support minimal : part des pixels portant une transition franche en
    #: dessous de laquelle la netteté est déclarée **indéterminée**, et non
    #: « floue ». Mesuré : un mur lisse donne 0,00000, un mur avec trois
    #: arêtes 0,025, une scène architecturale 0,068. Trois ordres de grandeur
    #: séparent l'absence de support de sa présence la plus maigre.
    blur_min_strong_gradient_ratio: float = 0.005
    #: Luminance (0 → 1) sous laquelle un pixel est compté « très sombre ».
    dark_luma_max: float = 0.06
    #: Luminance au-dessus de laquelle un pixel est compté « brûlé ».
    bright_luma_min: float = 0.98
    #: Proportions au-delà desquelles on avertit.
    dark_ratio_max: float = 0.35
    bright_ratio_max: float = 0.12
    #: Bornes de la luminance moyenne acceptable.
    luma_mean_min: float = 0.12
    luma_mean_max: float = 0.85
    #: Écart-type de luminance sous lequel l'image est jugée plate.
    #: **Conservé comme mesure, plus utilisé comme critère** : l'écart-type
    #: est proportionnel à la luminance, donc une photo sombre l'a
    #: mécaniquement bas. Il confondait « sous-exposée » et « plate ».
    contrast_min: float = 0.05
    #: Contraste **relatif** (écart-type / luminance moyenne), sans dimension
    #: et donc indépendant de l'exposition. C'est lui qui décide.
    #: Mesuré : une scène texturée donne 0,34 quelle que soit son exposition
    #: (0,34 en pleine lumière, 0,35 après un gain de 0,20), une scène
    #: réellement plate 0,071. Deux groupes séparés par un facteur cinq.
    contrast_ratio_min: float = 0.10
    #: Part de pixels écrêtés au-delà de laquelle on avertit. Séparé des
    #: seuils « sombre / clair » : une photo claire se rattrape, une photo
    #: dont les hautes lumières sont écrêtées a perdu l'information.
    clipped_high_ratio_max: float = 0.02
    clipped_low_ratio_max: float = 0.05

    # --- Analyse d'objectif ----------------------------------------------
    #: Flèche d'arc, en pixels, au-delà de laquelle une distorsion est
    #: soupçonnée. Exprimée pour `lens_reference_width` ; mise à l'échelle
    #: de l'image réelle à l'usage. Ordre de grandeur relevé par le front :
    #: une arête franche donne 0,1 à 2 px sur 1600 px de large.
    lens_sagitta_suspect_px: float = 3.0
    lens_reference_width: int = 1600
    #: Écart-type d'ajustement maximal pour qu'un suivi d'arête compte.
    #: Au-delà, la parabole ne décrit pas le tracé et la flèche ne veut rien
    #: dire (voir docs/lens-distortion.md).
    lens_max_fit_rms_px: float = 2.0
    #: Nombre minimal de points d'un suivi retenu.
    lens_min_track_points: int = 40
    #: Fraction de la hauteur d'image qu'un suivi doit couvrir pour compter.
    #: « Le bombement croît comme le carré de la longueur ; sur un segment
    #: court il se noie dans le bruit. » Sans ce garde-fou, un motif répétitif
    #: — carrelage, bibliothèque, rayures — fournit des dizaines de tracés
    #: courts dont la flèche n'est que du bruit, et le verdict devient un
    #: tirage au sort. Mesuré sur le corpus synthétique : c'est ce seuil qui
    #: distingue une arête d'un accident de texture.
    lens_min_track_height_ratio: float = 0.25
    #: Nombre d'arêtes utilisables en dessous duquel le verdict reste
    #: indéterminé. Une seule arête ne prouve rien.
    lens_min_usable_edges: int = 2

    # --- Analyse d'objectif : candidates du LOT 1 ------------------------
    #: Détecteur qui conclut. Toutes les mesures sont calculées dans tous les
    #: cas — comme pour la netteté, ce réglage ne change que la déduction.
    lens_method: LensMethod = LensMethod.K1_FIT
    #: Part des arêtes retenues qui doivent bomber dans le **même sens
    #: radial** pour que la courbure soit imputable à l'objectif. Une
    #: distorsion radiale courbe toutes les droites de façon cohérente ; un
    #: carrelage ou un objet courbe donnent des signes désordonnés. C'est ce
    #: critère, et non un seuil d'amplitude, qui sépare les deux.
    lens_min_sign_agreement: float = 0.8
    #: Bornes et pas de la recherche de k1 (candidate C). L'intervalle couvre
    #: du coussinet franc au barillet d'ultra grand-angle.
    lens_k1_search_min: float = -0.45
    lens_k1_search_max: float = 0.45
    lens_k1_search_steps: int = 181
    #: |k1| estimé en dessous duquel on ne conclut pas à une distorsion. En
    #: dessous, l'effet est plus petit que le bruit de suivi d'arêtes.
    lens_k1_suspect_min: float = 0.03
    #: Part du résidu de rectitude que le meilleur k1 doit faire disparaître.
    #: Sans ce critère, la recherche renvoie toujours un k1 « optimal », y
    #: compris sur une image sans aucune distorsion.
    lens_k1_min_residual_gain: float = 0.25

    #: Réglages qui changent le **résultat** d'une analyse, par opposition à
    #: ceux qui changent son environnement (journalisation, CORS, limites de
    #: transfert). Un rapport de benchmark en embarque une copie : sans elle,
    #: deux rapports ne sont pas comparables et on ne sait pas lequel croire.
    #:
    #: La liste est explicite plutôt que déduite du modèle. C'est un peu de
    #: redondance contre un vrai risque : un réglage ajouté et oublié ici
    #: influencerait les mesures sans laisser de trace dans les rapports.
    ALGORITHM_FIELDS: tuple[str, ...] = (
        "min_long_side",
        "max_aspect_ratio",
        "blur_working_side",
        "blur_method",
        "blur_sharp_min",
        "blur_reblur_sharp_max",
        "blur_edge_width_sharp_max",
        "blur_min_strong_gradient_ratio",
        "dark_luma_max",
        "bright_luma_min",
        "dark_ratio_max",
        "bright_ratio_max",
        "luma_mean_min",
        "luma_mean_max",
        "contrast_min",
        "contrast_ratio_min",
        "blur_reblur_blurry_min",
        "blur_edge_width_blurry_min",
        "clipped_high_ratio_max",
        "clipped_low_ratio_max",
        "lens_method",
        "lens_sagitta_suspect_px",
        "lens_reference_width",
        "lens_max_fit_rms_px",
        "lens_min_track_points",
        "lens_min_track_height_ratio",
        "lens_min_usable_edges",
        "lens_min_sign_agreement",
        "lens_k1_search_min",
        "lens_k1_search_max",
        "lens_k1_search_steps",
        "lens_k1_suspect_min",
        "lens_k1_min_residual_gain",
    )

    def algorithm_config(self) -> dict[str, float | int | str]:
        """Instantané des réglages qui décident d'un résultat.

        Destiné à être écrit tel quel dans un rapport de benchmark, pour qu'une
        exécution soit rejouable des mois plus tard sans deviner quels seuils
        étaient en vigueur.
        """
        snapshot: dict[str, float | int | str] = {}
        for name in self.ALGORITHM_FIELDS:
            value = getattr(self, name)
            snapshot[name] = value.value if isinstance(value, StrEnum) else value
        return snapshot

    @property
    def cors_origin_list(self) -> list[str]:
        """Origines CORS, découpées. Vide par défaut : rien n'est ouvert."""
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Réglages du processus. Mis en cache : lus une fois, pas à chaque requête."""
    return Settings()
