import { COMPOSITE_FRAGMENT, CONTACT_DEFAULTS } from './contact-compositor.js';
import { METRIC_VERTEX_GLSL, projectionRuntime, floorQuad } from './metric-runtime.js';
import { physicalPattern, PHYSICAL_PATTERN_GLSL, METRIC_CELL_GLSL, METRIC_JOINT_GLSL } from './world-pattern.js';
import { releve } from '../utils/perf.js';
/**
 * Moteur de rendu — WebGL 2, sans bibliothèque.
 *
 * Même chaîne que le moteur Canvas, mêmes données, même résultat attendu.
 * Trois choses le distinguent, et ce sont les trois raisons de l'écrire :
 *
 * 1. **Filtrage anisotrope matériel.** En perspective rasante, un pixel du
 *    fond de pièce couvre une longue bande de texture. Un moteur logiciel doit
 *    choisir : filtrer large (le fond devient une bouillie) ou serré (il
 *    fourmille). Le GPU sait échantillonner le long du grand axe, gratuitement.
 *    C'est exactement le défaut qui faisait ressembler le rendu à une image
 *    plaquée : les lames du fond n'avaient plus de lames.
 *
 * 2. **Le coût ne dépend plus du nombre de zones.** Une scène à quatre plans
 *    coûte quatre quadrilatères, pas quatre parcours d'image.
 *
 * 3. **Le matériau est un uniforme.** Changer de parquet, c'est changer deux
 *    textures : le rendu suit le doigt au lieu de se recalculer.
 *
 * Pas de Three.js : nous projetons des quadrilatères texturés avec un shader
 * maison — pas de graphe de scène, pas de caméra 3D, pas de chargeur, pas de
 * système de lumières. Le raisonnement complet est dans
 * docs/renderer-canvas-vs-webgl.md.
 *
 * Le moteur Canvas reste en place : il sert quand WebGL 2 manque, et il sert
 * de référence — les deux doivent donner la même image.
 */
import { zoneTransform, tileLight } from './geometry.js';
import { albedoMeanLuma, exposureScale } from './shading.js';
import { TILE_METERS, patternProfile, motifPeriode } from './texture.js';

const DIAGNOSTIC_RENDER = typeof location!=='undefined' && new URLSearchParams(location.search).get('dev')==='1';
const VERTEX = METRIC_VERTEX_GLSL;

const FRAGMENT = `#version 300 es
precision highp float;
out vec4 outColor;
in vec2 vFloorMeters;
in vec3 vSourceProjection;
uniform bool uMetric;
uniform bool uHasLightLayer;
${DIAGNOSTIC_RENDER ? 'uniform bool uDiagnosticFlat; uniform bool uDiagnosticUnlit; uniform bool uDiagnosticNeutral; uniform bool uDiagnosticForegroundOff;' : ''}
uniform mat4 uSourceViewProj;
uniform vec3 uFloorOrigin,uFloorAxisU,uFloorAxisV;

uniform sampler2D uMask;      // R = zone, G = couverture, B = occlusion
uniform sampler2D uAlbedo;    // tuile de bois, mipmaps + anisotrope
uniform sampler2D uReliefMap; // R,G = pente ; B = rugosité locale
uniform sampler2D uShading;   // RGB = gain de luminance (identique), A = contact
uniform sampler2D uGloss;     // R = reflets (spéculaire), G = ombres de contact, B = lumière (soleil, reflets)

uniform vec2  uViewport;
uniform mat3  uInverse;     // pixels image → carré unité
uniform vec2  uMeters;      // largeur, profondeur réelles du plan
uniform vec2  uOrigin;      // décalage de la trame, en mètres
uniform vec2  uRot;         // cos, sin de l'orientation du motif
uniform int uPatternType;
uniform float uBoardWidth;
uniform float uBoardLength;
uniform float uBoardGap;
uniform float uJointWidth;
uniform float uFloorAngle;
uniform float uChevronAngle;
uniform vec2 uPatternOffset;
uniform float uVariationStrength;
#define uPhysical vec4((uBoardWidth+uBoardGap)/4.8,uBoardLength/4.8,uChevronAngle,float(uPatternType))
uniform float uTileMeters;  // mètres couverts par une tuile
uniform float uRowsPerTile; // rangées de lames dans une tuile
uniform float uJitter;      // amplitude du décalage par rangée, 0 = aucun
uniform float uLabel;       // numéro de la zone, 1..255
uniform vec2  uLight;       // direction de la lumière, repère de la tuile
uniform float uStrength;    // report de l'éclairement
uniform float uAmbient;     // plancher de lumière indirecte
uniform float uTint;        // part de la couleur de la lumière
uniform float uReliefGain;  // amplitude du relief
uniform float uGlossGain;   // dose de reflet
uniform float uGamma;       // compression de l'eclairement, 1 = aucune
uniform float uExposure;    // ancrage sur le niveau lumineux de la piece
uniform float uMicro;       // relance du micro-contraste de la matiere
uniform float uAlbedoMean;  // luminance moyenne de la tuile, 0..1
uniform float uSaturation;  // saturation finale
uniform float uShadowFloor; // plancher du gain dans les ombres
uniform float uRepeatVar;   // variation d'exposition par repetition de tuile
uniform vec3  uLightTint;   // dominante GLOBALE de la lumiere, luminance 1
uniform float uShadowGain;  // dose des ombres de contact lues dans la photo
uniform float uHighlight;   // dose de la lumiere haute frequence (soleil, reflets)
uniform vec3  uChevron;     // colonne (u), pas (v), rangs par tuile ; x = 0 hors point de Hongrie
uniform vec4  uBaton;       // w, l (fraction de tuile), na, nb ; x = 0 hors baton rompu
uniform float uMidLight;    // dose de la lumiere a echelle moyenne (bandes de soleil)
uniform float uLightMax;    // eclaircissement maximal des couches lumiere

// Identite d'une lame de baton rompu — LOT PHOTO.4. Meme calcul que
// lameBaton() / hacheLame() dans texture.js.
float hacheLame(vec3 c, float n) {
  float x = c.x * 0.7548776662 + c.y * 0.5698402910 + c.z * 0.4142135624 + n * 0.2360679775;
  return fract(x * x * 0.6180339887 + x);
}
vec4 lameBaton(vec2 p, vec2 wl) {
  float s = 1.41421356 * (p.y - 0.5);
  float d = 1.41421356 * (p.x - 0.5);
  float w = wl.x;
  float l = wl.y;
  float i0 = floor((s - 2.0 * l - w) / (2.0 * l)) - 1.0;
  float j0 = floor((d - 2.0 * l - w) / (2.0 * w)) - 1.0;
  for (int a = 0; a < 5; a++) {
    float i = i0 + float(a);
    for (int b = 0; b < 18; b++) {
      float j = j0 + float(b);
      float sa = s - 2.0 * i * l;
      float da = d - 2.0 * j * w;
      float pa = (sa + da) * 0.5;
      float qa = (sa - da) * 0.5;
      if (pa >= -1e-6 && pa < l + 1e-6 && qa >= -1e-6 && qa < w + 1e-6) return vec4(i, j, 0.0, 1.0);
      float pb = (sa - l + da - l) * 0.5;
      float qb = (sa - l - (da - l)) * 0.5;
      if (pb >= -1e-6 && pb < w + 1e-6 && qb >= -1e-6 && qb < l + 1e-6) return vec4(i, j, 1.0, 1.0);
    }
  }
  return vec4(0.0);
}

// Bruit de valeur continu, en metres de sol — LOT PHOTO.3. Remplace une
// exposition CONSTANTE par tuile, qui posait une marche de luminance a chaque
// raccord (la bande horizontale de la revue). Meme hachage que le moteur
// Canvas : pas de sin(), dont la precision differe entre float32 et float64.
${PHYSICAL_PATTERN_GLSL.replace(/uniform vec4 uPhysical;[^\n]*/, "")}
${METRIC_CELL_GLSL}${METRIC_JOINT_GLSL}
float hacheSol(vec2 c) {
  float t = c.x * 0.7548776662 + c.y * 0.5698402910;
  return fract(t * t * 0.6180339887 + t);
}
float bruitSol(vec2 p) {
  vec2 i = floor(p);
  vec2 f = fract(p);
  vec2 s = f * f * (3.0 - 2.0 * f);
  float a = hacheSol(i);
  float b = hacheSol(i + vec2(1.0, 0.0));
  float c = hacheSol(i + vec2(0.0, 1.0));
  float d = hacheSol(i + vec2(1.0, 1.0));
  return mix(mix(a, b, s.x), mix(c, d, s.x), s.y);
}

void main() {
  // gl_FragCoord a son origine en bas ; l'image, en haut.
  vec2 pix = vec2(gl_FragCoord.x, uViewport.y - gl_FragCoord.y);
  vec2 texel = pix / uViewport;
  if(uMetric){
    vec3 world=uFloorOrigin+vFloorMeters.x*uFloorAxisU+vFloorMeters.y*uFloorAxisV;
    vec4 source=uSourceViewProj*vec4(world,1.0);
    texel=vec2(source.x/source.w*.5+.5,.5-source.y/source.w*.5);
  }
  vec4 mask = texture(uMask, texel);

  // Chaque zone ne peint que les pixels qui lui appartiennent : les
  // quadrilatères de perspective peuvent donc se recouvrir librement sans que
  // les zones se repeignent l'une l'autre.
  if (abs(mask.r * 255.0 - uLabel) > 0.5) discard;
  float cover = 1.0; // Independent floor layer; exclusion/feather belongs to final compositor.
  if (cover <= 0.004) discard;

  vec2 floorM;
  if (uMetric) floorM = vFloorMeters + uPatternOffset;
  else {
    vec3 n = uInverse * vec3(pix, 1.0);
    if (abs(n.z) < 1e-8) discard;
    floorM = (n.xy / n.z) * uMeters + uOrigin;
  }
  // L'orientation du motif est appliquée dans le plan du sol, jamais dans
  // l'image : les chevrons d'un Point de Hongrie appartiennent au sol et
  // fuient avec lui.
  vec2 rotated = vec2(
    floorM.x * cos(uFloorAngle) - floorM.y * sin(uFloorAngle),
    floorM.x * sin(uFloorAngle) + floorM.y * cos(uFloorAngle)
  );
  vec2 uv = rotated / uTileMeters;
  vec2 uvDerivative = uv;
  ${DIAGNOSTIC_RENDER ? `if(uDiagnosticFlat&&uMetric){
    MetricBoard flatCell=metricBoard(uvDerivative*4.8);
    // One SOURCE-pixel guide along the real metric cell edges, DEV only.
    float aa=max(fwidth(flatCell.jointDistance),0.000001);
    float guide=1.0-smoothstep(aa*0.25,aa*0.9,flatCell.jointDistance);
    outColor=vec4(mix(vec3(0.74,0.71,0.65),vec3(0.27),guide),cover);return;
  }` : ''}
  uv = physicalPatternUV(uv);

  // Rupture de périodicité, rangée par rangée.
  //
  // La tuile couvre 4,80 m et une pièce en fait 6 à 8 : la même séquence de
  // lames revient donc, avec ses nœuds et ses cathédrales au même endroit, et
  // l'œil repère aussitôt un motif qui se répète. Un atlas plus grand coûterait
  // des dizaines de mégaoctets pour le seul plaisir de repousser le problème.
  //
  // On décale plutôt la lecture le long de 'u' d'une valeur propre à chaque
  // rangée de lames. Les rangées gardent leur alignement — le décalage se fait
  // dans la longueur, pas en travers — la tuile se raccorde en 'u', donc rien
  // ne se voit au joint. Et comme l'indice de rangée croît sans borne, deux
  // répétitions de la tuile en profondeur reçoivent des décalages différents :
  // la périodicité tombe sur les deux axes à la fois.
  //
  // Inapplicable aux chevrons, dont les lames traversent les rangées : le
  // moteur y met 'uJitter' à zéro.
  vec2 uvLu = uv;
  // Point de Hongrie : chaque colonne de chevrons recoit sa propre phase
  // verticale, un multiple entier du pas. La geometrie ne bouge pas (une
  // colonne ne partage aucune lame avec sa voisine, et les coupes d'onglet
  // restent alignees) ; ce qui change, c'est QUELLE lame tombe a cet endroit.
  // La colonne est indexee sans borne : la sequence doree ne revient pas.
  if (uChevron.x > 0.0) {
    float colonne = floor(uv.x / uChevron.x);
    uvLu.y += floor(fract(colonne * 0.6180339887) * uChevron.z) * uChevron.y;
  }
  // Baton rompu : chaque lame lit l'apparence d'une autre lame de la tuile,
  // par une translation entiere du reseau. La geometrie ne bouge pas.
  vec2 varLame = vec2(1.0, 0.0);
  if (uBaton.x > 0.0) {
    vec4 lame = lameBaton(uv, uBaton.xy);
    if (lame.w > 0.0) {
      uvLu += vec2(floor(hacheLame(lame.xyz, 1.0) * uBaton.w) * uBaton.x,
                   floor(hacheLame(lame.xyz, 2.0) * uBaton.z) * uBaton.y) * 1.41421356;
      varLame = vec2(1.0 + 0.035 * (hacheLame(lame.xyz, 3.0) - 0.5) * 2.0,
                     0.02 * (hacheLame(lame.xyz, 4.0) - 0.5) * 2.0);
    }
  }
  if (uJitter > 0.0) {
    float rangee = floor(uv.y * uRowsPerTile);
    // Recurrence doree plutot que fract(sin(x)) : la seconde depend de la
    // precision de sin, qui differe entre le float32 du shader et le float64
    // du moteur Canvas — les deux moteurs n arrangeraient pas les lames de la
    // meme facon, et ils doivent rester comparables.
    uvLu.x += fract(rangee * 0.6180339887) * uJitter;
  }

  // Les dérivées viennent de 'uv', jamais de 'uvLu' : le décalage est constant
  // par rangée, mais il saute d'une rangée à l'autre. Laisser le GPU dériver
  // 'uvLu' lui ferait lire un saut à chaque changement de rangée et choisir un
  // mipmap absurde — une ligne floue apparaîtrait à chaque joint de lame.
  vec3 albedo = textureGrad(uAlbedo, uvLu, dFdx(uvDerivative), dFdy(uvDerivative)).rgb;
  albedo *= mix(1.0,varLame.x,uVariationStrength) * vec3(1.0+varLame.y*uVariationStrength,1.0,1.0-varLame.y*uVariationStrength);
  if(uMetric){
    MetricBoard cell=metricBoard(uvDerivative*4.8);
    float footprint=max(length(dFdx(uvDerivative*4.8)),length(dFdy(uvDerivative*4.8)));
    float seam=metricJointShade(cell.jointDistance,footprint,max(uJointWidth,uBoardGap),max(fwidth(cell.jointDistance),0.0000001));
    albedo*=seam;
  }
  vec3 relief = textureGrad(uReliefMap, uvLu, dFdx(uvDerivative), dFdy(uvDerivative)).rgb;

  // Taille du pixel au sol, en mètres : sert à estomper le relief au loin,
  // où un chanfrein de 2 mm ne peut plus être qu'un bruit.
  float footprint = max(length(dFdx(rotated)), length(dFdy(rotated)));
  float near = clamp(0.006 / (footprint + 0.003), 0.0, 1.0);

  // Relance du micro-contraste, avant tout calcul de lumiere.
  //
  // L'ecart de chaque pixel a la luminance moyenne de la tuile est amplifie,
  // et le facteur est applique aux trois canaux ensemble : la teinte du bois
  // ne bouge pas, seul son relief revient. Le faire ici plutot qu'a la fin
  // compte — a la fin, on amplifierait aussi l'ombre portee du meuble, qui
  // vient de la photo et n'a aucune raison d'etre accentuee.
  float aBrut = dot(albedo, vec3(0.2126, 0.7152, 0.0722));
  albedo = clamp(albedo * (1.0 + uMicro * (aBrut - uAlbedoMean) / max(aBrut, 0.05)), 0.0, 1.0);

  // Rupture de la periodicite de la TUILE : chaque repetition recoit une
  // exposition propre, tiree de son indice par la meme recurrence doree que
  // uJitter — pas de sin(), dont la precision differe entre float32 et le
  // float64 du moteur Canvas. Lu sur 'uv' (avant decalage de rangee) pour
  // que toute la tuile recoive la meme valeur.
  // Variation lente d'exposition, continue, sur des cellules de 1,6 m de sol.
  albedo *= 1.0 + uRepeatVar * (bruitSol(floorM / 1.6) - 0.5) * 2.0;

  ${DIAGNOSTIC_RENDER ? 'if(uDiagnosticNeutral){albedo=vec3(0.55);relief=vec3(0.5,0.5,1.0);} if(uDiagnosticUnlit){outColor=vec4(clamp(albedo,0.0,1.0),cover);return;}' : ''}
  float aLum = dot(albedo, vec3(0.2126, 0.7152, 0.0722));

  vec4 lit = texture(uShading, texel);
  float lum = max(0.02, dot(lit.rgb, vec3(0.2126, 0.7152, 0.0722)));
  float raw = 1.0 + uStrength * (pow(lum, uGamma) - 1.0);

  // Relèvement des ombres, sur deux conditions.
  //
  // 1. **Seulement sous la moyenne du sol.** Relever toute la plage coûtait un
  //    tiers à la moitié du relief lumineux (mesuré : 21 → 12 sur le séjour),
  //    et un sol sans modelé se lit comme une plaque posée sur la photo.
  // 2. **Seulement autant que le matériau en a besoin.** Un albédo foncé
  //    multiplié par un gain faible atterrit près de zéro, là où la
  //    quantification 8 bits et le noir de l'écran effacent toute matière : on
  //    ne lit plus un sol sombre, on lit un trou. Un albédo clair a de la
  //    marge et n'a donc rien à protéger — lui appliquer la même correction ne
  //    faisait qu'aplatir son éclairement. Le garde-fou est proportionnel au
  //    manque de marge, pas constant.
  float lift = uAmbient * (1.0 - aLum);
  float shade = clamp(raw < 1.0 ? lift + (1.0 - lift) * raw : raw, uShadowFloor, 1.9);
  // Le gain est une LUMINANCE : la couleur du parquet vient du parquet. La
  // lumiere n'apporte qu'une dominante globale (uLightTint, ±8 % au plus),
  // dosee par uTint. L'ancienne version teintait pixel par pixel avec la
  // couleur locale de l'ancien sol, et un chene miel sur un sol brun virait
  // au vert olive — voir shading.js.
  // uExposure deplace tout l'eclairement vers le niveau reel du sol
  // photographie. Sans lui, le gain vaut 1 en moyenne et le parquet atterrit
  // a la clarte de sa propre matiere, quelle que soit la piece.
  vec3 gain = vec3(shade) * mix(vec3(1.0), uLightTint, uTint) * uExposure;

  // Ombres de contact lues dans la photo (residu sombre large, joints exclus) :
  // la chaise, le radiateur et le bas du mur reprennent leur ombre.
  vec4 residu = texture(uGloss, texel);
  gain *= 1.0 - uShadowGain * residu.g;
  // Lumiere haute frequence (reflets) et a echelle moyenne (bandes de soleil),
  // en LUMINANCE, bornees ensemble : le bois doit rester visible dessous.
  gain *= min(uLightMax, (1.0 + uHighlight * residu.b) * (1.0 + uMidLight * residu.a));

  if(uHasLightLayer)gain=vec3(uExposure)*mix(vec3(1.0),uLightTint,uTint); // Preserve global exposure/tint, replace spatial gain.
  vec3 lightOver = max(gain - 1.0, vec3(0.0));
  float lightHeadroom = clamp(0.86 / max(uAlbedoMean, 0.05) - 1.0, 0.08, 0.55);
  gain = min(gain, vec3(1.0)) + lightHeadroom * lightOver / (vec3(lightHeadroom) + lightOver);

  vec2 slope = (relief.rg - 0.5) * 2.0;
  float bump = clamp(1.0 + dot(slope, uLight) * uReliefGain * near, 0.55, 1.6);

  float specular = 0.0;
  if (uGlossGain > 0.0 && !uHasLightLayer) {
    specular = residu.r * uGlossGain * (1.0 - relief.b) * near;
  }

  // Le reflet emprunte sa couleur au bois plutôt qu'au blanc, et s'atténue sur
  // les teintes sombres. Un ajout quasi blanc sur un albédo foncé ne fait pas
  // briller la matière : il la délave, et la tache de soleil part au gris.
  // 0,30 et non 0,55 : un reflet tire a plus de la moitie vers un gris clair
  // ne fait pas briller le bois, il le delave. Mesure : la saturation du sol
  // rendu tombait a 0,25 la ou la photo d'origine tenait 0,63.
  vec3 teinteReflet = mix(albedo, vec3(0.82, 0.80, 0.76), 0.30);
  vec3 color = albedo * gain * (bump * (uHasLightLayer?1.0:lit.a)) + teinteReflet * specular * (0.35 + 0.65 * aLum);

  // Genou doux sur les hautes lumières. Dans une tache de soleil, un simple
  // écrêtage à 1 efface le bois : la zone devient un aplat blanc. Ici les
  // valeurs au-delà de 0,86 sont comprimées au lieu d'être coupées, et le
  // veinage reste lisible en pleine lumière.
  vec3 over = max(color - 0.86, vec3(0.0));
  color = color - over + 0.14 * over / (vec3(0.14) + over);

  // Saturation rendue en fin de chaine. Multiplier un albedo par un gain
  // desature mecaniquement : les trois canaux s'approchent du plafond a des
  // vitesses differentes, et le bois vire au gris a mesure qu'il s'eclaire.
  float gris = dot(color, vec3(0.2126, 0.7152, 0.0722));
  color = mix(vec3(gris), color, uSaturation);

  outColor = vec4(clamp(color, 0.0, 1.0), cover);
}`;

const BLIT_VERTEX = `#version 300 es
in vec2 aPos; out vec2 vUv;
void main() { vUv = vec2(aPos.x, 1.0 - aPos.y); gl_Position = vec4(aPos * 2.0 - 1.0, 0.0, 1.0); }`;

function compile(gl, type, source) {
  const shader = gl.createShader(type);
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    const log = gl.getShaderInfoLog(shader);
    gl.deleteShader(shader);
    throw new Error(`Shader refusé : ${log}`);
  }
  return shader;
}

function link(gl, vertex, fragment) {
  const vs = compile(gl, gl.VERTEX_SHADER, vertex);
  const fs = compile(gl, gl.FRAGMENT_SHADER, fragment);
  const prog = gl.createProgram();
  gl.attachShader(prog, vs);
  gl.attachShader(prog, fs);
  gl.linkProgram(prog);
  gl.deleteShader(vs);
  gl.deleteShader(fs);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
    throw new Error(`Programme refusé : ${gl.getProgramInfoLog(prog)}`);
  }
  return prog;
}

/** Nos matrices sont écrites en lignes, GLSL les attend en colonnes. */
const transpose = (m) => new Float32Array([m[0], m[3], m[6], m[1], m[4], m[7], m[2], m[5], m[8]]);

/** Matrice carré unité → rectangle de pixels : la surface à rastériser. */
const rectMatrix = (box) => [box.x1 - box.x0, 0, box.x0, 0, box.y1 - box.y0, box.y0, 0, 0, 1];

/** float32 → half float, pour la carte d'éclairement. */
function toHalf(values) {
  const out = new Uint16Array(values.length);
  const view = new DataView(new ArrayBuffer(4));
  for (let i = 0; i < values.length; i += 1) {
    view.setFloat32(0, values[i]);
    const bits = view.getUint32(0);
    const sign = (bits >>> 16) & 0x8000;
    const exponent = ((bits >>> 23) & 0xff) - 112;
    const mantissa = bits & 0x7fffff;
    if (exponent <= 0) out[i] = sign;
    else if (exponent >= 31) out[i] = sign | 0x7bff;
    else out[i] = sign | (exponent << 10) | (mantissa >>> 13);
  }
  return out;
}

/** Un seul contexte pour tout l'outil : un onglet n'en accorde qu'une poignée. */
let shared = null;

export function glAvailable() {
  if (shared) return true;
  try {
    return Boolean(document.createElement('canvas').getContext('webgl2'));
  } catch (error) {
    void error;
    return false;
  }
}

export function createGlRenderer() {
  if (shared !== null) return shared || null;

  const canvas = document.createElement('canvas');
  const gl = canvas.getContext('webgl2', {
    alpha: false,
    antialias: false,
    depth: false,
    stencil: false,
    premultipliedAlpha: false,
    preserveDrawingBuffer: true, // le canevas est relu pour l'export et la comparaison
    powerPreference: 'high-performance',
  });
  if (!gl) {
    shared = false;
    return null;
  }

  let prog;
  let composite;
  try {
    prog = link(gl, VERTEX, FRAGMENT);
    composite = link(gl, BLIT_VERTEX, COMPOSITE_FRAGMENT);
  } catch (error) {
    console.warn('[visualiseur] WebGL refusé, retour au moteur Canvas.', error);
    shared = false;
    return null;
  }

  const aniso = gl.getExtension('EXT_texture_filter_anisotropic');
  const anisotropy = aniso ? Math.min(16, gl.getParameter(aniso.MAX_TEXTURE_MAX_ANISOTROPY_EXT)) : 1;
  const maxTextureSize=gl.getParameter(gl.MAX_TEXTURE_SIZE);
  const sampling={mipmaps:true,anisotropy};let materialSide=0;

  const uniforms = (program, names) => {
    const map = {};
    names.forEach((name) => {
      map[name] = gl.getUniformLocation(program, name);
    });
    return map;
  };
  const u = uniforms(prog, [
    'uDiagnosticFlat', 'uDiagnosticUnlit', 'uDiagnosticNeutral', 'uDiagnosticForegroundOff', 'uMetric', 'uViewProj', 'uSourceViewProj', 'uFloorOrigin', 'uFloorAxisU', 'uFloorAxisV', 'uPatternType','uBoardWidth','uBoardLength','uBoardGap','uJointWidth','uFloorAngle','uChevronAngle','uPatternOffset','uVariationStrength','uSourceBoard', 'uQuad', 'uViewport', 'uInverse', 'uMeters', 'uOrigin', 'uRot', 'uTileMeters',
    'uRowsPerTile', 'uJitter',
    'uLabel', 'uLight', 'uStrength', 'uAmbient', 'uTint', 'uReliefGain', 'uGlossGain',
    'uGamma', 'uExposure', 'uMicro', 'uAlbedoMean', 'uSaturation', 'uShadowFloor', 'uRepeatVar',
    'uLightTint', 'uShadowGain', 'uHighlight', 'uChevron', 'uBaton', 'uMidLight', 'uLightMax',
    'uHasLightLayer', 'uMask', 'uAlbedo', 'uReliefMap', 'uShading', 'uGloss',
  ]);
  const uComposite=uniforms(composite,['uPhoto','uFloorRender','uFloorMask','uOccluderMask','uLightLayer','uImageSize','uTexel','uFeatherPx','uContactShadowStrength','uContactShadowSpread','uDebug','uForegroundOff']);

  const quadBuffer = (program, attribute) => {
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, 0, 1, 0, 0, 1, 1, 1]), gl.STATIC_DRAW);
    const location = gl.getAttribLocation(program, attribute);
    gl.enableVertexAttribArray(location);
    gl.vertexAttribPointer(location, 2, gl.FLOAT, false, 0, 0);
    gl.bindVertexArray(null);
    return vao;
  };
  const vao = quadBuffer(prog, 'aUnit');
  const compositeVao=quadBuffer(composite,'aPos');
  const floorFramebuffer=gl.createFramebuffer();
  const metricQuads = new Map();
  const geometryStats = { quadBuilds: 0, metricDraws: 0 };
  const clearMetricQuads = () => {
    for (const q of metricQuads.values()) { gl.deleteBuffer(q.buffer); gl.deleteVertexArray(q.vao); }
    metricQuads.clear();
  };
  function metricQuadFor(zone, runtime) {
    const cached = metricQuads.get(zone);
    if (cached?.projection === zone.plane.projection) return cached;
    if (cached) { gl.deleteBuffer(cached.buffer); gl.deleteVertexArray(cached.vao); }
    const vao = gl.createVertexArray(), buffer = gl.createBuffer();
    gl.bindVertexArray(vao);gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, floorQuad(runtime.source, runtime.floor), gl.STATIC_DRAW);
    const attribute = gl.getAttribLocation(prog, 'aFloorPosition');
    gl.enableVertexAttribArray(attribute);gl.vertexAttribPointer(attribute, 2, gl.FLOAT, false, 0, 0);
    const result = { vao, buffer, projection: zone.plane.projection };
    metricQuads.set(zone, result);geometryStats.quadBuilds++;
    return result;
  }

  const makeTexture = (unit, { filter = gl.NEAREST, wrap = gl.CLAMP_TO_EDGE, mips = false } = {}) => {
    const texture = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0 + unit);
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, wrap);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, wrap);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, mips ? (sampling.mipmaps?gl.LINEAR_MIPMAP_LINEAR:gl.LINEAR) : filter);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, mips ? gl.LINEAR : filter);
    if (mips && aniso) gl.texParameterf(gl.TEXTURE_2D, aniso.TEXTURE_MAX_ANISOTROPY_EXT, sampling.anisotropy);
    return { texture, unit, mips };
  };

  const tex = {
    photo: makeTexture(0),
    mask: makeTexture(1),
    albedo: makeTexture(2, { wrap: gl.REPEAT, mips: true }),
    relief: makeTexture(3, { wrap: gl.REPEAT, mips: true }),
    shading: makeTexture(4, { filter: gl.LINEAR }),
    gloss: makeTexture(5, { filter: gl.LINEAR }),
    floorRender: makeTexture(6),
    floorMask: makeTexture(7),
    occluderMask: makeTexture(8),
    lightLayer: makeTexture(9,{filter:gl.LINEAR}),
  };

  gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
  const upload = (slot, internal, format, type, width, height, data) => {
    gl.activeTexture(gl.TEXTURE0 + slot.unit);
    gl.bindTexture(gl.TEXTURE_2D, slot.texture);
    gl.texImage2D(gl.TEXTURE_2D, 0, internal, width, height, 0, format, type, data);
    if (slot.mips) gl.generateMipmap(gl.TEXTURE_2D);
  };

  let hasLightLayer=false;
  let size = { width: 0, height: 0 };
  let maskBytes = null;
  let residualBytes = null;
  let currentMaterial = null;
  const gpuMatieres = new Map();
  const GPU_MATIERES_MAX = 4;
  const noResidual = new Uint8Array([0, 0, 0, 0]);

  shared = {
    backend: 'webgl2',
    get geometryStats() { return { ...geometryStats }; },
    canvas,
    anisotropy,
    get qualityInfo(){return {backend:'WebGL2',maxTextureSize,framebuffer:{...size,format:'RGBA8'},mipmaps:sampling.mipmaps,anisotropy:sampling.anisotropy,maxAnisotropy:anisotropy,textureSide:materialSide,mipLevels:materialSide?Math.floor(Math.log2(materialSide))+1:0,photoFilter:'NEAREST 1:1 source raster',materialFilter:sampling.mipmaps?'LINEAR_MIPMAP_LINEAR':'LINEAR'};},
    setSampling(options={}){
      sampling.mipmaps=options.mipmaps!==false;sampling.anisotropy=Math.max(1,Math.min(anisotropy,Number(options.anisotropy)||anisotropy));
      for(const pair of gpuMatieres.values())for(const slot of[pair.albedo,pair.relief]){gl.activeTexture(gl.TEXTURE0+slot.unit);gl.bindTexture(gl.TEXTURE_2D,slot.texture);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,sampling.mipmaps?gl.LINEAR_MIPMAP_LINEAR:gl.LINEAR);if(aniso)gl.texParameterf(gl.TEXTURE_2D,aniso.TEXTURE_MAX_ANISOTROPY_EXT,sampling.anisotropy);}
    },

    resize(width, height) {
      if (size.width === width && size.height === height) return;
      canvas.width = width;
      canvas.height = height;
      size = { width, height };
      maskBytes = new Uint8Array(width * height * 4);
      residualBytes = new Uint8Array(width * height * 4);
      currentMaterial = null;
      upload(tex.floorRender,gl.RGBA8,gl.RGBA,gl.UNSIGNED_BYTE,width,height,null);
      gl.bindFramebuffer(gl.FRAMEBUFFER,floorFramebuffer);
      gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.TEXTURE_2D,tex.floorRender.texture,0);
      if(gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE)throw Error('Floor render target incomplete');
      gl.bindFramebuffer(gl.FRAMEBUFFER,null);
    },

    setPhoto(imageData) {
      clearMetricQuads();
      this.resize(imageData.width, imageData.height);
      upload(tex.photo, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, imageData.width, imageData.height, imageData.data);
    },

    /** Étiquettes, couverture et occlusion tiennent dans une seule texture. */
    setMasks(masks) {
      const labels = masks.labels;
      const coverage = masks.coverage;
      const occlusion = masks.occlusion;
      for (let i = 0, p = 0; i < labels.length; i += 1, p += 4) {
        maskBytes[p] = labels[i];
        maskBytes[p + 1] = coverage[i];
        maskBytes[p + 2] = occlusion ? occlusion[i] : 0;
        maskBytes[p + 3] = 255;
      }
      upload(tex.mask, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, size.width, size.height, maskBytes);
      upload(tex.floorMask,gl.R8,gl.RED,gl.UNSIGNED_BYTE,size.width,size.height,new Uint8Array(coverage));
      upload(tex.occluderMask,gl.R8,gl.RED,gl.UNSIGNED_BYTE,size.width,size.height,occlusion?new Uint8Array(occlusion):new Uint8Array(labels.length));
    },

    setLightLayer(layer) {
      hasLightLayer=Boolean(layer);
      const rgba=layer?.rgba||new Float32Array([1,1,1,1]);
      upload(tex.lightLayer,gl.RGBA16F,gl.RGBA,gl.HALF_FLOAT,layer?.width||1,layer?.height||1,toHalf(rgba));
    },

    setShading(shading) {
      upload(tex.shading, gl.RGBA16F, gl.RGBA, gl.HALF_FLOAT, shading.width, shading.height, toHalf(shading.rgba));
    },

    /** Reflets (R), ombres de contact (G) et lumiere (B), dans une seule texture. */
    setResidual(residual) {
      if (!residual) {
        upload(tex.gloss, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, 1, 1, noResidual);
        return;
      }
      const { gloss, shadow, light, mid } = residual;
      const w = residual.width || size.width;
      const h = residual.height || size.height;
      const octets = residualBytes && residualBytes.length >= w * h * 4 ? residualBytes : new Uint8Array(w * h * 4);
      for (let i = 0, p = 0; i < gloss.length; i += 1, p += 4) {
        octets[p] = Math.min(255, Math.round(gloss[i] * 255));
        octets[p + 1] = shadow ? Math.min(255, Math.round(shadow[i] * 255)) : 0;
        octets[p + 2] = light ? Math.min(255, Math.round(light[i] * 255)) : 0;
        octets[p + 3] = mid ? Math.min(255, Math.round(mid[i] * 255)) : 0;
      }
      // La carte peut etre plus petite que la photo : le shader la lit en
      // coordonnees normalisees, et le filtrage lineaire l'agrandit.
      upload(tex.gloss, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, w, h, octets);
    },

    /**
     * Cartes du matériau. Les mipmaps sont fabriquées par le GPU.
     *
     * Les matières récentes GARDENT leurs textures : revenir à un produit déjà
     * vu ne renvoie pas 2 × 6,5 Mo au GPU ni ne refait ses mipmaps, on
     * rattache seulement ses deux textures aux unités 2 et 3. Quatre
     * matières au plus (≈ 70 Mo de mémoire vidéo avec les mipmaps).
     */
    setMaterial(id, maps) {
      materialSide=maps.albedo[0].size;if (currentMaterial === id) return;
      const uploadedAt=performance.now();
      let paire = gpuMatieres.get(id);
      if (paire) {
        gpuMatieres.delete(id);
        gpuMatieres.set(id, paire);
 // le plus récent en dernier
      } else {
        if (gpuMatieres.size >= GPU_MATIERES_MAX) {
          const [vieuxId, vieux] = gpuMatieres.entries().next().value;
          gpuMatieres.delete(vieuxId);
          gl.deleteTexture(vieux.albedo.texture);
          gl.deleteTexture(vieux.relief.texture);
        }
        paire = {
          albedo: makeTexture(tex.albedo.unit, { wrap: gl.REPEAT, mips: true }),
          relief: makeTexture(tex.relief.unit, { wrap: gl.REPEAT, mips: true }),
        };
        const side = maps.albedo[0].size;materialSide=side;
        upload(paire.albedo, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, side, side, maps.albedo[0].data);
        upload(paire.relief, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, side, side, maps.relief[0].data);
        gpuMatieres.set(id, paire);
        releve('GPU.material.upload',performance.now()-uploadedAt);
      }
      tex.albedo = paire.albedo;
      tex.relief = paire.relief;
      gl.activeTexture(gl.TEXTURE0 + paire.albedo.unit);
      gl.bindTexture(gl.TEXTURE_2D, paire.albedo.texture);
      gl.activeTexture(gl.TEXTURE0 + paire.relief.unit);
      gl.bindTexture(gl.TEXTURE_2D, paire.relief.texture);
      currentMaterial = id;
    },

    /**
     * Peint la scène : la photo, puis chaque zone de la plus lointaine à la
     * plus proche. Chaque zone n'écrit que ses propres pixels.
     */
    draw({ scene, masks, surfaces, lightDir, shading,sourceSize=null }) {
      const { width, height } = size;
      gl.viewport(0, 0, width, height);
      gl.disable(gl.DEPTH_TEST);

      // Material pass in the source image domain, separate from final compositing.
      gl.bindFramebuffer(gl.FRAMEBUFFER,floorFramebuffer);
      gl.disable(gl.BLEND);
      gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);
      gl.useProgram(prog);
      gl.bindVertexArray(vao);
      gl.uniform2f(u.uViewport, width, height);
      gl.uniform1i(u.uHasLightLayer,hasLightLayer?1:0);
      gl.uniform1i(u.uMask, tex.mask.unit);
      gl.uniform1i(u.uAlbedo, tex.albedo.unit);
      gl.uniform1i(u.uReliefMap, tex.relief.unit);
      gl.uniform1i(u.uShading, tex.shading.unit);
      gl.uniform1i(u.uGloss, tex.gloss.unit);
      gl.uniform1f(u.uStrength, scene.light.strength);
      gl.uniform1f(u.uAmbient, scene.light.ambient);
      gl.uniform1f(u.uTint, scene.light.tint);
      gl.uniform1f(u.uGamma, scene.light.gamma);
      gl.uniform1f(u.uMicro, scene.light.micro);
      gl.uniform1f(u.uSaturation, scene.light.saturation);
      gl.uniform1f(u.uShadowFloor, scene.light.shadowFloor);
      gl.uniform1f(u.uRepeatVar, scene.light.repeatVar);
      gl.uniform1f(u.uShadowGain, scene.light.contactShadow);
      gl.uniform1f(u.uHighlight, scene.light.highlight);
      gl.uniform1f(u.uMidLight, scene.light.midLight);
      gl.uniform1f(u.uLightMax, scene.light.lightMax);
      const teinte = (shading && shading.lightTint) || [1, 1, 1];
      gl.uniform3f(u.uLightTint, teinte[0], teinte[1], teinte[2]);

      scene.floorZones.forEach((zone, index) => {
        const surface = surfaces.get(zone.surfaceId);
        const box = masks.box(zone.id);
        if (!surface || !box) return;
        const transform = zoneTransform(zone, width, height);
        if (!transform) return;

        // Legacy comparison uses the mask box. The metric path below uses
        // the floor/frustum world quad, independent of the mask contour.
        const rect = rectMatrix(box);

        const config = surface.config;
        if(DIAGNOSTIC_RENDER){gl.uniform1i(u.uDiagnosticFlat,config.diagnosticFlat===true?1:0);gl.uniform1i(u.uDiagnosticForegroundOff,config.diagnosticForegroundOff===true?1:0);gl.uniform1i(u.uDiagnosticUnlit,config.diagnosticUnlit===true?1:0);gl.uniform1i(u.uDiagnosticNeutral,config.diagnosticNeutral===true?1:0);}
        const angle = ((config.angle || 0) + zone.plane.rotationDeg) * (Math.PI / 180);
        const surf = surface.maps.surface;
        const light = tileLight(transform.jac, lightDir, angle);
        this.setMaterial(`${surface.material.id}|${config.pattern}|${config.width || 'auto'}|${config.plankLength || 'auto'}|${surface.maps.albedo[0].size}|${surface.material.atlas?.version || ''}`, surface.maps);

        const runtime = projectionRuntime(zone.plane, width, height);
        gl.uniform1i(u.uMetric, runtime ? 1 : 0);
        if (runtime) {
          const quad = metricQuadFor(zone, runtime);
          gl.bindVertexArray(quad.vao);
          gl.uniformMatrix4fv(u.uViewProj, false, runtime.viewProjection);
          gl.uniformMatrix4fv(u.uSourceViewProj, false, runtime.sourceViewProjection);
          gl.uniform3fv(u.uFloorOrigin, runtime.floor.origin);
          gl.uniform3fv(u.uFloorAxisU, runtime.floor.axisU);
          gl.uniform3fv(u.uFloorAxisV, runtime.floor.axisV);
          geometryStats.metricDraws++;
        } else gl.bindVertexArray(vao);
        gl.uniformMatrix3fv(u.uQuad, false, transpose(rect));
        gl.uniformMatrix3fv(u.uInverse, false, transpose(transform.M));
        gl.uniform2f(u.uMeters, zone.plane.meters.width, zone.plane.meters.depth);
        gl.uniform2f(u.uOrigin, zone.plane.origin.u, zone.plane.origin.v);
        gl.uniform2f(u.uRot, Math.cos(angle), Math.sin(angle));
        gl.uniform1f(u.uTileMeters, TILE_METERS * (config.scale || 1));
        // Rupture de périodicité : réservée à la pose droite, dont les rangées
        // de lames sont indépendantes. Un chevron traverse les rangées, un
        // décalage les briserait.
        const profil = patternProfile(surface.material, config.pattern, config.width || null, config.plankLength || null);
        const physical = runtime ? physicalPattern(surface.material, config) : null;
        const gap=surface.material.surfaceFamily==='exterior_deck' ? Number(surface.material.spacingM)||0 : 0;
        gl.uniform1i(u.uPatternType,physical?.type||0);
        gl.uniform1f(u.uBoardWidth,physical ? profil.width : 0);
        gl.uniform1f(u.uBoardLength,physical ? profil.length : 0);
        gl.uniform1f(u.uBoardGap,gap);
        gl.uniform1f(u.uJointWidth,config.jointWidth ?? surface.material.jointWidthM ?? .0005);
        gl.uniform1f(u.uFloorAngle,angle);
        gl.uniform1f(u.uChevronAngle,physical?.angle||0);
        gl.uniform2f(u.uPatternOffset,zone.plane.origin.u+(config.patternOffset?.u||0),zone.plane.origin.v+(config.patternOffset?.v||0));
        gl.uniform1f(u.uVariationStrength,config.variationStrength??1);
        gl.uniform2f(u.uSourceBoard, physical?.sourceW || 0, physical?.sourceL || 0);
        const droit = config.pattern === 'lames' && !physical;
        gl.uniform1f(u.uRowsPerTile, droit ? Math.max(1, Math.round(TILE_METERS / profil.width)) : 1);
        gl.uniform1f(u.uJitter, droit ? 1 : 0);
        const periode = motifPeriode(surface.material, config.pattern, config.width || null, config.plankLength || null);
        const chevron = periode && periode.type !== 'baton' ? periode : null;
        gl.uniform3f(u.uChevron, chevron ? chevron.colonne : 0, chevron ? chevron.pas : 0, chevron ? chevron.rangs : 0);
        const baton = periode && periode.type === 'baton' ? periode : null;
        gl.uniform4f(u.uBaton, baton ? baton.w : 0, baton ? baton.l : 0, baton ? baton.na : 0, baton ? baton.nb : 0);
        gl.uniform1f(u.uLabel, index + 1);
        gl.uniform2f(u.uLight, light.u, light.v);
        // Les deux valeurs qui dependent de la MATIERE, donc de la zone : la
        // moyenne de sa tuile, et l'ecart entre cette moyenne et la lumiere
        // reelle de la piece.
        const moyenneTuile = DIAGNOSTIC_RENDER && config.diagnosticNeutral ? .55 : albedoMeanLuma(surface.maps);
        gl.uniform1f(u.uAlbedoMean, moyenneTuile);
        gl.uniform1f(
          u.uExposure,
          shading ? exposureScale(shading, moyenneTuile, scene.light.exposure) : 1
        );
        gl.uniform1f(u.uReliefGain, surf.relief * 0.9);
        // Le spéculaire ne sert plus qu'aux finitions brillantes : la lumiere
        // des fenetres passe desormais par la couche haute frequence (B), pour
        // toutes les finitions. Garder la part fixe de 0,25 la doublerait.
        gl.uniform1f(u.uGlossGain, surf.clearcoat * 0.9);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      });

      gl.bindFramebuffer(gl.FRAMEBUFFER,null);
      const compositeStart=performance.now();
      gl.disable(gl.BLEND);gl.useProgram(composite);gl.bindVertexArray(compositeVao);
      for(const [name,slot]of [['uPhoto','photo'],['uFloorRender','floorRender'],['uFloorMask','floorMask'],['uOccluderMask','occluderMask'],['uLightLayer','lightLayer']]) {
        gl.activeTexture(gl.TEXTURE0+tex[slot].unit);gl.bindTexture(gl.TEXTURE_2D,tex[slot].texture);
        gl.uniform1i(uComposite[name],tex[slot].unit);
      }
      gl.uniform2f(uComposite.uImageSize,sourceSize?.width||width,sourceSize?.height||height);
      gl.uniform1f(uComposite.uTexel,1/Math.max(width,height));
      gl.uniform1f(uComposite.uFeatherPx,CONTACT_DEFAULTS.featherPx);
      gl.uniform1f(uComposite.uContactShadowStrength,CONTACT_DEFAULTS.strength);
      gl.uniform1f(uComposite.uContactShadowSpread,CONTACT_DEFAULTS.spread);
      const diagnostic=surfaces.values().next().value?.config||{};
      gl.uniform1i(uComposite.uDebug,DIAGNOSTIC_RENDER?(diagnostic.diagnosticCompositeMode||(diagnostic.diagnosticUnlit?4:0)):0);
      gl.uniform1i(uComposite.uForegroundOff,DIAGNOSTIC_RENDER&&diagnostic.diagnosticForegroundOff?1:0);
      gl.drawArrays(gl.TRIANGLE_STRIP,0,4);
      releve('GPU.composite.submit',performance.now()-compositeStart);
      gl.bindVertexArray(null);
      gl.disable(gl.BLEND);
      return canvas;
    },
  };

  return shared;
}
