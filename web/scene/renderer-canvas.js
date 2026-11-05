import { buildContactMaps, sampleLight } from './contact-compositor.js';
const DIAGNOSTIC_RENDER = typeof location!=='undefined' && new URLSearchParams(location.search).get('dev')==='1';
import { metricJointShade, physicalPattern, patternUV, patternCellMeters } from './world-pattern.js';
/**
 * Moteur de rendu — Canvas 2D et tableaux typés.
 *
 * Chaîne, pour chaque pixel de sol :
 *
 *   photo d'origine
 *     → quelle zone possède ce pixel  (carte d'étiquettes)
 *     → coordonnées dans le plan du sol, en mètres  (homographie de la zone)
 *     → échantillon d'albedo, filtré selon l'étirement de la perspective
 *     → relief : les joints et les chanfreins accrochent la lumière
 *     → éclairement basse fréquence de la photo
 *     → reflet, seulement pour les finitions brillantes
 *     → occlusions : la photo reprend la main devant les objets
 *
 * Deux choses distinguent ce moteur d'une texture posée sur un quadrilatère :
 *
 * 1. le motif est calculé **dans le plan du sol**, en mètres, puis projeté.
 *    Une lame de 14 cm mesure 14 cm au premier plan comme au fond, donc elle
 *    rétrécit et converge d'elle-même. C'est vrai aussi du Point de Hongrie :
 *    ses chevrons appartiennent au sol, ils ne sont pas plaqués sur l'image.
 *
 * 2. plusieurs zones cohabitent, chacune avec son plan. La pièce du fond,
 *    derrière une ouverture, reçoit le même bois avec sa propre fuite.
 *
 * Ce moteur reste la référence de qualité et le recours quand WebGL n'est pas
 * disponible ; voir docs/renderer-canvas-vs-webgl.md.
 */
import { zoneTransform, lightDirection, tileLight } from './geometry.js';
import { TILE, TILE_METERS, patternProfile, motifPeriode, apparenceBaton } from './texture.js';

/* Même bruit continu que le shader (cf. `bruitSol` dans renderer-gl.js). */
const fract = (v) => v - Math.floor(v);
function hacheSol(x, y) {
  const t = x * 0.7548776662 + y * 0.569840291;
  return fract(t * t * 0.6180339887 + t);
}
function bruitSol(px, py) {
  const ix = Math.floor(px);
  const iy = Math.floor(py);
  const fx = px - ix;
  const fy = py - iy;
  const sx = fx * fx * (3 - 2 * fx);
  const sy = fy * fy * (3 - 2 * fy);
  const a = hacheSol(ix, iy);
  const b = hacheSol(ix + 1, iy);
  const c = hacheSol(ix, iy + 1);
  const d = hacheSol(ix + 1, iy + 1);
  return (a + (b - a) * sx) + ((c + (d - c) * sx) - (a + (b - a) * sx)) * sy;
}
import { albedoMeanLuma, exposureScale } from './shading.js';

const clamp = (v, min, max) => (v < min ? min : v > max ? max : v);
const clampByte = (v) => (v < 0 ? 0 : v > 255 ? 255 : v);

/** Compression des hautes lumières, identique à celle du shader WebGL. */
export function softenGain(v, mean = 0.5) {
  const headroom = Math.min(0.55, Math.max(0.08, 0.86 / Math.max(mean, 0.05) - 1));
  return v <= 1 ? v : 1 + headroom * (v - 1) / (headroom + v - 1);
}
const KNEE = 0.86 * 255;
export function knee(v) {
  if (v <= KNEE) return v < 0 ? 0 : v;
  const over = (v - KNEE) / 255;
  return Math.min(255, KNEE + (0.14 * over / (0.14 + over)) * 255);
}

/** Échantillon bilinéaire répétable dans une carte carrée. */
function sampleTile(mip, sx, sy, out) {
  const size = mip.size;
  let x = sx - Math.floor(sx / size) * size;
  let y = sy - Math.floor(sy / size) * size;
  const x0 = x | 0;
  const y0 = y | 0;
  const x1 = x0 + 1 >= size ? 0 : x0 + 1;
  const y1 = y0 + 1 >= size ? 0 : y0 + 1;
  const tx = x - x0;
  const ty = y - y0;
  const w00 = (1 - tx) * (1 - ty);
  const w10 = tx * (1 - ty);
  const w01 = (1 - tx) * ty;
  const w11 = tx * ty;
  const data = mip.data;
  const i00 = (y0 * size + x0) * 4;
  const i10 = (y0 * size + x1) * 4;
  const i01 = (y1 * size + x0) * 4;
  const i11 = (y1 * size + x1) * 4;
  out[0] = data[i00] * w00 + data[i10] * w10 + data[i01] * w01 + data[i11] * w11;
  out[1] = data[i00 + 1] * w00 + data[i10 + 1] * w10 + data[i01 + 1] * w01 + data[i11 + 1] * w11;
  out[2] = data[i00 + 2] * w00 + data[i10 + 2] * w10 + data[i01 + 2] * w01 + data[i11 + 2] * w11;
  return out;
}

export function createCanvasRenderer() {
  const albedo = new Float32Array(3);
  const relief = new Float32Array(3);
  const acc = new Float32Array(3);
  const accR = new Float32Array(3);
  const lit = new Float32Array(4);

  return {
    backend: 'canvas',

    /**
     * @param {object} o
     * @param {ImageData} o.source        photo d'origine
     * @param {ImageData} o.target        tampon de sortie, réutilisé
     * @param {object} o.scene            SceneData
     * @param {object} o.masks            createSceneMasks()
     * @param {object} o.shading          buildShadingMap()
     * @param {Float32Array|null} o.gloss  buildResidualMaps().gloss, reflets
     * @param {Float32Array|null} o.shadow buildResidualMaps().shadow, ombres de contact
     * @param {Map} o.surfaces            surfaceId → { material, maps, config }
     * @param {number} [o.step]           1 = pleine résolution, 2 = allégé
     */
    paint({ source, target, scene, masks, shading,sourceSize=null, lightLayer=null, gloss, shadow, light: lumiere, mid, surfaces, step = 1 }) {
      const width = source.width;
      const height = source.height;
      const src = source.data;
      const out = target.data;
      out.set(src);

      const labels = masks.labels;
      const occlusion = masks.occlusion;
      const light = scene.light;
      const coverage=masks.coverage;
      const contactMaps=buildContactMaps(masks,width,height,sourceSize);
      const dir = lightDirection(shading);
      const px = Math.max(1, Math.round(step));

      scene.floorZones.forEach((zone, index) => {
        const surface = surfaces.get(zone.surfaceId);
        if (!surface) return;
        const box = masks.box(zone.id);
        if (!box) return;
        const transform = zoneTransform(zone, width, height);
        if (!transform) return;

        const label = index + 1;
        const { M, jac } = transform;
        const [a, b, c, d, e, f, g, h, i2] = M;
        const meters = zone.plane.meters;
        const origin = zone.plane.origin;
        const maps = surface.maps;
        const config = surface.config;
        const ignoreForeground = DIAGNOSTIC_RENDER && config.diagnosticForegroundOff;
        const surf = maps.surface;

        // Rotation du motif : orientation choisie par l'utilisateur, plus la
        // rotation propre de la zone (une pièce en enfilade peut être de biais).
        const angle = ((config.angle || 0) + zone.plane.rotationDeg) * (Math.PI / 180);
        const cos = Math.cos(angle);
        const sin = Math.sin(angle);
        const physical = zone.plane.projection ? physicalPattern(surface.material, config) : null;
        const physicalUV = new Float64Array(2);
        const physicalCell = {};
        const jointWidth = config.jointWidth ?? surface.material.jointWidthM ?? .0005;
        const scaleMotif = config.scale || 1;
        const perMeter = TILE / (TILE_METERS * scaleMotif);
        const maxLevel = maps.albedo.length - 1;

        // Direction de la lumière ramenée dans le repère de la tuile : le
        // relief est éclairé du bon côté même quand la zone est vue de biais.
        const { u: lightU, v: lightV } = tileLight(jac, dir, angle);

        // Rupture de périodicité : réservée à la pose droite, dont les rangées
        // de lames sont indépendantes. Un chevron traverse les rangées.
        const profil = patternProfile(surface.material, config.pattern, config.width || null, config.plankLength || null);
        const rangees = config.pattern === 'lames' ? Math.max(1, Math.round(TILE_METERS / profil.width)) : 0;
        const hauteurRangee = rangees ? TILE / rangees : 0;
        const decalageRangee = rangees
          ? (ty) => {
              const r = Math.floor(ty / hauteurRangee);
              return (((r * 0.6180339887) % 1) + 1) % 1 * TILE;
            }
          : () => 0;

        const reliefGain = surf.relief * 0.9;
        // Memes doses que le shader : un quart de l'eclat pour une finition
        // mate, presque tout pour un verni.
        const glossGain = gloss ? surf.clearcoat * 0.9 : 0;
        const shadowGain = shadow ? light.contactShadow : 0;
        const highlightGain = lumiere ? light.highlight : 0;
        const midGain = mid ? light.midLight : 0;
        const motif = motifPeriode(surface.material, config.pattern, config.width || null, config.plankLength || null);
        const periode = motif && motif.type !== 'baton' ? motif : null;
        const baton = motif && motif.type === 'baton' ? motif : null;
        const strength = light.strength;
        const ambient = light.ambient;
        const tint = light.tint;
        // Dominante globale de la lumiere, dosee par `tint` : cf. uLightTint.
        const teinte = (shading && shading.lightTint) || [1, 1, 1];
        const tintR = 1 + (teinte[0] - 1) * tint;
        const tintG = 1 + (teinte[1] - 1) * tint;
        const tintB = 1 + (teinte[2] - 1) * tint;
        // Les memes six reglages que le shader, lus une fois par zone. Les
        // deux moteurs doivent rendre la meme image : toute valeur qui diverge
        // ici est une divergence visible.
        const gamma = light.gamma;
        const micro = light.micro;
        const saturation = light.saturation;
        const shadowFloor = light.shadowFloor;
        const repeatVar = light.repeatVar;
        const albedoMean = (DIAGNOSTIC_RENDER && config.diagnosticNeutral ? .55 : albedoMeanLuma(maps)) * 255;
        const exposure = shading
          ? exposureScale(shading, albedoMean / 255, light.exposure)
          : 1;

        for (let y = box.y0; y < box.y1; y += px) {
          const py = y + 0.5;
          const startX = box.x0 + 0.5;
          let nx = a * startX + b * py + c;
          let ny = d * startX + e * py + f;
          let nw = g * startX + h * py + i2;
          const ax = a * px;
          const dxs = d * px;
          const gxs = g * px;

          for (let x = box.x0; x < box.x1; x += px, nx += ax, ny += dxs, nw += gxs) {
            const index0 = y * width + x;
            if (labels[index0] !== label || nw === 0) continue;
            let cover = coverage[index0] / 255;
            if (occlusion && !ignoreForeground) cover *= 1 - occlusion[index0] / 255;
            if (cover <= 0.004) continue;

            const invW = 1 / nw;
            const u = nx * invW;
            const v = ny * invW;

            // Dérivées de la projection : de combien le sol défile quand on
            // avance d'un pixel. C'est la mesure de l'étirement, donc du
            // filtrage nécessaire.
            const invW2 = invW * invW;
            const dudx = (a * nw - g * nx) * invW2 * meters.width;
            const dvdx = (d * nw - g * ny) * invW2 * meters.depth;
            const dudy = (b * nw - h * nx) * invW2 * meters.width;
            const dvdy = (e * nw - h * ny) * invW2 * meters.depth;

            // Coordonnées dans le plan du sol, en mètres, motif compris.
            const fu = u * meters.width + origin.u + (config.patternOffset?.u || 0);
            const fv = v * meters.depth + origin.v + (config.patternOffset?.v || 0);
            let txBrut = (fu * cos - fv * sin) * perMeter;
            let ty = (fu * sin + fv * cos) * perMeter;
            if (physical) { patternUV(txBrut/TILE,ty/TILE,physical,physicalUV);txBrut=physicalUV[0]*TILE;ty=physicalUV[1]*TILE; }
            // Phase propre a chaque colonne de chevrons : cf. `uChevron`.
            if (periode) {
              const colonne = Math.floor(txBrut / (periode.colonne * TILE));
              ty += Math.floor(fract(colonne * 0.6180339887) * periode.rangs) * periode.pas * TILE;
            }
            // Rupture de périodicité, rangée par rangée : même formule que le
            // shader, voir 'uJitter' dans renderer-gl.js. Le décalage est
            // calculé une fois pour le pixel, avant l'étalement anisotrope,
            // pour que tous ses échantillons restent dans la même rangée.
            let tx = txBrut + (physical ? 0 : decalageRangee(ty));
            // Baton rompu : apparence propre a chaque lame (cf. `uBaton`).
            let varExpo = 1;
            let varChaleur = 0;
            if (baton) {
              const a = apparenceBaton(txBrut / TILE, ty / TILE, baton);
              tx += a.du * TILE;
              ty += a.dv * TILE;
              varExpo = a.expo;
              varChaleur = a.chaleur;
            }
            // Variation d'exposition par repetition de tuile : cf. uRepeatVar
            // dans renderer-gl.js, meme recurrence, memes constantes.
            // Variation lente et CONTINUE, en metres de sol : cf. `bruitSol`.
            const expoRep = 1 + repeatVar * (bruitSol(fu / 1.6, fv / 1.6) - 0.5) * 2;

            // Empreinte du pixel dans la tuile : deux axes, souvent très
            // inégaux en perspective rasante. Filtrer sur le plus grand rend
            // le fond flou ; filtrer sur le plus petit le rend bruité. On
            // choisit le petit et on étale plusieurs échantillons le long du
            // grand — c'est ce que fait un filtrage anisotrope.
            const ex = Math.hypot(dudx * cos - dvdx * sin, dudx * sin + dvdx * cos) * perMeter;
            const ey = Math.hypot(dudy * cos - dvdy * sin, dudy * sin + dvdy * cos) * perMeter;
            const major = Math.max(ex, ey);
            const minor = Math.max(0.35, Math.min(ex, ey));
            const taps = px > 1 ? 1 : clamp(Math.round(major / minor), 1, 4);
            // Avec au plus quatre échantillons, chacun doit couvrir sa part du
            // grand axe : au-delà d'un rapport 4, le niveau de mipmap monte
            // d'autant (le GPU, lui, a 16 échantillons). LOT RENDER.FALLBACK.1.
            const level = clamp(Math.round(Math.log2(Math.max(taps > 1 ? Math.max(minor, major / taps) : major, 1))), 0, maxLevel);
            const mip = maps.albedo[level];
            const ratio = mip.size / TILE;

            acc[0] = 0;
            acc[1] = 0;
            acc[2] = 0;
            accR[0] = 0;
            accR[1] = 0;
            accR[2] = 0;
            if (taps === 1) {
              sampleTile(mip, tx * ratio, ty * ratio, albedo);
              sampleTile(maps.relief[level], tx * ratio, ty * ratio, relief);
              acc.set(albedo);
              accR.set(relief);
            } else {
              // Direction du grand axe, dans le repère de la tuile
              const majorIsX = ex >= ey;
              const mdx = majorIsX ? dudx * cos - dvdx * sin : dudy * cos - dvdy * sin;
              const mdy = majorIsX ? dudx * sin + dvdx * cos : dudy * sin + dvdy * cos;
              const norm = Math.hypot(mdx, mdy) || 1;
              // `major` est DÉJÀ en pixels de tuile (ex, ey ont été multipliés
              // par perMeter) : le multiplier une seconde fois écartait les
              // échantillons ≈ 267 fois trop loin, sur d'autres lames — le
              // damier flou du bâton rompu en perspective rasante.
              const stepU = ((mdx / norm) * major) / taps;
              const stepV = ((mdy / norm) * major) / taps;
              const half = (taps - 1) / 2;
              for (let t = 0; t < taps; t += 1) {
                const off = t - half;
                const sx = (tx + stepU * off) * ratio;
                const sy = (ty + stepV * off) * ratio;
                sampleTile(mip, sx, sy, albedo);
                sampleTile(maps.relief[level], sx, sy, relief);
                acc[0] += albedo[0];
                acc[1] += albedo[1];
                acc[2] += albedo[2];
                accR[0] += relief[0];
                accR[1] += relief[1];
                accR[2] += relief[2];
              }
              acc[0] /= taps;
              acc[1] /= taps;
              acc[2] /= taps;
              accR[0] /= taps;
              accR[1] /= taps;
              accR[2] /= taps;
            }

            /* ---- Lumière ---- */

            // Éclairement de la pièce : un gain de LUMINANCE autour de 1, plus
            // l'ombre de contact. La couleur du parquet vient du parquet ; la
            // lumiere n'apporte qu'une dominante globale (cf. shading.js).
            shading.sample(x, y, lit);
            const lum = 0.2126 * lit[0] + 0.7152 * lit[1] + 0.0722 * lit[2];
            const raw = 1 + strength * (Math.pow(Math.max(0.02, lum), gamma) - 1);
            // Même formule que le shader : le relèvement ne touche que les
            // ombres, et seulement à proportion du manque de marge du
            // matériau. Voir `uAmbient` dans renderer-gl.js.
            // Relance du micro-contraste, avant tout calcul de lumiere et
            // dans les trois canaux a la fois : cf. `uMicro` dans
            // renderer-gl.js. `acc` est en 0..255, `albedoMean` aussi.
            let flatSeam=1;
            if (physical) {
              const cell=patternCellMeters((fu*cos-fv*sin)/scaleMotif,(fu*sin+fv*cos)/scaleMotif,physical,physicalCell);
              const footprint=Math.max(1e-7,Math.hypot(dudx,dvdx),Math.hypot(dudy,dvdy))/scaleMotif;
              const gap=surface.material.surfaceFamily==='exterior_deck' ? Number(surface.material.spacingM)||0 : 0;
              const seam=cell?metricJointShade(cell.jointDistance,footprint,Math.max(jointWidth,gap),physical):1;
              flatSeam=cell?1-.65*Math.max(0,Math.min(1,(footprint*.75-cell.jointDistance)/Math.max(footprint*.5,1e-7))):1;
              varExpo=(1+(varExpo-1)*(config.variationStrength??1))*seam;
              varChaleur*=config.variationStrength??1;
            }
            const aBrut = 0.2126 * acc[0] + 0.7152 * acc[1] + 0.0722 * acc[2];
            const relance = 1 + micro * (aBrut - albedoMean) / Math.max(aBrut, 12.75);
            acc[0] = clampByte(acc[0] * relance * expoRep * varExpo * (1 + varChaleur));
            acc[1] = clampByte(acc[1] * relance * expoRep * varExpo);
            acc[2] = clampByte(acc[2] * relance * expoRep * varExpo * (1 - varChaleur));

            if(DIAGNOSTIC_RENDER && config.diagnosticNeutral){acc.fill(.55*255);accR[0]=accR[1]=127.5;accR[2]=255;}
            const aLum = (0.2126 * acc[0] + 0.7152 * acc[1] + 0.0722 * acc[2]) / 255;
            const lift = ambient * (1 - aLum);
            const shade = clamp(raw < 1 ? lift + (1 - lift) * raw : raw, shadowFloor, 1.9);
            // Ombre de contact lue dans la photo : cf. `uShadowGain` dans le shader.
            const ombre = (shadowGain ? 1 - shadowGain * shadow[index0] : 1)
              * Math.min(light.lightMax, (highlightGain ? 1 + highlightGain * lumiere[index0] : 1)
                * (midGain ? 1 + midGain * mid[index0] : 1));
            const gainR = lightLayer?exposure*tintR:softenGain(shade * tintR * exposure * ombre, albedoMean / 255);
            const gainG = lightLayer?exposure*tintG:softenGain(shade * tintG * exposure * ombre, albedoMean / 255);
            const gainB = lightLayer?exposure*tintB:softenGain(shade * tintB * exposure * ombre, albedoMean / 255);

            // Relief : le gradient de la tuile fait office de normale. Les
            // joints et les chanfreins prennent la lumière, ce qui suffit à
            // faire lire l'épaisseur des lames.
            const nu = (accR[0] - 128) / 127;
            const nv = (accR[1] - 128) / 127;
            // Le relief s'estompe avec l'éloignement : à trois mètres, un
            // chanfrein de 2 mm ne se voit plus, et l'y laisser ne fabrique
            // que du bruit. La mesure est l'empreinte du pixel au sol, en
            // mètres — la même que celle du moteur WebGL, pour que les deux
            // rendent la même image.
            const footprint = major / perMeter;
            const near = clamp(0.006 / (footprint + 0.003), 0, 1);
            const bump = DIAGNOSTIC_RENDER && config.diagnosticNeutral ? 1 : 1 + (nu * lightU + nv * lightV) * reliefGain * near;

            // Rugosité locale (canal 2 du relief) : une veine ouverte renvoie
            // moins la lumière qu'un nœud verni.
            let specular = 0;
            if (glossGain > 0 && !lightLayer) {
              const rough = accR[2] / 255;
              specular = gloss[index0] * glossGain * (1 - rough) * near;
            }

            const factor = clamp(bump, 0.55, 1.6) * (lightLayer?1:lit[3]);
            // Genou doux sur les hautes lumières : dans une tache de soleil,
            // un simple écrêtage à 255 efface le bois et laisse un aplat
            // blanc. Au-delà de 219, on comprime au lieu de couper.
            // Le reflet emprunte sa couleur au bois et s'atténue sur les
            // teintes sombres : même formule que le shader, cf. `teinteReflet`
            // dans renderer-gl.js.
            const dose = specular * (0.35 + 0.65 * aLum);
            // 0,70 / 0,30 et non 0,45 / 0,55 : meme correction que le shader,
            // un reflet majoritairement gris delave le bois au lieu de le
            // faire briller.
            let r = knee(acc[0] * gainR * factor + (acc[0] * 0.70 + 210 * 0.30) * dose);
            let gg = knee(acc[1] * gainG * factor + (acc[1] * 0.70 + 205 * 0.30) * dose);
            let bb = knee(acc[2] * gainB * factor + (acc[2] * 0.70 + 195 * 0.30) * dose);

            // Saturation rendue en fin de chaine : multiplier par un gain
            // desature mecaniquement. Cf. `uSaturation` dans renderer-gl.js.
            if (saturation !== 1) {
              const gris = 0.2126 * r + 0.7152 * gg + 0.0722 * bb;
              r = clampByte(gris + (r - gris) * saturation);
              gg = clampByte(gris + (gg - gris) * saturation);
              bb = clampByte(gris + (bb - gris) * saturation);
            }

            if(DIAGNOSTIC_RENDER && config.diagnosticUnlit===true){r=acc[0];gg=acc[1];bb=acc[2];}

            if(DIAGNOSTIC_RENDER && config.diagnosticFlat===true){r=.74*255*flatSeam;gg=.71*255*flatSeam;bb=.65*255*flatSeam;}

            // Écriture : un bloc px × px en rendu allégé, chaque pixel gardant
            // sa propre couverture pour que les bords restent nets.
            for (let oy = 0; oy < px && y + oy < box.y1; oy += 1) {
              const row = (y + oy) * width;
              for (let ox = 0; ox < px && x + ox < box.x1; ox += 1) {
                const j = row + x + ox;
                if (labels[j] !== label) continue;
                const sharp=ignoreForeground?0:(occlusion?.[j]||0)/255;
                let localCover=(coverage[j]?contactMaps.soft[j]:0)*(1-sharp);
                if (localCover <= 0.004) continue;
                const q = j * 4;
                const mode=DIAGNOSTIC_RENDER?(config.diagnosticCompositeMode||(config.diagnosticUnlit?4:0)):0;
                const layer=mode===4?1:sampleLight(lightLayer,x+ox,y+oy,width,height);
                const contact=ignoreForeground?0:contactMaps.contact[j];
                const shadowFactor=mode===4||mode===5?1:1-.45*contact*.45;
                out[q] = src[q] + (r*layer*shadowFactor - src[q]) * localCover;
                out[q + 1] = src[q + 1] + (gg*layer*shadowFactor - src[q + 1]) * localCover;
                out[q + 2] = src[q + 2] + (bb*layer*shadowFactor - src[q + 2]) * localCover;
              }
            }
          }
        }
      });

      const mode=DIAGNOSTIC_RENDER?surfaces.values().next().value?.config?.diagnosticCompositeMode||0:0;
      if([1,2,3,6].includes(mode))for(let j=0;j<width*height;j++){
        const x=j%width,y=Math.floor(j/width);
        const v=mode===1?masks.coverage[j]/255:mode===2?(occlusion?.[j]||0)/255:mode===3?sampleLight(lightLayer,x,y,width,height)/1.8:contactMaps.contact[j];
        out[j*4]=out[j*4+1]=out[j*4+2]=v*255;out[j*4+3]=255;
      }
      return true;
    },
  };
}
