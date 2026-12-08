import { diagnosticParam } from './dev-flags.js';
/**
 * Fine Occlusion V1 — explicit trimap + local edge solve for the existing foreground seed.
 *
 * Inputs are the SAME photo masks as the Conservative policy (polygon raster, colour-refined
 * alpha, rugs, floor coverage, master-source RGB). No camera, plane, lighting or material input:
 * the placement is frozen upstream. Nothing here creates a new object: a structure absent from
 * the seed stays absent (MISSING_FOREGROUND_SEED is a diagnosis, not something to paint over).
 *
 *   CORE          seed pixels away from the contour (or any pixel of a THIN structure): photo, never eroded
 *   UNKNOWN_EDGE  a local band whose width depends on source resolution, local thickness and
 *                 contour type: solved with object-core / floor-neighbourhood colour samples
 *   FLOOR         new parquet
 *
 * No global dilation and no blur: every outward pixel needs colour evidence or a bounded
 * per-ring prior, and the outward alpha can only decrease away from the object.
 */
export const FINE_POLICY = Object.freeze({
  thinPx: 8, // local thickness (source px) at or below which a structure is THIN
  mediumPx: 24,
  outThin: 2, outMedium: 1.5, outLarge: 1, // outward UNKNOWN width, source px
  inFrac: .35, inMax: 3, // inward UNKNOWN width = min(inMax, inFrac x thickness) source px (THIN: 0, never eroded)
  priorThin: [1, .5], priorOther: [.5], // ambiguous-colour prior per outward source-px ring
  rugRadius: 2,
  ring0Min: .5, safetyRings: 2, // minimum photo share of the first outward source-px rings unless clearly floor
  growMax: 4, // source px: an object-coloured (not floor-like) pixel connected to the object may extend it this far
  floorLike: 8, // ΔE76 to the best local floor sample under which a pixel is old floor
  minContrast: 10, // ΔE76 between the object and floor samples below which colour is ambiguous
  shadowAb: 6, // chroma distance (Lab ab) under which a darker pixel is floor in shadow
  floatingArea: 40, // source px²: below this, an isolated seed fragment gets no protection band
  thicknessWindow: 6, // source px
  maxExtraFloorRatio: .03,
});

const clamp = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x));
const LIN = new Float32Array(256);
for (let i = 0; i < 256; i++) { const c = i / 255; LIN[i] = c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4; }
const toSrgb8 = (v) => { v = clamp(v); return Math.round(255 * (v <= .0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - .055)); };
const fLab = (t) => (t > 216 / 24389 ? Math.cbrt(t) : (24389 / 27 * t + 16) / 116);

/** Distance to the nearest source pixel (approximate EDT, 2-pass, nearest-site propagation). */
function nearestSites(isSite, W, H) {
  const n = W * H, near = new Int32Array(n).fill(-1), dist = new Float32Array(n).fill(Infinity);
  for (let i = 0; i < n; i++) if (isSite(i)) { near[i] = i; dist[i] = 0; }
  const relax = (i, j, x, y) => {
    const s = near[j]; if (s < 0) return;
    const sx = s % W, sy = (s - sx) / W, d = (x - sx) * (x - sx) + (y - sy) * (y - sy);
    if (d < dist[i]) { dist[i] = d; near[i] = s; }
  };
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const i = y * W + x; if (!dist[i]) continue;
    if (x > 0) relax(i, i - 1, x, y);
    if (y > 0) { relax(i, i - W, x, y); if (x > 0) relax(i, i - W - 1, x, y); if (x < W - 1) relax(i, i - W + 1, x, y); }
  }
  for (let y = H - 1; y >= 0; y--) for (let x = W - 1; x >= 0; x--) {
    const i = y * W + x; if (!dist[i]) continue;
    if (x < W - 1) relax(i, i + 1, x, y);
    if (y < H - 1) { relax(i, i + W, x, y); if (x < W - 1) relax(i, i + W + 1, x, y); if (x > 0) relax(i, i + W - 1, x, y); }
  }
  for (let i = 0; i < n; i++) dist[i] = Math.sqrt(dist[i]);
  return { near, dist };
}

/** Separable square max filter (radius r), van Herk / Gil-Werman: O(1) per pixel. */
function maxFilter(src, W, H, r) {
  const size = 2 * r + 1;
  const pass = (get, set, len, lines) => {
    const g = new Float32Array(len + size), h = new Float32Array(len + size);
    for (let l = 0; l < lines; l++) {
      for (let i = 0; i < len + size; i++) { const v = i - r >= 0 && i - r < len ? get(l, i - r) : 0; g[i] = i % size ? Math.max(g[i - 1], v) : v; h[i] = v; }
      for (let i = len + size - 2; i >= 0; i--) if ((i + 1) % size) h[i] = Math.max(h[i], h[i + 1]);
      for (let i = 0; i < len; i++) set(l, i, Math.max(h[i], g[i + size - 1]));
    }
  };
  const tmp = new Float32Array(W * H), out = new Float32Array(W * H);
  pass((y, x) => src[y * W + x], (y, x, v) => { tmp[y * W + x] = v; }, W, H);
  pass((x, y) => tmp[y * W + x], (x, y, v) => { out[y * W + x] = v; }, H, W);
  return out;
}

export const TRIMAP = Object.freeze({ FLOOR: 0, UNKNOWN_EDGE: 128, CORE: 255 });

/**
 * Occlusion Halo V1 (flag): THIN + HIGH-confidence structures (legs, bars) get a MINIMAL outward band.
 * Measured on a recovered chair leg: the source kept around it was 0-2 source px around the seed,
 * painted by the thin rings of both policies (Conservative complexRadius 2, Fine outThin 2 + priorThin
 * [1,.5] + 2 safety rings at 50 %). MEDIUM / LARGE / RUG / low-confidence structures are unchanged.
 */
export const HALO_POLICY = Object.freeze({
  thinPx: 12, // local thickness (source px) up to which a structure is THIN for the halo policy (a leg, a bar)
  outThin: 1, // outward UNKNOWN width around a thin structure (source px): colour-solved
  priorThin: [], // no ambiguous-colour prior around a thin structure where the photo shows floor
  safetyRingsThin: 0, // no 50 % photo safety ring around a thin structure where the photo shows floor
  floorLikeAmbiguous: true, // an ambiguous pixel that IS old floor (inlier of the robust floor model) is not protected
  ambiguousFloorTol: 8, // ... only within 8 ΔE76 of the robust local floor median (dark textured floors: tol is wide)
  ambiguousFromRing: 0, // ... from this outward source-px ring on
  minContrast: 0, // ΔE76 object/floor contrast under which a thin structure keeps the current protection
  inwardFloor: true, // inside the thin seed: robust-floor-model inliers near the contour become parquet
  inwardPx: 2, // ... only within 2 source px of the seed contour; the medial ridge is always kept
  floorTolFrac: .7, // inlier = robust distance <= floorTolFrac x the model tolerance
  closePx: 2, // gaps INSIDE a fragmented thin structure (up to 2 x closePx source px) are bridged first:
              // the old 1-2 px rings were also filling them; without the bridge they would become parquet.
  conservativeThinRadius: 0, // Conservative (no colour model): ring around a thin structure, source px
  conservativeMinEdgeHits: 2, // ... only where luminance steps (of 8 neighbours) prove a real edge
});

/**
 * Occlusion Halo V1: pixels bridging the gaps of a fragmented THIN structure. A pixel is a bridge when the
 * thin seed lies on BOTH sides of it along one of 4 directions and the gap (seed to seed) is at most 2r+1
 * source px (line closing): a gap inside a leg is filled, the floor between two legs further apart is not. Never outward
 * growth. Returns a Uint8Array (1 = bridge pixel, not already seed).
 */
export function thinGapBridges(seed, thickness, width, height, k, r, thinPx, box = null) {
  const [x0, y0, x1, y1] = box || [0, 0, width - 1, height - 1];
  const R = Math.max(1, Math.round(r * k)), out = new Uint8Array(width * height);
  const thin = (x, y) => { if (x < x0 || y < y0 || x > x1 || y > y1) return false; const i = y * width + x; return seed[i] >= 128 && thickness[i] > 0 && thickness[i] <= thinPx; };
  const dirs = [[1, 0], [0, 1], [1, 1], [1, -1]];
  for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) {
    const i = y * width + x; if (seed[i] >= 128) continue;
    // Gap (seed to seed, along the line) of at most 2R+1 pixels: a + b - 1 <= 2R + 1.
    for (const [dx, dy] of dirs) {
      let a = 0, b = 0;
      for (let s = 1; s <= 2 * R + 1 && !a; s++) if (thin(x - s * dx, y - s * dy)) a = s;
      if (!a) continue;
      for (let s = 1; s <= 2 * R + 2 - a && !b; s++) if (thin(x + s * dx, y + s * dy)) b = s;
      if (b) { out[i] = 1; break; }
    }
  }
  return out;
}

/**
 * Foreground Seed Decontamination V1 (flag): a seed pixel in the INNER band of the contour may be old floor
 * absorbed by the polygon / raster. Each candidate is classified KEEP_FOREGROUND / MOVE_TO_UNKNOWN /
 * REMOVE_TO_FLOOR with the SAME colour model as Fine (robust local floor model from pixels clearly outside
 * the seed; object samples from the core / medial axis only, never from the contaminated ring).
 * Protected: the medial axis (and axisKeepPx around it), the deep core, recovered structures, bridges, rugs.
 * A pixel of a structure of consistent local width is never REMOVED (at most UNKNOWN). In doubt: UNKNOWN.
 */
export const DECON_POLICY = Object.freeze({
  bandPx: 3, // inner band examined in a THIN structure (source px from the contour), bounded by the medial axis
  thinPx: 12, // local thickness up to which a structure is THIN (same scale as HALO_POLICY)
  bandLargePx: 8, // inner band in a thicker structure: min(bandLargePx, bandLargeFrac x local thickness)
  bandLargeFrac: .4,
  axisKeepPx: 1, // pixels within this depth of the local axis depth are protected (a 6 px leg keeps >= 4 px)
  coreDepthPx: 3, // deeper than this: object core (never examined; object colour samples)
  floorRatio: 2.5, // REMOVE_TO_FLOOR: distance to the object colour > floorRatio x distance to the floor
  unknownRatio: 1.25, // MOVE_TO_UNKNOWN: distance to the object colour > unknownRatio x distance to the floor
  floorStep: 6, // FLOOR CONTINUITY growth from outside the seed: max ΔE76 step between neighbours (soft edge)
  floorDrift: 22, // ... and max ΔE76 drift from the outside floor pixel it started from (shadow darkening)
  continuityThinOnly: true, // floor continuity only into THIN structures (thick soft-edged objects: socle, cushion)
  widthWindowPx: 8, // local half-width history along the structure (source px)
  widthExcessPx: 1, // farther from the axis than the local median half-width + this: width excess
  width: true, // local width regularization (width history along the structure)
  structure: true, // structural protection: medial axis band, recovered structures, bridges
});

/** Flag: URL ?seeddecon=1|0 overrides; else the backend stamps scene.seedDecontaminationPolicy (PPAI_SEED_DECONTAMINATION_V1). */
export function seedDecontaminationEnabled(scene) {
  const q = diagnosticParam('seeddecon'); // dev=1 on a loopback host only (dev-flags.js)
  if (q === '1') return true;
  if (q === '0') return false;
  return scene?.seedDecontaminationPolicy === 'v1';
}

/** Local thickness (source px) of a binary mask: 2 x the largest inscribed radius within a window. */
export function localThickness(mask, width, height, k = 1, windowPx = FINE_POLICY.thicknessWindow, box = null) {
  const [x0, y0, x1, y1] = box || [0, 0, width - 1, height - 1];
  const W = x1 - x0 + 1, H = y1 - y0 + 1, N = W * H, B = new Uint8Array(N);
  for (let y = 0, j = 0; y < H; y++) for (let x = 0, i = (y0 + y) * width + x0; x < W; x++, j++, i++) B[j] = mask[i] >= 128 ? 1 : 0;
  const inside = nearestSites((j) => !B[j], W, H);
  const dtIn = new Float32Array(N); for (let j = 0; j < N; j++) dtIn[j] = B[j] ? inside.dist[j] : 0;
  const thick = maxFilter(dtIn, W, H, Math.max(1, Math.ceil(windowPx * k)));
  const out = new Float32Array(width * height);
  for (let y = 0, j = 0; y < H; y++) for (let x = 0, i = (y0 + y) * width + x0; x < W; x++, j++, i++) out[i] = B[j] ? 2 * thick[j] / k : 0;
  return out;
}

export function buildFineOcclusion({ coarse, refined, rug, coverage, rgba, width, height, sourceWidth = width, sourceHeight = height, policy = FINE_POLICY, probe = null, halo = null, lowConfidence = null, deconPolicy = null, seedProvenance = null }) {
  const probes = [];
  const start = performance.now(), n = width * height;
  if (coarse.length !== n || refined.length !== n || coverage.length !== n) throw Error('Occlusion dimensions differ');
  if (!rgba || rgba.length !== 4 * n) throw Error('Fine occlusion needs the master-source RGB raster');
  const k = Math.sqrt((width / sourceWidth) * (height / sourceHeight)); // raster px per source px
  const seed = new Uint8ClampedArray(n);
  for (let i = 0; i < n; i++) seed[i] = Math.max(refined[i], coarse[i] >= 224 ? 255 : coarse[i], rug?.[i] >= 128 ? 255 : 0);

  const merged = new Uint8ClampedArray(seed), confirmed = new Uint8ClampedArray(seed);
  const uncertain = new Uint8ClampedArray(n), contact = new Uint8ClampedArray(n), complexity = new Uint8ClampedArray(n);
  const trimap = new Uint8ClampedArray(n), thickness = new Uint8ClampedArray(n);
  const fgAffinity = new Uint8ClampedArray(n), floorAffinity = new Uint8ClampedArray(n);
  const component = new Int32Array(n).fill(-1);
  const decontaminated = new Uint8ClampedArray(rgba); // copy; only UNKNOWN_EDGE mixed pixels change
  for (let i = 0; i < n; i++) if (seed[i] >= 128) trimap[i] = TRIMAP.CORE;

  // Work region: the floor domain plus a margin. Objects far above the floor are left as they are.
  let x0 = width, y0 = height, x1 = -1, y1 = -1;
  for (let y = 0, i = 0; y < height; y++) for (let x = 0; x < width; x++, i++) if (coverage[i]) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; y1 = y; }
  const emptyStats = { mode: 'fine-occlusion-v1', ms: performance.now() - start, components: [], edgePixels: 0 };
  if (x1 < 0) return { confirmed, uncertain, contact, complexity, merged, trimap, thickness, fgAffinity, floorAffinity, component, decontaminated: null, components: [], stats: emptyStats };
  const margin = Math.ceil((policy.thicknessWindow + policy.outThin + 4) * k) + 2;
  x0 = Math.max(0, x0 - margin); y0 = Math.max(0, y0 - margin); x1 = Math.min(width - 1, x1 + margin); y1 = Math.min(height - 1, y1 + margin);
  const W = x1 - x0 + 1, H = y1 - y0 + 1, N = W * H, G = (j) => (y0 + ((j / W) | 0)) * width + x0 + (j % W);
  const B = new Uint8Array(N), cov = new Uint8Array(N);
  for (let y = 0, j = 0; y < H; y++) for (let x = 0, i = (y0 + y) * width + x0; x < W; x++, j++, i++) { B[j] = seed[i] >= 128 ? 1 : 0; cov[j] = coverage[i]; }
  // Occlusion Halo V1: bridge the gaps of fragmented thin structures BEFORE the edge solve (photo, CORE).
  let bridged = 0;
  const bridgeM = new Uint8Array(N);
  if (halo?.closePx > 0) {
    const box = [x0, y0, x1, y1], bridges = thinGapBridges(seed, localThickness(seed, width, height, k, policy.thicknessWindow, box), width, height, k, halo.closePx, halo.thinPx, box);
    for (let y = 0, j = 0; y < H; y++) for (let x = 0, i = (y0 + y) * width + x0; x < W; x++, j++, i++) if (bridges[i] && cov[j] && !(lowConfidence?.[i] >= 128)) { B[j] = 1; bridgeM[j] = 1; merged[i] = 255; uncertain[i] = 255; trimap[i] = TRIMAP.CORE; bridged++; }
  }

  const T = { region: Math.round(performance.now() - start) };
  // Lab + linear RGB for the region (master-source raster, never a reduced preview).
  // Computed lazily: only pixels around the contour are ever sampled.
  const L = new Float32Array(N), A = new Float32Array(N), Bb = new Float32Array(N), lin = new Float32Array(3 * N), labDone = new Uint8Array(N);
  const lab = (j) => {
    if (labDone[j]) return; labDone[j] = 1;
    const p = 4 * G(j), r = LIN[rgba[p]], g = LIN[rgba[p + 1]], b = LIN[rgba[p + 2]];
    lin[3 * j] = r; lin[3 * j + 1] = g; lin[3 * j + 2] = b;
    const X = fLab((.4124 * r + .3576 * g + .1805 * b) / .95047), Y = fLab(.2126 * r + .7152 * g + .0722 * b), Z = fLab((.0193 * r + .1192 * g + .9505 * b) / 1.08883);
    L[j] = 116 * Y - 16; A[j] = 500 * (X - Y); Bb[j] = 200 * (Y - Z);
  };
  const dE2 = (a, b) => { lab(a); lab(b); return (L[a] - L[b]) ** 2 + (A[a] - A[b]) ** 2 + (Bb[a] - Bb[b]) ** 2; };

  // Distances: inside depth (to the nearest non-seed pixel) and outside distance (to the seed).
  const inside = nearestSites((j) => !B[j], W, H), outside = nearestSites((j) => B[j], W, H);
  T.edt = Math.round(performance.now() - start);
  const dtIn = new Float32Array(N); for (let j = 0; j < N; j++) dtIn[j] = B[j] ? inside.dist[j] : 0;
  // LOCAL THICKNESS (source px): 2 x the largest inscribed radius reachable within a small window.
  const thick = maxFilter(dtIn, W, H, Math.max(1, Math.ceil(policy.thicknessWindow * k)));
  for (let j = 0; j < N; j++) thick[j] = B[j] ? 2 * thick[j] / k : 0;
  const thickAt = (j) => B[j] ? thick[j] : (outside.near[j] >= 0 ? thick[outside.near[j]] : Infinity);
  const isRug = (j) => rug?.[G(j)] >= 128;

  T.thickness = Math.round(performance.now() - start);
  // COMPONENTS at floor level: seed pixels with floor coverage at most D source px below.
  const D = Math.ceil(4 * k), domain = new Uint8Array(N);
  for (let x = 0; x < W; x++) { let last = -Infinity; for (let y = H - 1; y >= 0; y--) { const j = y * W + x; if (cov[j]) last = y; if (B[j] && last - y <= D && last >= y) domain[j] = 1; } }
  const parent = new Int32Array(N).fill(-1);
  const find = (a) => { while (parent[a] !== a) { parent[a] = parent[parent[a]]; a = parent[a]; } return a; };
  for (let j = 0; j < N; j++) if (domain[j]) parent[j] = j;
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const j = y * W + x; if (!domain[j]) continue;
    const link = (q) => { if (domain[q]) { const a = find(j), b = find(q); if (a !== b) parent[a] = b; } };
    if (x > 0) link(j - 1);
    if (y > 0) { link(j - W); if (x > 0) link(j - W - 1); if (x < W - 1) link(j - W + 1); }
  }
  const comps = new Map();
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const j = y * W + x; if (!domain[j]) continue;
    const r = find(j); let c = comps.get(r);
    if (!c) { c = { root: r, area: 0, x0: x, y0: y, x1: x, y1: y, thick: [], contact: 0, above: false, rug: 0, outer: 0, outerFloor: 0 }; comps.set(r, c); }
    c.area++; c.x0 = Math.min(c.x0, x); c.x1 = Math.max(c.x1, x); c.y0 = Math.min(c.y0, y); c.y1 = Math.max(c.y1, y);
    if (c.thick.length < 4000) c.thick.push(thick[j]);
    if (isRug(j)) c.rug++;
    if (y + 1 < H && !B[j + W] && cov[j + W]) c.contact++;
    // Continuity upwards: the seed continues above floor level (a leg under a chair, a table).
    if (y === 0 || (B[j - W] && !domain[j - W])) c.above = true;
    if (x > 0 && !B[j - 1]) { c.outer++; if (cov[j - 1]) c.outerFloor++; }
    if (x < W - 1 && !B[j + 1]) { c.outer++; if (cov[j + 1]) c.outerFloor++; }
    if (y > 0 && !B[j - W]) { c.outer++; if (cov[j - W]) c.outerFloor++; }
    if (y < H - 1 && !B[j + W]) { c.outer++; if (cov[j + W]) c.outerFloor++; }
  }
  const list = [], byRoot = new Map();
  let id = 0;
  for (const c of comps.values()) {
    c.thick.sort((a, b) => a - b);
    const med = c.thick[c.thick.length >> 1] || 0, areaSrc = c.area / (k * k), w = (c.x1 - c.x0 + 1) / k, h = (c.y1 - c.y0 + 1) / k;
    const enclosed = c.outer ? c.outerFloor / c.outer : 0;
    const floatingFragmentScore = c.above ? 0 : clamp(1.25 - areaSrc / policy.floatingArea) * clamp((enclosed - .5) / .4);
    const kind = c.rug > c.area / 2 ? 'RUG' : floatingFragmentScore >= .5 ? 'FLOATING_FRAGMENT' : med <= policy.thinPx ? 'THIN' : med <= policy.mediumPx ? 'MEDIUM' : 'LARGE';
    const out = { id: id++, kind, areaSrcPx: +areaSrc.toFixed(1), bbox: [c.x0 + x0, c.y0 + y0, c.x1 + x0, c.y1 + y0], widthSrcPx: +w.toFixed(1), heightSrcPx: +h.toFixed(1), aspect: +(h / Math.max(w, 1e-6)).toFixed(2), thicknessSrcPx: +med.toFixed(1), contactPixels: c.contact, connectedAbove: c.above, floatingFragmentScore: +floatingFragmentScore.toFixed(2), confidence: +(1 - floatingFragmentScore).toFixed(2) };
    list.push(out); byRoot.set(c.root, out);
  }
  const compOf = (j) => { const s = B[j] ? j : outside.near[j]; return s >= 0 && domain[s] ? byRoot.get(find(s)) : null; };
  for (let j = 0; j < N; j++) if (domain[j]) component[G(j)] = byRoot.get(find(j)).id;

  T.components = Math.round(performance.now() - start);
  // UNKNOWN_EDGE band widths, per pixel, from the local thickness of the nearest structure.
  // Occlusion Halo V1: a THIN, HIGH-confidence structure (not a rug, not a floating fragment) keeps a minimal band.
  const haloThin = (t, s) => Boolean(halo) && t <= halo.thinPx && s >= 0 && !isRug(s) && !(lowConfidence?.[G(s)] >= 128);
  const outBand = (t, s = -1) => (haloThin(t, s) ? halo.outThin : t <= policy.thinPx ? policy.outThin : t <= policy.mediumPx ? policy.outMedium : policy.outLarge) * k;
  // A contour drawn too wide makes the measured thickness too large: the inward band scales with it.
  const inBand = (t) => (t <= policy.thinPx ? 0 : Math.min(policy.inMax, policy.inFrac * t)) * k;
  const coreM = new Uint8Array(N), floorM = new Uint8Array(N);
  for (let j = 0; j < N; j++) {
    if (B[j]) coreM[j] = dtIn[j] > inBand(thick[j]) + .5 ? 1 : 0;
    // Floor colour samples are taken beyond the outward reach (band and bounded growth).
    else if (cov[j]) floorM[j] = outside.dist[j] > Math.max(outBand(thickAt(j), outside.near[j]), policy.growMax * k) + .5 ? 1 : 0;
  }
  const isCore = (j) => coreM[j] === 1;
  const phases = { ...T, prepare: Math.round(performance.now() - start) };

  let grown = 0, edgeCount = 0, reduced = 0, decon = 0, ambiguousCount = 0, shadowCount = 0, contactCount = 0, floatingSkipped = 0, rugBand = 0;
  const ringOf = (j) => Math.max(0, Math.ceil(outside.dist[j] / k - 1e-6) - 1); // 0 = first source-px ring
  // Robust LOCAL FLOOR MODEL: median Lab + MAD of the floor samples of a 3x3 block neighbourhood.
  // An object part missed by the seed (white sole) is an outlier of this model, never "floor".
  const BS = Math.max(4, Math.round(6 * k)), BW = Math.ceil(W / BS), fmodel = new Map();
  const buf = new Float32Array(9 * BS * BS);
  // Median by quickselect (O(n)), no allocation.
  const med = (n) => {
    let lo = 0, hi = n - 1; const kth = n >> 1;
    while (lo < hi) {
      const pivot = buf[(lo + hi) >> 1]; let i = lo, j = hi;
      while (i <= j) { while (buf[i] < pivot) i++; while (buf[j] > pivot) j--; if (i <= j) { const t = buf[i]; buf[i] = buf[j]; buf[j] = t; i++; j--; } }
      if (kth <= j) hi = j; else if (kth >= i) lo = i; else break;
    }
    return buf[kth];
  };
  const floorModel = (x, y) => {
    const bx = (x / BS) | 0, by = (y / BS) | 0, key = by * BW + bx;
    if (fmodel.has(key)) return fmodel.get(key);
    const idx = [];
    for (let yy = Math.max(0, (by - 1) * BS); yy < Math.min(H, (by + 2) * BS); yy++) for (let xx = Math.max(0, (bx - 1) * BS); xx < Math.min(W, (bx + 2) * BS); xx++) { const q = yy * W + xx; if (floorM[q]) { lab(q); idx.push(q); } }
    let m = null;
    const n = idx.length, fill = (fn) => { for (let t = 0; t < n; t++) buf[t] = fn(idx[t]); return n; };
    if (n >= 6) {
      const mL = med(fill((q) => L[q])), mA = med(fill((q) => A[q])), mB = med(fill((q) => Bb[q]));
      const mad = med(fill((q) => Math.sqrt((L[q] - mL) ** 2 + (A[q] - mA) ** 2 + (Bb[q] - mB) ** 2)));
      m = { L: mL, A: mA, B: mB, tol: Math.max(1.5 * policy.floorLike, 2.5 * mad) };
    }
    fmodel.set(key, m); return m;
  };
  const dMed = (q, m) => { lab(q); return Math.sqrt((L[q] - m.L) ** 2 + (A[q] - m.A) ** 2 + (Bb[q] - m.B) ** 2); };
  // Inlier status of a floor sample, cached per pixel against its own block model.
  const inl = new Uint8Array(N);
  const floorInlier = (q) => {
    if (!inl[q]) { const m = floorModel(q % W, (q / W) | 0); inl[q] = !m || dMed(q, m) <= m.tol ? 1 : 2; }
    return inl[q] === 1;
  };
  const solve = (j, fgM = coreM) => {
    const x = j % W, y = (j / W) | 0, t = thickAt(j);
    // Window: reaches the object core and the floor samples beyond the outward reach, no more.
    // d < 0 inside the seed. Core samples lie ~|d| away, floor samples beyond the outward reach.
    const reach = Math.max(outBand(t, B[j] ? j : outside.near[j]), policy.growMax * k), d = B[j] ? -dtIn[j] : outside.dist[j];
    const r = Math.min(9, Math.ceil(Math.max(Math.abs(d), reach + .5 - d) + 1.5 * k) + 1), lambda = 4 / (k * k), m = floorModel(x, y);
    let f = -1, fb = Infinity, g = -1, gb = Infinity;
    for (let dy = -r; dy <= r; dy++) for (let dx = -r; dx <= r; dx++) {
      const xx = x + dx, yy = y + dy; if (xx < 0 || yy < 0 || xx >= W || yy >= H) continue;
      const q = yy * W + xx;
      if (fgM[q]) { const s = dE2(j, q) + lambda * (dx * dx + dy * dy); if (s < fb) { fb = s; f = q; } }
      else if (floorM[q] && floorInlier(q)) { const s = dE2(j, q) + lambda * (dx * dx + dy * dy); if (s < gb) { gb = s; g = q; } }
    }
    if (f < 0 || g < 0) return { ok: false, f, g };
    let num = 0, den = 0, res = 0;
    for (let c = 0; c < 3; c++) { const d = lin[3 * f + c] - lin[3 * g + c]; num += (lin[3 * j + c] - lin[3 * g + c]) * d; den += d * d; }
    const a = den > 1e-9 ? clamp(num / den) : 0;
    for (let c = 0; c < 3; c++) { const p = lin[3 * g + c] + a * (lin[3 * f + c] - lin[3 * g + c]); res += (lin[3 * j + c] - p) ** 2; }
    const contrast = Math.sqrt(dE2(f, g)), dF = Math.sqrt(dE2(j, f)), dB = Math.sqrt(dE2(j, g));
    const lowContrast = contrast < policy.minContrast, thirdColour = !lowContrast && res > Math.max(.004, .25 * den);
    const ambiguous = lowContrast || thirdColour;
    // Same chroma as the floor but another luminance: floor in shadow / highlight (lighting, not object).
    const refA = m ? m.A : A[g], refB = m ? m.B : Bb[g], refL = m ? m.L : L[g];
    const sameTone = Math.hypot(A[j] - refA, Bb[j] - refB) < policy.shadowAb;
    const shadow = !B[j] && sameTone && L[j] < refL - 3 && dF > 6;
    const dm = m ? dMed(j, m) : Infinity, outlier = Boolean(m) && dm > m.tol;
    return { ok: true, a, f, g, contrast, dF, dB, ambiguous, lowContrast, thirdColour, floorLike: dB < policy.floorLike && !outlier, outlier, sameTone, shadow, dm };
  };
  const decontaminate = (j, a, s) => {
    const i = G(j), p = 4 * i;
    if (a >= .97 || a <= .03 || coverage[i] < 250) return;
    const w = clamp((a - .35) / .35);
    for (let c = 0; c < 3; c++) {
      const est = clamp((lin[3 * j + c] - (1 - a) * lin[3 * s.g + c]) / a);
      decontaminated[p + c] = toSrgb8(lin[3 * s.f + c] * (1 - w) + est * w);
    }
    decon++;
  };

  // Foreground Seed Decontamination V1 — before every other edge decision (see DECON_POLICY).
  const deconFlood = deconPolicy ? new Uint8ClampedArray(n) : null; // DEV: floor-continuity pixels
  const deconClass = deconPolicy ? new Uint8ClampedArray(n) : null; // 0 none, 64 protected, 128 keep, 192 unknown, 255 floor
  const deconStats = { candidates: 0, keep: 0, unknown: 0, floor: 0, protectedAxis: 0, protectedProvenance: 0, floorContinuity: 0, unknownToParquet: 0, widthExcess: 0, shadowLike: 0, ms: 0 };
  if (deconPolicy) {
    const t0 = performance.now(), P = deconPolicy;
    // Medial axis: seed pixels whose depth is a local maximum (8-neighbourhood).
    const ridge = new Uint8Array(N);
    for (let y = 0, j = 0; y < H; y++) for (let x = 0; x < W; x++, j++) {
      if (!B[j]) continue;
      let top = true;
      for (let dy = -1; dy <= 1 && top; dy++) for (let dx = -1; dx <= 1; dx++) {
        const xx = x + dx, yy = y + dy; if ((!dx && !dy) || xx < 0 || yy < 0 || xx >= W || yy >= H) continue;
        const q = yy * W + xx; if (B[q] && dtIn[q] > dtIn[j] + 1e-3) { top = false; break; }
      }
      if (top) ridge[j] = 1;
    }
    const axis = nearestSites((j) => ridge[j] === 1, W, H);
    const thinAt = (j) => thick[j] <= P.thinPx;
    const bandAt = (j) => (thinAt(j) ? P.bandPx : Math.min(P.bandLargePx, P.bandLargeFrac * thick[j])) * k;
    // Hard structural protection of a THIN structure: its medial axis and axisKeepPx around it.
    const thinAxisBand = (j) => { const r = axis.near[j]; return r >= 0 && thinAt(j) && (dtIn[j] >= dtIn[r] - P.axisKeepPx * k || axis.dist[j] <= P.axisKeepPx * k); };
    const examinable = (j) => B[j] && cov[j] && !isRug(j) && dtIn[j] <= bandAt(j) + .5 && !(P.structure && (thinAxisBand(j) || bridgeM[j] || (seedProvenance && seedProvenance[G(j)] === 3)));
    // FLOOR CONTINUITY: the old floor continues smoothly from outside the seed into its inner band (shadow,
    // gradual darkening: soft edge). A real object contour is a colour STEP and stops the growth.
    const flood = new Uint8Array(N), origin = new Int32Array(N).fill(-1), queue = [];
    for (let j = 0; j < N; j++) if (!B[j] && cov[j] && outside.dist[j] <= 1.5 * k) { flood[j] = 1; origin[j] = j; queue.push(j); }
    const stepMax2 = P.floorStep * P.floorStep, driftMax2 = P.floorDrift * P.floorDrift;
    for (let h = 0; h < queue.length; h++) {
      const q = queue[h], x = q % W, y = (q / W) | 0;
      for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
        const xx = x + dx, yy = y + dy; if (xx < 0 || yy < 0 || xx >= W || yy >= H) continue;
        const j = yy * W + xx; if (flood[j] || !examinable(j) || (P.continuityThinOnly && !thinAt(j))) continue;
        if (dE2(j, q) > stepMax2 || dE2(j, origin[q]) > driftMax2) continue;
        flood[j] = 2; origin[j] = origin[q]; queue.push(j);
      }
    }
    // Object colour samples: deep core or medial axis, never the contour ring nor a floor-continuity pixel.
    const objM = new Uint8Array(N);
    for (let j = 0; j < N; j++) if (B[j] && flood[j] !== 2 && (ridge[j] || dtIn[j] > P.coreDepthPx * k)) objM[j] = 1;
    // Local half-width history (thin structures): median axis depth of the axis pixels within widthWindowPx.
    const hwMed = new Float32Array(N).fill(-1), Rw = Math.ceil(P.widthWindowPx * k), tmp = [];
    const halfWidth = (r) => {
      if (hwMed[r] >= 0) return hwMed[r];
      const rx = r % W, ry = (r / W) | 0; tmp.length = 0;
      for (let yy = Math.max(0, ry - Rw); yy <= Math.min(H - 1, ry + Rw); yy++) for (let xx = Math.max(0, rx - Rw); xx <= Math.min(W - 1, rx + Rw); xx++) { const q = yy * W + xx; if (ridge[q]) tmp.push(dtIn[q]); }
      tmp.sort((a, b) => a - b); hwMed[r] = tmp.length ? tmp[tmp.length >> 1] : dtIn[r]; return hwMed[r];
    };
    // Peel from the outside only: candidates in increasing depth; a pixel may become parquet only when it
    // touches the outside floor or an already removed pixel (never a hole inside a structure).
    const order = [];
    for (let j = 0; j < N; j++) if (B[j] && cov[j] && !isRug(j) && dtIn[j] <= bandAt(j) + .5) order.push(j);
    order.sort((a, b) => dtIn[a] - dtIn[b]);
    const opened = new Uint8Array(N), strongFloor = new Uint8Array(N);
    const touchesFloor = (j) => { const x = j % W, y = (j / W) | 0; for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) { const xx = x + dx, yy = y + dy; if (xx < 0 || yy < 0 || xx >= W || yy >= H) continue; const q = yy * W + xx; if (!B[q] || opened[q]) return true; } return false; };
    for (const j of order) {
      const i = G(j);
      if (!examinable(j) || objM[j]) { deconClass[i] = 64; if (thinAxisBand(j) || objM[j]) deconStats.protectedAxis++; else deconStats.protectedProvenance++; continue; }
      deconStats.candidates++;
      const r = axis.near[j], useW = P.width && thinAt(j) && r >= 0, hw = useW ? halfWidth(r) : 0;
      const excess = useW && axis.dist[j] > hw + P.widthExcessPx * k + .01, consistent = useW && axis.dist[j] <= hw + .01;
      if (excess) deconStats.widthExcess++;
      const cont = flood[j] === 2; if (cont) deconStats.floorContinuity++;
      const s = solve(j, objM), m = floorModel(j % W, (j / W) | 0);
      let cls = 128;
      if (s.ok) {
        fgAffinity[i] = Math.round(255 * s.dB / (s.dF + s.dB + 1e-6)); floorAffinity[i] = 255 - fgAffinity[i];
        // Shadow / joint: floor chroma, darker, unlike the object (only on this suspicious band).
        const shadowLike = Boolean(m) && Math.hypot(A[j] - m.A, Bb[j] - m.B) < policy.shadowAb && L[j] < m.L - 3 && s.dF > 6;
        if (shadowLike) deconStats.shadowLike++;
        const floorEv = cont || shadowLike || (excess && Boolean(m) && s.dm <= m.tol);
        // Floor reference: for a floor-continuity pixel, the very floor it continues (its outside origin, in
        // shadow too); otherwise the robust local floor sample. Object reference: core / axis sample only.
        const dB = cont ? Math.sqrt(dE2(j, origin[j])) : s.dB, objFloor = cont ? Math.sqrt(dE2(s.f, origin[j])) : s.contrast;
        const ambiguous = objFloor < policy.minContrast;
        const floorAff = s.dF > P.floorRatio * dB, likely = s.dF > P.unknownRatio * dB;
        if (cont) { fgAffinity[i] = Math.round(255 * dB / (s.dF + dB + 1e-6)); floorAffinity[i] = 255 - fgAffinity[i]; }
        strongFloor[j] = cont && floorAff ? 1 : 0;
        if (ambiguous) cls = floorEv ? 192 : 128; // ambiguous colour (dark on dark): never FLOOR
        else if (floorEv && floorAff && !consistent) cls = 255;
        else if ((floorEv && likely) || (floorAff && Boolean(m) && s.dm <= m.tol)) cls = 192;
      }
      deconClass[i] = cls;
      if (cls === 128) { deconStats.keep++; continue; }
      if (cls === 255 && !touchesFloor(j)) cls = 192; // would open a hole: Fine decides, photo if in doubt
      deconClass[i] = cls;
      if (cls === 255) { deconStats.floor++; merged[i] = 0; confirmed[i] = 0; trimap[i] = TRIMAP.FLOOR; opened[j] = 1; continue; }
      // MOVE_TO_UNKNOWN: Fine decides with its edge solve (clean object samples). Clear floor -> parquet, a
      // two-colour mix -> unmixed alpha + decontaminated colour, anything ambiguous stays photo (no automatic 50 %).
      deconStats.unknown++;
      const u = solve(j, objM); trimap[i] = TRIMAP.UNKNOWN_EDGE; edgeCount++;
      let a = 1;
      if (u.ok && flood[j] === 2) {
        // Unmix between the object sample and the continued floor (its outside origin), linear RGB.
        const g = origin[j]; lab(g); let num = 0, den = 0, res = 0;
        for (let c = 0; c < 3; c++) { const dd = lin[3 * u.f + c] - lin[3 * g + c]; num += (lin[3 * j + c] - lin[3 * g + c]) * dd; den += dd * dd; }
        const t = den > 1e-9 ? clamp(num / den) : 1;
        for (let c = 0; c < 3; c++) res += (lin[3 * j + c] - (lin[3 * g + c] + t * (lin[3 * u.f + c] - lin[3 * g + c]))) ** 2;
        const okMix = Math.sqrt(dE2(u.f, g)) >= policy.minContrast && res <= Math.max(.004, .25 * den);
        if (okMix) { a = t < .08 ? 0 : t > .92 ? 1 : t; if (a > 0 && a < 1) u.g = g; }
      } else if (u.ok && !u.ambiguous && u.dF > P.floorRatio * u.dB) a = 0;
      else if (u.ok && !u.ambiguous && u.a < .92) a = Math.max(0, u.a);
      if (a < .5 && !touchesFloor(j)) a = 1; // no hole inside a structure
      // A THIN structure is never thinned by an UNKNOWN pixel: antialiasing only, unless the floor clearly continues.
      if (thinAt(j) && !strongFloor[j]) a = Math.max(a, .5);
      if (a < 1) { const v = Math.round(255 * a); merged[i] = v; confirmed[i] = Math.min(confirmed[i], v); if (v > 7) decontaminate(j, a, u); if (a < .5) { deconStats.unknownToParquet++; opened[j] = 1; } }
    }
    for (let j = 0; j < N; j++) if (flood[j] === 2) deconFlood[G(j)] = 255;
    deconStats.ms = +(performance.now() - t0).toFixed(1);
  }
  // Occlusion Halo V1 — INSIDE the seed of a thin, high-confidence structure. A polygon drawn 2-3 px too
  // wide carries a band of OLD FLOOR that the current policy keeps as CORE (thin = never eroded). Within
  // inwardPx of the seed contour, a pixel that is an inlier of the robust local floor model (the same
  // model as the floor samples) is old floor: parquet. The medial ridge is never removed, and an
  // object-coloured pixel never matches the floor model: the structure itself is never eroded.
  let haloEdge = 0, haloFloorInSeed = 0, haloMinimal = 0;
  if (halo?.inwardFloor) for (let j = 0; j < N; j++) {
    if (!B[j] || !cov[j] || dtIn[j] > halo.inwardPx * k + .5 || !haloThin(thick[j], j)) continue;
    const x = j % W, y = (j / W) | 0;
    let ridge = true;
    for (let dy = -1; dy <= 1 && ridge; dy++) for (let dx = -1; dx <= 1; dx++) {
      const xx = x + dx, yy = y + dy; if ((!dx && !dy) || xx < 0 || yy < 0 || xx >= W || yy >= H) continue;
      const q = yy * W + xx; if (B[q] && dtIn[q] > dtIn[j] + 1e-3) { ridge = false; break; }
    }
    if (ridge) continue;
    const m = floorModel(x, y); if (!m) continue;
    haloEdge++;
    if (dMed(j, m) <= m.tol * halo.floorTolFrac) { const i = G(j); merged[i] = 0; confirmed[i] = 0; trimap[i] = TRIMAP.UNKNOWN_EDGE; edgeCount++; haloFloorInSeed++; }
  }
  // INWARD band: never erode THIN structures; elsewhere only reduce with clear floor evidence.
  for (let j = 0; j < N; j++) {
    if (!B[j] || !cov[j] || isCore(j) || isRug(j)) continue;
    const i = G(j); trimap[i] = TRIMAP.UNKNOWN_EDGE; edgeCount++;
    const s = solve(j); if (!s.ok) continue;
    fgAffinity[i] = Math.round(255 * s.dB / (s.dF + s.dB + 1e-6)); floorAffinity[i] = 255 - fgAffinity[i];
    if (s.ambiguous) { ambiguousCount++; continue; }
    complexity[i] = Math.round(255 * clamp(1 - s.contrast / 40));
    // Inside the seed, only CLEARLY old floor is removed (a contour drawn too wide), never an ambiguous pixel.
    if (s.a < .35 && s.floorLike && s.dF > 2.5 * s.dB) { const v = Math.round(255 * s.a); if (v < merged[i]) { merged[i] = v; confirmed[i] = v; reduced++; } }
    if (merged[i] > 7 && merged[i] < 248) decontaminate(j, merged[i] / 255, s);
  }
  phases.inward = Math.round(performance.now() - start) - phases.prepare;
  // OUTWARD band, ring by ring so the alpha can only decrease away from the structure.
  const outward = [];
  for (let j = 0; j < N; j++) if (!B[j] && cov[j] && outside.near[j] >= 0 && outside.dist[j] <= Math.max(outBand(thickAt(j)), policy.growMax * k) + .5) outward.push(j);
  outward.sort((a, b) => outside.dist[a] - outside.dist[b]);
  for (const j of outward) {
    const i = G(j), x = j % W, y = (j / W) | 0, comp = compOf(j), t = thickAt(j), ring = ringOf(j);
    thickness[i] = Math.min(255, Math.round(t));
    let inward = 0;
    for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
      const xx = x + dx, yy = y + dy; if ((!dx && !dy) || xx < 0 || yy < 0 || xx >= W || yy >= H) continue;
      const q = yy * W + xx; if (B[q] || outside.dist[q] < outside.dist[j] - 1e-6) inward = Math.max(inward, merged[G(q)] / 255);
    }
    let a = 0;
    if (comp?.kind === 'FLOATING_FRAGMENT') { floatingSkipped++; a = 0; }
    else if (isRug(outside.near[j])) { a = clamp(policy.rugRadius + .5 - outside.dist[j] / k); rugBand++; }
    else {
      // Occlusion Halo V1: around a thin structure the minimal band applies where the photo decides
      // (two-colour mix), or where an ambiguous pixel is plainly old floor (robust floor-model inlier,
      // within ambiguousFloorTol). Any other ambiguous pixel (dark edge line, dark leg on dark floor)
      // keeps the current thin protection.
      const s = solve(j), thinHalo = haloThin(t, outside.near[j]) && s.ok && (!s.ambiguous || (halo.floorLikeAmbiguous && s.floorLike && !s.outlier && s.dm <= halo.ambiguousFloorTol && ring >= halo.ambiguousFromRing)) && s.contrast >= halo.minContrast;
      const inBandOut = outside.dist[j] <= (thinHalo ? halo.outThin * k : outBand(t)) + .5;
      const prior = inBandOut ? (thinHalo ? halo.priorThin : t <= policy.thinPx ? policy.priorThin : policy.priorOther)[ring] || 0 : 0;
      let mixed = false;
      if (s.ok) { fgAffinity[i] = Math.round(255 * s.dB / (s.dF + s.dB + 1e-6)); floorAffinity[i] = 255 - fgAffinity[i]; }
      if (!s.ok) { a = inBandOut ? Math.max(prior, seed[i] / 255) : 0; ambiguousCount++; }
      // OBJECT > FLOOR: clearly closer to the object core than to any floor sample (a wooden leg on a
      // wooden floor of the same hue). Checked before the shadow rule.
      else if (!s.floorLike && s.dF < .7 * s.dB) { a = 1; grown += inBandOut ? 0 : 1; }
      else if (s.shadow) { a = 0; shadowCount++; }
      // A genuine mix of object and floor colours: linear unmixing.
      else if (inBandOut && !s.ambiguous && s.a >= .08) { a = s.a > .92 ? 1 : s.a; mixed = true; complexity[i] = Math.round(255 * clamp(1 - s.contrast / 40)); }
      // Not old floor (an outlier of the robust local floor model, other chroma): a part of the
      // object the seed missed (white sole, metal ferrule). Photo, only when connected (cap below).
      else if (!s.floorLike && !s.sameTone && (s.outlier || s.thirdColour || s.dF < s.dB)) { a = 1; grown += inBandOut ? 0 : 1; }
      // Same chroma as the floor, other luminance, not object-like: floor shading; ring-0 prior only.
      else if (s.outlier && s.sameTone) { a = prior; shadowCount++; }
      else if (s.lowContrast || s.thirdColour) { a = Math.max(prior, inBandOut ? seed[i] / 255 : 0); ambiguousCount++; }
      else if (inBandOut) { a = s.a < .08 ? 0 : s.a > .92 ? 1 : s.a; mixed = true; complexity[i] = Math.round(255 * clamp(1 - s.contrast / 40)); }
      else a = 0;
      // Ring-0 safety: parquet on an object is worse than one half-mixed source pixel. The first
      // source-px ring keeps at least 50 % photo unless the pixel is clearly old floor.
      const clearlyFloor = s.ok && s.floorLike && s.dF > 2.5 * s.dB;
      if (comp?.kind !== 'FLOATING_FRAGMENT' && ring <= (thinHalo ? halo.safetyRingsThin : policy.safetyRings) - 1 && !clearlyFloor && !s.shadow) a = Math.max(a, policy.ring0Min);
      if (thinHalo) haloMinimal++;
      a = Math.min(a, inward + .15);
      if (probe?.has(i)) probes.push({ x: i % width, y: (i / width) | 0, dist: +outside.dist[j].toFixed(2), t: +t.toFixed(1), inBandOut, inward, a, s: s.ok ? { a: +s.a.toFixed(2), contrast: +s.contrast.toFixed(1), dF: +s.dF.toFixed(1), dB: +s.dB.toFixed(1), third: s.thirdColour, low: s.lowContrast, floorLike: s.floorLike, shadow: s.shadow } : null });
      if (mixed && a > 0) decontaminate(j, a, s);
    }
    const v = Math.round(255 * clamp(a));
    // UNKNOWN_EDGE = the thickness-dependent band, plus growth pixels actually accepted as object.
    if (outside.dist[j] <= outBand(t) + .5 || v > 0) { trimap[i] = TRIMAP.UNKNOWN_EDGE; edgeCount++; }
    merged[i] = v; uncertain[i] = v;
    // CONTACT ZONE: band pixel lying under its structure (object touching the floor).
    const s0 = outside.near[j], sx = s0 % W, sy = (s0 / W) | 0;
    if (y - sy >= Math.abs(x - sx) && y > sy) { contact[i] = v; contactCount++; }
  }
  for (let j = 0; j < N; j++) if (B[j]) thickness[G(j)] = Math.min(255, Math.round(thick[j]));

  // Statistics with the same meaning as the Conservative policy.
  let totalFloorArea = 0, confirmedOccluderArea = 0, uncertainProtectedArea = 0, contactProtectedArea = 0, preservedOriginalArea = 0, currentPreservedArea = 0;
  for (let i = 0; i < n; i++) {
    const f = coverage[i] / 255; if (!f) continue;
    totalFloorArea += f; confirmedOccluderArea += f * confirmed[i] / 255; uncertainProtectedArea += f * (1 - confirmed[i] / 255) * uncertain[i] / 255;
    contactProtectedArea += f * (1 - confirmed[i] / 255) * contact[i] / 255; preservedOriginalArea += f * merged[i] / 255; currentPreservedArea += f * refined[i] / 255;
  }
  const additionalPreservedArea = Math.max(0, preservedOriginalArea - currentPreservedArea), additionalPreservedRatio = additionalPreservedArea / Math.max(1, totalFloorArea);
  const budgetExceeded = additionalPreservedRatio > policy.maxExtraFloorRatio;
  const counts = list.reduce((o, c) => (o[c.kind] = (o[c.kind] || 0) + 1, o), {});
  const stats = {
    mode: 'fine-occlusion-v1', policy: { ...policy }, rasterPerSourcePx: +k.toFixed(4),
    confirmedOccluderArea, uncertainProtectedArea, contactProtectedArea, totalFloorArea, preservedOriginalArea,
    preservedOriginalRatio: preservedOriginalArea / Math.max(1, totalFloorArea), additionalPreservedArea, additionalPreservedRatio,
    sourceEquivalentAdditionalArea: additionalPreservedArea / (k * k), budgetRatio: policy.maxExtraFloorRatio, budgetExceeded,
    occlusionSafety: budgetExceeded ? 'UNRESOLVED' : additionalPreservedArea > 0 ? 'CONSERVATIVE' : 'SAFE',
    edgePixels: edgeCount, insideReduced: reduced, grownObjectPixels: grown, decontaminatedPixels: decon, ambiguousEdgePixels: ambiguousCount,
    shadowEdgePixels: shadowCount, contactPixels: contactCount, floatingFragmentBandSkipped: floatingSkipped, rugBandPixels: rugBand,
    componentCounts: counts, region: [x0, y0, x1, y1], ms: performance.now() - start, phases: { ...phases, total: Math.round(performance.now() - start) },
    halo: halo ? { policy: { ...halo }, thinSeedEdgePixels: haloEdge, oldFloorInSeedRemoved: haloFloorInSeed, bridgedPixels: bridged, minimalBandPixels: haloMinimal } : null,
    seedDecontamination: deconPolicy ? { policy: { ...deconPolicy }, ...deconStats } : null,
    probes, meaning: 'Trimap/edge diagnostics; the solve never adds an object absent from the seed (missing seeds stay missing).',
  };
  return { seed, confirmed, uncertain, contact, complexity, merged, trimap, thickness, fgAffinity, floorAffinity, component, decontaminated, components: list, deconClass, deconFlood, stats };
}

/** Flag: URL ?fineocclusion=1|0 overrides; else the backend stamps scene.occlusionPolicy (PPAI_FINE_OCCLUSION_V1). */
export function fineOcclusionEnabled(scene) {
  const q = diagnosticParam('fineocclusion'); // dev=1 on a loopback host only (dev-flags.js)
  if (q === '1') return true;
  if (q === '0') return false;
  return scene?.occlusionPolicy === 'fine-v1';
}

/** Flag: URL ?occlusionhalo=1|0 overrides; else the backend stamps scene.occlusionHaloPolicy (PPAI_OCCLUSION_HALO_V1). */
export function occlusionHaloEnabled(scene) {
  const q = diagnosticParam('occlusionhalo'); // dev=1 on a loopback host only (dev-flags.js)
  if (q === '1') return true;
  if (q === '0') return false;
  return scene?.occlusionHaloPolicy === 'v1';
}
