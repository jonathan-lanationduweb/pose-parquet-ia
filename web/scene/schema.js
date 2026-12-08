import { installMetricProjection } from './floor-projection.js';
/**
 * Schéma d'une scène.
 *
 * Une scène, c'est tout ce qu'il faut savoir d'une photographie pour y poser
 * un parquet : où est le sol, comment il fuit vers l'horizon, ce qui doit
 * rester devant, comment la pièce est éclairée.
 *
 * Ces données arrivent aujourd'hui de deux endroits :
 *   - data/scenes/*.json  : pièces d'exemple, calibrées à la main ;
 *   - la sélection de l'utilisateur sur sa propre photo.
 *
 * Elles arriveront un jour d'un service d'analyse (voir
 * docs/future-ai-api-contract.md). Le moteur de rendu ne saura toujours pas
 * d'où elles viennent : c'est tout l'intérêt de normaliser ici, une fois.
 *
 * Toutes les coordonnées sont normalisées (0 → 1 sur l'image), jamais en
 * pixels. Les valeurs légèrement hors bornes sont volontaires : un plan de
 * sol se prolonge très souvent au-delà du cadre.
 */

export const SCHEMA = 'pose-parquet/scene@1';

const clone = (points) => points.map((p) => ({ x: p.x, y: p.y }));
const num = (value, fallback) => (Number.isFinite(value) ? value : fallback);

/**
 * Une zone de sol : un plan de perspective et un contour.
 *
 * Le plan et le contour sont deux choses différentes, et c'est ce qui permet
 * de traiter proprement une pièce vue à travers une ouverture :
 *   - `plane.quad` est un repère. Il donne la fuite et l'échelle, et peut
 *     déborder très largement de ce qui est visible ;
 *   - `mask` est la surface réellement peinte, aussi découpée qu'il faut.
 *
 * `surfaceId` est la clé de la continuité : deux zones qui la partagent sont
 * le même sol, donc le même matériau. `plane.origin`, en mètres dans le repère
 * du sol, décale la trame — c'est ce qui aligne les lames de part et d'autre
 * d'une porte.
 */
function normalizeZone(raw, index, planes) {
  // Un plan peut être partagé : deux pièces en enfilade sur la même dalle
  // sont un seul plan de sol vu à travers une ouverture. Le déclarer une fois
  // et le référencer garantit une continuité exacte, là où deux plans
  // calibrés séparément laisseraient un décalage au raccord.
  const plane = (raw.planeRef && planes[raw.planeRef]) || raw.plane || {};
  if (raw.planeRef && !planes[raw.planeRef]) {
    throw new Error(`Zone « ${raw.id || index} » : plan « ${raw.planeRef} » introuvable`);
  }
  const mask = raw.mask || {};
  const quad = Array.isArray(plane.quad) ? plane.quad : raw.quad;
  if (!Array.isArray(quad) || quad.length !== 4) {
    throw new Error(`Zone « ${raw.id || index} » : plane.quad doit compter 4 points`);
  }
  const polygon = Array.isArray(mask.polygon) ? mask.polygon : raw.mask;

  return {
    id: raw.id || `zone-${index + 1}`,
    label: raw.label || `Zone ${index + 1}`,
    surfaceId: raw.surfaceId || 'sol',
    planeRef: raw.planeRef || null,
    order: num(raw.order, index),
    confidence: Number.isFinite(raw.confidence) ? raw.confidence : null,
    plane: {
      quad: clone(quad),
      meters: {
        width: num(plane.meters && plane.meters.width, 4.2),
        depth: num(plane.meters && plane.meters.depth, 4),
      },
      // Décalage de la trame, en mètres de sol. Sert à prolonger un parquet
      // d'une zone à l'autre sans que le raccord se voie.
      origin: {
        u: num(plane.origin && plane.origin.u, 0),
        v: num(plane.origin && plane.origin.v, 0),
      },
      rotationDeg: num(plane.rotationDeg, 0),
    },
    mask: {
      polygon: Array.isArray(polygon) && polygon.length >= 3 ? clone(polygon) : clone(quad),
      holes: Array.isArray(mask.holes) ? mask.holes.filter((h) => Array.isArray(h) && h.length >= 3).map(clone) : [],
    },
    // Le contour édité par l'utilisateur, quand il en a tracé un : il prend le
    // pas sur `mask.polygon` sans l'écraser, donc « revenir au contour
    // d'origine » reste possible.
    runtimeMask: null,
  };
}

/**
 * Un objet qui doit rester devant le parquet.
 *
 * Ce n'est volontairement pas un trou de masque : un occulteur vaut pour
 * toutes les zones et survit à une correction du contour. Le rendu y restaure
 * les pixels de la photo — un canapé n'est donc jamais repeint, quelle que
 * soit la zone sur laquelle il se trouve.
 */
function normalizeOccluder(raw, index) {
  if (!Array.isArray(raw.polygon) || raw.polygon.length < 3) return null;
  return {
    id: raw.id || `occ-${index + 1}`,
    label: raw.label || 'Objet',
    kind: raw.kind || 'furniture',
    // Explicit editorial/source trace, never inferred from a model confidence.
    contourPolicy: raw.contourPolicy === 'source-traced' ? 'source-traced' : 'automatic',
    confidence: Number.isFinite(raw.confidence)?Math.max(0,Math.min(1,raw.confidence)):null,
    polygon: clone(raw.polygon),
    holes: (Array.isArray(raw.holes) ? raw.holes : []).filter(h => Array.isArray(h) && h.length >= 3).map(clone),
    contact: Array.isArray(raw.contact) ? clone(raw.contact) : null,
    depth: num(raw.depth, 0.5),
    castsShadow: raw.castsShadow !== false,
    feather: num(raw.feather, 0.0015),
  };
}

/**
 * Normalise une scène, d'où qu'elle vienne.
 * Lève si la scène est inutilisable : mieux vaut un message qu'un rendu faux.
 * @returns {object} SceneData
 */
export function normalizeScene(raw) {
  if (!raw || typeof raw !== 'object') throw new Error('Scène vide');
  if (raw.schema && raw.schema.split('@')[0] !== SCHEMA.split('@')[0]) {
    throw new Error(`Schéma de scène inconnu : ${raw.schema}`);
  }

  const image = raw.image || {};
  const planes = raw.planes || {};
  const zones = (Array.isArray(raw.floorZones) ? raw.floorZones : [])
    .map((zone, index) => normalizeZone(zone, index, planes))
    .sort((a, b) => a.order - b.order);
  if (!zones.length) throw new Error('Une scène doit compter au moins une zone de sol');

  // Les surfaces sont déduites des zones si elles ne sont pas déclarées : une
  // scène minimale (photo importée) n'a pas à les écrire.
  const declared = new Map((raw.surfaces || []).map((s) => [s.id, s]));
  const surfaces = [...new Set(zones.map((z) => z.surfaceId))].map((id) => ({
    id,
    label: (declared.get(id) || {}).label || 'Sol',
    continuous: (declared.get(id) || {}).continuous !== false,
  }));

  const light = raw.light || {};

  return installMetricProjection({
    schema: SCHEMA,
    id: raw.id || raw.sceneId || 'scene',
    label: raw.label || 'Ma pièce',
    source: raw.source || 'manual', // manual | precalibrated | ai
    confidence: Number.isFinite(raw.confidence) ? raw.confidence : null,

    image: {
      file: image.file || null,
      width: num(image.width, 0),
      height: num(image.height, 0),
      alt: image.alt || '',
      credit: image.credit || null,
    },

    camera: {
      principalPointSource: raw.camera?.principalPointSource || null,
      scaleReference: raw.camera?.scaleReference ? {...raw.camera.scaleReference} : null,
      focalPx: num(raw.camera && raw.camera.focalPx, null),
      principalPoint: raw.camera?.principalPoint ? {...raw.camera.principalPoint} : null,
      horizon: num(raw.camera && raw.camera.horizon, null),
      vanishingPoints: Array.isArray(raw.camera && raw.camera.vanishingPoints)
        ? raw.camera.vanishingPoints.map(p=>({...p}))
        : [],
      fovDeg: num(raw.camera && raw.camera.fovDeg, null),
      tiltDeg: num(raw.camera && raw.camera.tiltDeg, null),
      heightM: num(raw.camera && raw.camera.heightM, null),
    },

    surfaces,
    floorZones: zones,
    occluders: (Array.isArray(raw.occluders) ? raw.occluders : []).map(normalizeOccluder).filter(Boolean),

    /**
     * Profondeur. `plane` = calculée depuis le plan du sol, ce qui est exact
     * pour les pixels de sol et suffit à faire varier la netteté et l'échelle
     * avec l'éloignement. Une carte d'image (`kind: 'image'`) viendra plus
     * tard décrire aussi ce qui n'est pas le sol, pour trier les occlusions.
     */
    depth: {
      kind: (raw.depth && raw.depth.kind) || (raw.depthMap ? 'image' : 'plane'),
      file: (raw.depth && raw.depth.file) || (raw.depthMap && raw.depthMap.file) || null,
      near: num(raw.depth && raw.depth.near, null),
      far: num(raw.depth && raw.depth.far, null),
    },

    /**
     * Éclairement. `photo-luma` : on relit la lumière dans la photo elle-même.
     * `blurRadius`, en fraction de la largeur d'image, sépare l'éclairement du
     * détail — c'est ce qui empêche les lames de l'ancien sol de réapparaître
     * en fantôme sous le nouveau parquet.
     */
    light: {
      kind: light.kind || 'photo-luma',
      strength: num(light.strength, 1),
      blurRadius: num(light.blurRadius, 0.035),
      // Lumière d'ambiance : la part de l'éclairement qui ne vient pas
      // directement de la fenêtre mais du rebond sur les murs et le plafond.
      //
      // Sans elle, le gain appliqué au bois descend aussi bas que la photo,
      // et un parquet foncé dans une zone peu éclairée s'effondre vers le
      // noir : on ne lit plus un sol sombre, on lit un trou. Aucune pièce
      // réelle ne se comporte comme ça — un sol foncé reçoit toujours de la
      // lumière indirecte, et c'est elle qui le rattache à la pièce.
      //
      // Le gain devient `ambient + (1 - ambient) · gain` : les ombres se
      // relèvent, les tons moyens et les hautes lumières ne bougent pas.
      ambient: num(light.ambient, 0.22),
      // Part de la **couleur** de la lumière reportée sur le parquet, en plus
      // de son intensité. 0 : éclairement en niveaux de gris, le bois garde
      // une teinte neutre au milieu d'une pièce dorée — et ça se voit.
      // 1 : le bois prend toute la dominante de la photo, y compris ses
      // défauts de balance des blancs. La moitié tient le juste milieu.
      tint: num(light.tint, 0.5),
      // Assombrissement au pied des murs et des meubles.
      contact: num(light.contact, 0.35),

      /* --- Corrections mesurees du 29 septembre 2026 ---------------------
       *
       * Quatre reglages ajoutes apres mesure du rendu contre la photo, sur
       * le masque des pixels reellement repeints. Ce qui etait mesure, sur
       * le sejour puis la chambre :
       *
       *   luminance moyenne   131,6 -> 192,4   (+46 %)
       *   ombres (p5)          84,9 -> 144,6   (+70 %)
       *   contraste relatif    0,287 -> 0,166  (-42 %)
       *   micro-contraste rel. 0,091 -> 0,040  (-56 %)
       *   saturation           0,625 -> 0,250  (-60 %)
       *
       * Un sol plus clair que la piece, sans ombres, sans veinage et sans
       * couleur : c'est la definition de « pose par-dessus ». Chacun de ces
       * quatre reglages repond a une de ces lignes, et une seule.
       */

      /**
       * `exposure` — ancrage sur la lumiere de la piece.
       *
       * L'eclairement est un RAPPORT a la moyenne du sol d'origine : le gain
       * vaut donc 1 en moyenne, et le parquet rendu atterrit exactement a la
       * clarte de sa propre matiere, quelle que soit la piece. Un chene clair
       * rendait aussi lumineux dans un couloir sombre que dans une baie plein
       * sud — et c'est le signal le plus fort du collage.
       *
       * Ce reglage ramene la moyenne rendue vers le niveau reel du sol
       * photographie. A 0 le comportement d'avant ; a 1 le parquet prend
       * exactement l'exposition de l'ancien sol, ce qui serait faux dans
       * l'autre sens (un chene clair deviendrait aussi sombre que le carrelage
       * qu'il remplace). Le defaut est une part, pas un remplacement.
       */
      exposure: num(light.exposure, 0.55),

      /**
       * `gamma` — compression de l'eclairement, 1 = aucune.
       *
       * Valait 0,88 en dur dans les deux moteurs : une racine appliquee au
       * gain, qui remonte toutes les ombres et rabaisse toutes les lumieres.
       * Personne ne l'avait choisie pour une raison ecrite. A 1, l'eclairement
       * mesure sur la photo est reporte tel quel.
       */
      gamma: num(light.gamma, 1),

      /**
       * `micro` — relance du micro-contraste de la matiere.
       *
       * Le veinage perd plus de la moitie de son energie entre la tuile et
       * l'image finale. Une part est physique et se garde : le filtrage
       * anisotrope efface le detail au fond de la piece, et c'est ce qui doit
       * arriver. Le reste vient du gain multiplicatif, qui comprime l'ecart au
       * niveau moyen. On amplifie donc l'ecart de l'albedo a sa propre moyenne,
       * proportionnellement par canal — la teinte ne bouge pas, seul le relief
       * de la matiere revient.
       */
      micro: num(light.micro, 0.55),

      /**
       * `saturation` — saturation finale.
       *
       * Multiplier un albedo par un gain lumineux desature : chaque canal se
       * rapproche du plafond a des vitesses differentes. Ajoute au reflet, qui
       * tirait 55 % vers un gris clair, le bois virait au delave. Le reflet
       * tire maintenant a 30 %, et ce reglage rend la couleur perdue.
       */
      saturation: num(light.saturation, 1.12),

      /**
       * `shadowFloor` — plancher du gain dans les ombres.
       *
       * Valait 0,42 en dur. Un sol ne descend jamais sous 42 % de sa clarte
       * moyenne dans une piece ou un meuble projette une ombre franche : la
       * borne effacait les ombres portees avant meme le reste de la chaine.
       */
      shadowFloor: num(light.shadowFloor, 0.32),

      /**
       * `repeatVar` — rupture de la periodicite de la tuile.
       *
       * La tuile couvre 4,80 m ; une piece en fait six ou huit, et l'oeil
       * retrouve le meme noeud au meme endroit une tuile plus loin. Pour la
       * pose droite, le decalage par rangee (`uJitter`) suffisait. Pour le
       * point de Hongrie et le baton rompu, qui traversent les rangees, non.
       * Chaque repetition de tuile recoit donc une exposition propre, tiree
       * de son indice : ±5 % par defaut. Le motif ne bouge pas, les joints
       * non plus — seule la lumiere apparente d'un lot a l'autre change, ce
       * qui est exactement ce qu'on voit sur un vrai parquet pose en
       * plusieurs paquets.
       */
      repeatVar: num(light.repeatVar, 0.05),

      /**
       * `contactShadow` — dose des ombres de contact lues dans la photo.
       *
       * LOT PHOTO.2. L'eclairement basse frequence (flou de 3,5 a 4,5 % de la
       * largeur) efface tout ce qui fait moins de soixante pixels : l'ombre
       * sous une chaise, le pied d'un radiateur, la ligne sombre au bas d'un
       * mur. Sans elles, le meuble flotte au-dessus du nouveau sol. Le residu
       * sombre de la photo, seuille et ouvert pour en retirer joints et veines
       * (voir shading.js), est reapplique a cette dose : 0,6 assombrit une
       * ombre franche de 60 % au plus, soit un peu moins que dans la photo —
       * un nouveau parquet plus clair renvoie plus de lumiere dans l'ombre.
       */
      contactShadow: num(light.contactShadow, 0.6),

      /**
       * `highlight` — dose de la lumière haute fréquence relue dans la photo
       * (taches de soleil, reflets de fenêtre). LOT PHOTO.3. Le gain local
       * devient `1 + highlight · résidu` : à 1,2, un reflet franc de la photo
       * éclaircit le parquet de 60 à 90 %, ce qui retrouve la STRUCTURE
       * lumineuse sans recopier la valeur — le genou des hautes lumières fait
       * le reste.
       */
      highlight: num(light.highlight, 1.2),

      /**
       * `midLight` — dose de la lumière à échelle moyenne (LOT PHOTO.4) : les
       * bandes de soleil plus larges qu'une lame, que la carte basse
       * fréquence étale et que la couche de hautes lumières, faute d'excès
       * local, ne voyait pas. `lightMax` borne l'éclaircissement total des
       * deux couches : au-delà, le bois devenait une tache blanche.
       */
      midLight: num(light.midLight, 1.2),
      lightMax: num(light.lightMax, 1.4),
      lightLayer: light.lightLayer || null,
      // Renderer realism V1 maps (analysis flag PPAI_RENDERER_REALISM_V1). Absent = historical path.
      realismV1: light.realismV1 || null,
      // Material Response V1 marker (analysis flag PPAI_MATERIAL_RESPONSE_V1). Absent = Realism V1 only.
      materialResponseV1: light.materialResponseV1 || null,
    },

    warnings: Array.isArray(raw.warnings) ? raw.warnings.slice() : [],
    // Placement Engine V1 (analysis flag PPAI_PLACEMENT_ENGINE_V1): normalised FloorPlacement.
    // Absent = current behaviour. The renderer never knows which model produced it.
    floorPlacement: raw.floorPlacement || null,
    occlusionPolicy: raw.occlusionPolicy || null,
    seedRecoveryPolicy: raw.seedRecoveryPolicy || null,
    occlusionHaloPolicy: raw.occlusionHaloPolicy || null,
    seedDecontaminationPolicy: raw.seedDecontaminationPolicy || null,
  });
}

/**
 * Contrôle d'une scène AVANT de la donner au moteur — MISSION STABILISATION.
 *
 * `normalizeScene` remplace silencieusement ce qui manque par des défauts : il
 * est fait pour accepter. Ce contrôle est fait pour REFUSER une scène que le
 * moteur rendrait fausse — un NaN, un plan dégénéré, une zone vide — avant
 * qu'elle ne devienne un parquet sur la photo de quelqu'un.
 *
 * @returns {string[]} les problèmes trouvés, vide si la scène est rendable
 */
export function validerScene(raw) {
  const pb = [];
  const fini = (v) => typeof v === 'number' && Number.isFinite(v);
  const point = (p) => p && fini(p.x) && fini(p.y);
  if (!raw || typeof raw !== 'object') return ['scene_absente'];
  const zones = Array.isArray(raw.floorZones) ? raw.floorZones : [];
  if (!zones.length) pb.push('aucune_zone');
  const planes = raw.planes || {};
  zones.forEach((z, i) => {
    const plan = (z.planeRef && planes[z.planeRef]) || z.plane;
    const quad = plan && plan.quad;
    if (!Array.isArray(quad) || quad.length !== 4 || !quad.every(point)) { pb.push(`zone${i}_plan_invalide`); return; }
    const m = plan.meters || {};
    if (!(fini(m.width) && m.width > 0 && fini(m.depth) && m.depth > 0)) pb.push(`zone${i}_dimensions`);
    // Aire signée du quadrilatère : nulle = plan dégénéré, homographie impossible.
    let aire = 0;
    for (let k = 0; k < 4; k += 1) {
      const a = quad[k]; const b = quad[(k + 1) % 4];
      aire += a.x * b.y - b.x * a.y;
    }
    if (!(Math.abs(aire / 2) > 1e-4)) pb.push(`zone${i}_plan_degenere`);
    const poly = z.mask && z.mask.polygon;
    if (!Array.isArray(poly) || poly.length < 3 || !poly.every(point)) pb.push(`zone${i}_contour_invalide`);
    else if (poly.some((p) => p.x < -0.05 || p.x > 1.05 || p.y < -0.05 || p.y > 1.05)) pb.push(`zone${i}_hors_image`);
    const trous = (z.mask && z.mask.holes) || [];
    if (!trous.every((t) => Array.isArray(t) && t.every(point))) pb.push(`zone${i}_trous_invalides`);
  });
  const h = raw.camera && raw.camera.horizon;
  if (h !== null && h !== undefined && !fini(h)) pb.push('horizon_invalide');
  return pb;
}

/** Quadrilatère de départ pour une photo dont on ne sait rien. */
export const DEFAULT_QUAD = [
  { x: 0.18, y: 0.62 },
  { x: 0.82, y: 0.62 },
  { x: 1.02, y: 1.0 },
  { x: -0.02, y: 1.0 },
];

/**
 * Scène minimale : une photo, une zone, un plan approximatif.
 * C'est le point de départ de la correction manuelle — et exactement ce qu'un
 * service d'analyse renverra en mieux.
 */
export function createBlankScene({ width, height, quad = DEFAULT_QUAD, meters, label = 'Ma pièce' } = {}) {
  return normalizeScene({
    id: `upload-${Date.now().toString(36)}`,
    label,
    source: 'manual',
    image: { width, height, alt: 'Votre pièce' },
    floorZones: [
      {
        id: 'zone-1',
        label: 'Sol',
        surfaceId: 'sol',
        plane: { quad, meters: meters || { width: 4.2, depth: 4 } },
        mask: { polygon: quad },
      },
    ],
  });
}

/**
 * Ajoute une zone de sol à une scène existante.
 *
 * Sert quand l'utilisateur déclare un second sol sur sa photo — une pièce
 * aperçue derrière une porte, un couloir. Par défaut la nouvelle zone rejoint
 * la **même surface** que la première : c'est le cas courant, un seul parquet
 * pour tout l'étage, et cela évite de demander à l'utilisateur de comprendre la
 * notion de surface pour obtenir le résultat attendu.
 *
 * @returns {object} la zone créée, déjà présente dans scene.floorZones
 */
export function addZone(scene, { label, quad, surfaceId, meters } = {}) {
  const index = scene.floorZones.length;
  const zone = normalizeZone(
    {
      id: `zone-${index + 1}-${Date.now().toString(36)}`,
      label: label || `Sol ${index + 1}`,
      surfaceId: surfaceId || scene.surfaces[0].id,
      order: index,
      plane: {
        quad: quad || DEFAULT_QUAD,
        meters: meters || scene.floorZones[0].plane.meters,
      },
      mask: { polygon: quad || DEFAULT_QUAD },
    },
    index,
    {}
  );
  scene.floorZones.push(zone);
  return zone;
}

/** Retire une zone. La scène doit toujours en garder au moins une. */
export function removeZone(scene, zoneId) {
  if (scene.floorZones.length <= 1) return false;
  const index = scene.floorZones.findIndex((zone) => zone.id === zoneId);
  if (index < 0) return false;
  scene.floorZones.splice(index, 1);
  scene.floorZones.forEach((zone, i) => {
    zone.order = i;
  });
  return true;
}

/** Zones d'une même surface, de la plus lointaine à la plus proche. */
export const zonesOfSurface = (scene, surfaceId) =>
  scene.floorZones.filter((zone) => zone.surfaceId === surfaceId);

/** Contour effectivement peint pour une zone (édition de l'utilisateur incluse). */
export const zonePolygon = (zone) => zone.runtimeMask || zone.mask.polygon;
