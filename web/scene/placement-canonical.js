/**
 * Placement E2E Consistency V1 — ONE canonical floor placement, hashed and compared at every stage.
 *
 * CanonicalFloorPlacement (source pixels):
 *   H_floor_to_image : floor metres (u, v, 1) -> source pixels (x, y, 1), row-major, normalised (H[8] = 1)
 *   H_image_to_floor : its inverse (same normalisation)
 *   floorAxisU/V     : image vanishing directions of the floor U / V axes (homogeneous, unit norm)
 *   horizonLine      : H^-T (0,0,1), unit (a, b) normal
 *   floorOrigin      : image of floor (0, 0)
 * The hash covers exactly these numbers after normalisation and rounding (1e-6 relative), so two
 * stages with the same placement have the same hash whatever their JSON layout.
 */
import { zoneTransform } from './geometry.js';

const mul = (A, B) => { const C = new Array(9).fill(0); for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) for (let k = 0; k < 3; k++) C[3 * i + j] += A[3 * i + k] * B[3 * k + j]; return C; };
export function invert3(m) {
  const [a, b, c, d, e, f, g, h, i] = m, A = e * i - f * h, B = -(d * i - f * g), C = d * h - e * g, det = a * A + b * B + c * C;
  if (!Number.isFinite(det) || Math.abs(det) < 1e-18) return null;
  return [A, -(b * i - c * h), b * f - c * e, B, a * i - c * g, -(a * f - c * d), C, -(a * h - b * g), a * e - b * d].map((x) => x / det);
}
export const applyH = (H, u, v) => { const w = H[6] * u + H[7] * v + H[8]; return [(H[0] * u + H[1] * v + H[2]) / w, (H[3] * u + H[4] * v + H[5]) / w]; };
const norm9 = (H) => { const s = H[8] || Math.hypot(...H); return H.map((x) => x / s); };
const unit = (v) => { const n = Math.hypot(...v) || 1; return v.map((x) => x / n); };

/** Canonical placement from SceneData.floorPlacement (normalised image coords) -> source pixels. */
export function canonicalFloorPlacement(scene) {
  const fp = scene?.floorPlacement, W = scene?.image?.width, Hh = scene?.image?.height;
  if (!fp?.H_floor_to_image || !(W > 0 && Hh > 0)) return null;
  const H = norm9(mul([W, 0, 0, 0, Hh, 0, 0, 0, 1], fp.H_floor_to_image));
  return describe(H, {
    provenance: { source: fp.source, status: fp.status, version: fp.version, focalSource: fp.focalSource },
    confidences: { perspective: fp.perspectiveConfidence, orientation: fp.orientationConfidence, scale: fp.scaleConfidence, boundary: fp.floorBoundaryConfidence, cameraPhysical: fp.cameraPhysicalConfidence },
  });
}
/** Placement exactly consumed by the renderer for a zone (zoneTransform, then metres). */
export function renderedFloorPlacement(zone, width, height) {
  const t = zoneTransform(zone, width, height);
  if (!t) return null;
  const H = t.H.map((v, i) => (i % 3 === 0 ? v / zone.plane.meters.width : i % 3 === 1 ? v / zone.plane.meters.depth : v));
  return describe(norm9(H), { provenance: { stage: 'renderer', direct: Boolean(zone.plane.canonicalH), projection: zone.plane.projection?.placementQuality?.version || zone.plane.projection?.version, selectedCandidate: zone.plane.projection?.placementQuality?.selectedCandidate } });
}
export function describe(H, extra = {}) {
  const inv = invert3(H), Hn = norm9(H), In = inv ? norm9(inv) : null;
  const hz = inv ? unit([inv[6], inv[7], inv[8]].slice(0, 2)).concat([0]) : null;
  if (hz && inv) { const n = Math.hypot(inv[6], inv[7]); hz[0] = inv[6] / n; hz[1] = inv[7] / n; hz[2] = inv[8] / n; }
  return { H_floor_to_image: Hn, H_image_to_floor: In, floorAxisU: unit([H[0], H[3], H[6]]), floorAxisV: unit([H[1], H[4], H[7]]), horizonLine: hz, floorOrigin: applyH(Hn, 0, 0), ...extra };
}
/** FNV-1a over the geometric numbers, rounded to 1e-6 relative. */
export function placementHash(p) {
  if (!p) return null;
  const nums = [...p.H_floor_to_image, ...(p.H_image_to_floor || []), ...(p.horizonLine || []), ...p.floorAxisU, ...p.floorAxisV, ...p.floorOrigin];
  const scale = Math.max(1e-12, ...nums.map(Math.abs));
  let h = 2166136261;
  for (const x of nums) { const s = (Math.round((x / scale) * 1e6) / 1e6 + 0).toFixed(6); for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619); }
  return (h >>> 0).toString(16).padStart(8, '0');
}
/** Reprojection of floor samples (metres) through both placements + frame relation. */
export const SAMPLE_POINTS = [[0, 0], [1, 0], [0, 1], [1, 1], [.5, .5], [0, 2], [0, 4], [2, 4], [-1, 3], [3, 8]];
export function compareH(Ha, Hb, width) {
  const deltas = SAMPLE_POINTS.map(([u, v]) => { const a = applyH(Ha, u, v), b = applyH(Hb, u, v); return Math.hypot(a[0] - b[0], a[1] - b[1]); });
  const Ib = invert3(Hb), M = Ib ? norm9(mul(Ib, Ha)) : null;
  const rot = M ? Math.atan2(M[3] - M[1], M[0] + M[4]) * 180 / Math.PI : null;
  const hzY = (H) => { const I = invert3(H); return I ? -(I[6] * width / 2 + I[8]) / I[7] : null; };
  const angle = (H, du, dv) => { const o = applyH(H, 0, 0), p = applyH(H, du, dv); return Math.atan2(p[1] - o[1], p[0] - o[0]) * 180 / Math.PI; };
  const famDiff = (a, b) => { let d = Math.abs(a - b) % 180; return Math.min(d, 180 - d); };
  const ua = angle(Ha, .3, 0), va = angle(Ha, 0, .3), ub = angle(Hb, .3, 0), vb = angle(Hb, 0, .3);
  // axis-family difference at the canonical origin: best matching of {U,V} families, in image degrees
  const family = Math.min(Math.max(famDiff(ua, ub), famDiff(va, vb)), Math.max(famDiff(ua, vb), famDiff(va, ub)));
  return { maxReprojPx: Math.max(...deltas), reprojPx: deltas, frameRotationDeg: rot, horizonYa: hzY(Ha), horizonYb: hzY(Hb), axisFamilyDiffDeg: family, uDeg: [ua, ub], vDeg: [va, vb] };
}
/** Numerical tolerance of the E2E invariant (source pixels, all sample points). */
export const E2E_TOLERANCE_PX = 0.05;
