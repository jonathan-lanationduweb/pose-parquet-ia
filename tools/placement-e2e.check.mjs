// Placement E2E Consistency V1 — invariant checks (no browser).
//   node tools/placement-e2e.check.mjs
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { normalizeScene } from '../web/scene/schema.js';
import { checkPlacementE2E } from '../web/scene/floor-projection.js';
import { canonicalFloorPlacement, renderedFloorPlacement, placementHash, compareH, invert3, describe, E2E_TOLERANCE_PX } from '../web/scene/placement-canonical.js';
import { zoneTransform } from '../web/scene/geometry.js';

const dir = process.env.PPAI_PLACEMENT_SCENES_DIR || 'review/placement-engine-v1/scenes/new';
const scenes = fs.readdirSync(dir).filter((f) => f.endsWith('.json')).map((f) => [f.slice(0, -5), JSON.parse(fs.readFileSync(`${dir}/${f}`, 'utf8'))]).filter(([, s]) => s?.floorPlacement);
const res = { newScenes: 0, currentScenes: 0, maxPx: 0 };
for (const [sid, raw] of scenes) {
  const can = canonicalFloorPlacement(raw);
  // canonical H roundtrip: H . H^-1 = I, hash stable through a JSON roundtrip
  const P = can.H_floor_to_image, I = can.H_image_to_floor;
  const prod = [0, 1, 2].flatMap((i) => [0, 1, 2].map((j) => [0, 1, 2].reduce((a, k) => a + P[3 * i + k] * I[3 * k + j], 0)));
  const s = prod[8]; prod.forEach((v, i) => assert.ok(Math.abs(v / s - (i % 4 === 0 ? 1 : 0)) < 1e-9, `${sid}: H.H^-1 = I`));
  assert.equal(placementHash(canonicalFloorPlacement(JSON.parse(JSON.stringify(raw)))), placementHash(can), `${sid}: hash stable`);
  const scene = normalizeScene(structuredClone(raw)), zone = scene.floorZones[0], W = raw.image.width, H = raw.image.height;
  if (raw.floorPlacement.source === 'CURRENT') res.currentScenes++;
  // canonical vs renderer: same placement at the sample points (source px), same hash
  const rendered = renderedFloorPlacement(zone, W, H), c = compareH(can.H_floor_to_image, rendered.H_floor_to_image, W);
  assert.ok(c.maxReprojPx <= E2E_TOLERANCE_PX, `${sid}: reprojection ${c.maxReprojPx}`);
  assert.equal(placementHash(rendered), placementHash(can), `${sid}: renderer hash = canonical hash`);
  assert.equal(scene.placementGate.e2e, 'H_EVALUATED_EQUALS_H_RENDERED');
  // at another raster size (mobile / DPR) the same source-px placement is rendered
  const w2 = Math.round(W / 2), h2 = Math.round(H / 2), t = zoneTransform(zone, w2, h2);
  const half = t.H.map((v, i) => (i < 3 ? v * W / w2 : i < 6 ? v * H / h2 : v)).map((v, i) => (i % 3 === 0 ? v / zone.plane.meters.width : i % 3 === 1 ? v / zone.plane.meters.depth : v));
  assert.ok(compareH(can.H_floor_to_image, half, W).maxReprojPx <= E2E_TOLERANCE_PX, `${sid}: raster-size invariant`);
  res.maxPx = Math.max(res.maxPx, c.maxReprojPx); res.newScenes++;
  // PLACEMENT_PIPELINE_MISMATCH: a renderer H that drifts from the evaluated one forbids AUTO
  if (res.newScenes === 1) {
    const bad = structuredClone(scene); bad.floorZones[0].plane.canonicalH = bad.floorZones[0].plane.canonicalH.map((v, i) => (i === 0 ? v * 1.02 : v));
    checkPlacementE2E(bad);
    assert.equal(bad.placementGate.e2e, 'PLACEMENT_PIPELINE_MISMATCH');
    assert.equal(bad.geometryValidation.decision, 'MANUAL_REQUIRED');
    res.mismatchDetected = sid;
  }
}
// axis permutation (U<->V) is detected: different hash, 90 deg frame rotation
{
  const [, raw] = scenes.find(([, s]) => s.floorPlacement.source !== 'CURRENT');
  const c = canonicalFloorPlacement(raw), P = c.H_floor_to_image, swapped = [P[1], P[0], P[2], P[4], P[3], P[5], P[7], P[6], P[8]];
  assert.notEqual(placementHash(describe(swapped)), placementHash(c), 'U/V swap changes the hash');
  const cmp = compareH(P, swapped, raw.image.width);
  assert.ok(cmp.maxReprojPx > 1, 'U/V swap moves floor samples');
  // axis inversion detected too
  const flipped = [-P[0], P[1], P[2], -P[3], P[4], P[5], -P[6], P[7], P[8]];
  assert.notEqual(placementHash(describe(flipped)), placementHash(c), 'U inversion changes the hash');
  res.permutationDetected = true;
}
// user orientation acts in floor UV only: zoneTransform does not depend on any product/angle config
{
  const [, raw] = scenes.find(([, s]) => s.floorPlacement.source !== 'CURRENT');
  const scene = normalizeScene(structuredClone(raw)), z = scene.floorZones[0];
  const a = placementHash(renderedFloorPlacement(z, raw.image.width, raw.image.height));
  z.plane.rotationDeg = 37; // base orientation only rotates the pattern in floor UV
  assert.equal(placementHash(renderedFloorPlacement(z, raw.image.width, raw.image.height)), a, 'rotation does not alter H');
  res.rotationIndependent = true;
}
assert.ok(res.newScenes >= 3);
console.log(JSON.stringify(res));
console.log('placement-e2e checks: OK');
