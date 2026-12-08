/** Placement E2E Consistency V1 — trace the floor placement through every JS stage (no browser).
 *   node tools/placement-e2e.trace.mjs <scene.json> [...]
 * Stages: canonical (SceneData.floorPlacement.H) -> quad (planes.sol / zone.plane.quad) ->
 * previousMetricFloor (quad decomposition) -> solvePlacement (selected candidate) -> zoneTransform (rendered H).
 * Each stage H (floor metres -> source pixels) is compared to the canonical H:
 *   M = H_stage^-1 . H_canonical maps canonical floor coords to stage floor coords. If both describe the same
 *   plane, M is a similarity: its rotation = axis-family difference, residual = perspective difference.
 */
import fs from 'node:fs';
import { normalizeScene } from '../web/scene/schema.js';
import { previousMetricFloor } from '../web/scene/floor-projection.js';
import { zoneTransform } from '../web/scene/geometry.js';
import { squareToQuad, invert } from '../web/scene/perspective.js';

const mul = (A, B) => { const C = new Array(9).fill(0); for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) for (let k = 0; k < 3; k++) C[3 * i + j] += A[3 * i + k] * B[3 * k + j]; return C; };
const apply = (H, u, v) => { const w = H[6] * u + H[7] * v + H[8]; return [(H[0] * u + H[1] * v + H[2]) / w, (H[3] * u + H[4] * v + H[5]) / w]; };
export function compare(Hc, Hs, W, Hh) {
  // pixel reprojection of canonical floor samples through both H (same floor coords)
  const pts = [[0, 0], [1, 0], [0, 1], [1, 1], [.5, .5], [0, 2], [0, 4], [2, 4], [-1, 3]];
  const deltas = pts.map(([u, v]) => { const a = apply(Hc, u, v), b = apply(Hs, u, v); return Math.hypot(a[0] - b[0], a[1] - b[1]); });
  // frame relation: M = Hs^-1 Hc, normalised
  const M = mul(invert(Hs), Hc); const s = M[8]; for (let i = 0; i < 9; i++) M[i] /= s;
  const rot = Math.atan2(M[3] - M[1], M[0] + M[4]) * 180 / Math.PI, det = M[0] * M[4] - M[1] * M[3];
  const scale = Math.sqrt(Math.abs(det)), persp = Math.hypot(M[6], M[7]);
  const nonSim = Math.hypot(M[0] - M[4], M[1] + M[3]) / Math.max(1e-9, scale) * (det < 0 ? -1 : 1);
  // horizon lines (H^-T (0,0,1)) in normalised form
  const hz = (H) => { const I = invert(H); const l = [I[6], I[7], I[8]]; const n = Math.hypot(l[0], l[1]); return l.map((x) => x / n); };
  const hc = hz(Hc), hs = hz(Hs), yc = -(hc[0] * W / 2 + hc[2]) / hc[1], ys = -(hs[0] * W / 2 + hs[2]) / hs[1];
  // vanishing directions of U and V (image angle at the canonical origin)
  const dirAng = (H, du, dv) => { const o = apply(H, 0, 0), p = apply(H, du, dv); return Math.atan2(p[1] - o[1], p[0] - o[0]) * 180 / Math.PI; };
  return { maxReprojPx: +Math.max(...deltas).toFixed(3), reprojPx: deltas.map((d) => +d.toFixed(2)), frameRotationDeg: +rot.toFixed(2), frameScale: +scale.toFixed(4),
    framePerspective: +persp.toExponential(2), frameNonSimilarity: +nonSim.toFixed(4), reflected: det < 0, horizonYc: +yc.toFixed(2), horizonYs: +ys.toFixed(2),
    uDirDeg: [+dirAng(Hc, .3, 0).toFixed(1), +dirAng(Hs, .3, 0).toFixed(1)], vDirDeg: [+dirAng(Hc, 0, .3).toFixed(1), +dirAng(Hs, 0, .3).toFixed(1)] };
}
export function trace(raw) {
  const W = raw.image.width, Hh = raw.image.height, fp = raw.floorPlacement;
  const S = [W, 0, 0, 0, Hh, 0, 0, 0, 1];
  const out = { scene: raw.id, size: [W, Hh], placement: fp ? { status: fp.status, source: fp.source, focalPx: fp.focalPx, focalSource: fp.focalSource, decision: fp.diagnostics?.decision } : null, stages: {} };
  if (!fp?.H_floor_to_image) { out.stages.note = 'no FloorPlacement (CURRENT path)'; }
  const Hc = fp?.H_floor_to_image ? mul(S, fp.H_floor_to_image) : null;
  const sol = raw.planes?.sol || raw.floorZones?.[0]?.plane;
  // Stage 1: quad written by the engine (unit square of side meters)
  const q = sol.quad.map((p) => ({ x: p.x * W, y: p.y * Hh }));
  const Hq0 = squareToQuad(q), mW = sol.meters.width, mD = sol.meters.depth;
  const Hq = Hq0.map((v, i) => (i % 3 === 0 ? v / mW : i % 3 === 1 ? v / mD : v));
  if (Hc) out.stages['1-quad'] = compare(Hc, Hq, W, Hh);
  // Stage 2: previousMetricFloor (legacy decomposition of the quad with the declared focal)
  const prev = previousMetricFloor(sol, raw.camera, raw.image);
  if (Hc && prev.metric) out.stages['2-previousMetricFloor'] = { ...compare(Hc, prev.metric, W, Hh), focal: prev.cameraModel.focalLength, focalSource: prev.source, shear: +prev.shear.toFixed(4) };
  else out.stages['2-previousMetricFloor'] = { status: prev.status, reason: prev.reason };
  // Stage 3+4: full schema path (installMetricProjection -> solvePlacement) and the renderer transform
  const scene = normalizeScene(structuredClone(raw)), zone = scene.floorZones[0], p = zone.plane.projection;
  const sel = p?.placementQuality?.selectedCandidate;
  const zt = zoneTransform(zone, W, Hh);
  if (Hc && zt) {
    // zoneTransform H is in unit-square coords of the plane (u in [0,1] = width metres): back to metres
    const Hr = zt.H.map((v, i) => (i % 3 === 0 ? v / zone.plane.meters.width : i % 3 === 1 ? v / zone.plane.meters.depth : v));
    out.stages['3-solvePlacement->zoneTransform (rendered)'] = { ...compare(Hc, Hr, W, Hh), selectedCandidate: sel, focal: p.cameraModel?.focalLength, status: p.status,
      candidates: (p.placementQuality?.candidates || []).map((c) => ({ id: c.id, value: +c.value?.toFixed?.(1), selected: c.selected, focal: +c.cameraModel?.focalLength?.toFixed?.(1) })) };
  } else out.stages['3-rendered'] = { status: p?.status, reason: p?.reason, zt: Boolean(zt) };
  out.decision = scene.geometryValidation?.decision;
  return out;
}
if (process.argv[1].endsWith('placement-e2e.trace.mjs')) {
  const res = process.argv.slice(2).map((f) => trace(JSON.parse(fs.readFileSync(f, 'utf8'))));
  console.log(JSON.stringify(res, null, 1));
}
