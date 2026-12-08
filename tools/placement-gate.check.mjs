/** Placement Engine V1 — front gate checks (Node):  node tools/placement-gate.check.mjs
 * camera physical fail + projective success -> renders (PHYSICAL_CAMERA_UNCERTAIN);
 * projective failure -> still blocked; flag OFF (no floorPlacement) -> unchanged. */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {applyProjectiveGate, PHYSICAL_ONLY_REASONS} from '../web/scene/floor-projection.js';
import {zoneTransform} from '../web/scene/geometry.js';

const zone = (failures, projectionStatus = 'APPROXIMATE') => ({
  plane: {quad: [{x: .3, y: .5}, {x: .7, y: .5}, {x: .9, y: .95}, {x: .1, y: .95}], meters: {width: 2, depth: 2}, projection: {status: projectionStatus, reason: 'camera-plane-disagreement'}},
  geometryValidation: {status: failures.length ? 'failed' : 'reliable', failures, reasons: [...failures]},
});
const scene = (zones, fp) => ({floorZones: zones, floorPlacement: fp, image: {width: 1000, height: 800},
  geometryValidation: {status: zones.some(z => z.geometryValidation.status === 'failed') ? 'failed' : 'reliable', reasons: zones.flatMap(z => z.geometryValidation.reasons)}});
const fp = status => ({status, source: 'FUSION'});

// 1. physical camera fails, projective placement reliable -> render, honestly labelled
let s = applyProjectiveGate(scene([zone(['architectural_directions_mismatch'])], fp('PROJECTIVE_ONLY')));
assert.equal(s.geometryValidation.status, 'degraded');
assert.equal(s.geometryValidation.decision, 'PROJECTIVE_AUTO_RENDER');
assert.ok(s.geometryValidation.reasons.includes('PHYSICAL_CAMERA_UNCERTAIN'));
assert.equal(s.geometryValidation.cameraPhysics, 'UNCERTAIN');
// 2. projective failure stays a failure, even with a placement
for (const r of ['scale_depth_jump', 'foreground_scale_explosion', 'floor_not_visible', 'scale_non_monotonic']) {
  s = applyProjectiveGate(scene([zone(['architectural_directions_mismatch', r])], fp('AUTO_HIGH')));
  assert.equal(s.geometryValidation.status, 'failed', r);
  assert.ok(!PHYSICAL_ONLY_REASONS.has(r));
}
// 3. placement not reliable enough -> unchanged
s = applyProjectiveGate(scene([zone(['architectural_directions_mismatch'])], fp('MANUAL_RECOMMENDED')));
assert.equal(s.geometryValidation.status, 'failed');
// 4. flag OFF: no floorPlacement -> strictly unchanged
const off = scene([zone(['architectural_directions_mismatch'])], null);
const before = JSON.stringify(off);
assert.equal(JSON.stringify(applyProjectiveGate(off)), before);
// 5. metric decomposition failed but projective placement reliable -> renders from the quad only
const z = zone(['camera-plane-disagreement'], 'NEEDS_MANUAL_GEOMETRY');
assert.equal(zoneTransform(z, 1000, 800), null, 'without the projective flag the zone is not drawn');
s = applyProjectiveGate(scene([z], fp('AUTO_MEDIUM')));
assert.equal(z.projectiveOnly, true);
const t = zoneTransform(z, 1000, 800);
assert.ok(t && t.H.every(Number.isFinite), 'projective-only zone renders from its quad');
// 6. product switch: the placement never depends on the material (no material input exists)
assert.equal(zoneTransform.length, 3);
// 7. no scene id in the gate logic
const ids = JSON.parse(fs.readFileSync('web/data/rooms.json', 'utf8')).scenes.map(x => x.id);
for (const f of ['web/scene/floor-projection.js', 'web/scene/geometry.js']) {
  const text = fs.readFileSync(f, 'utf8');
  for (const id of ids) assert.ok(!new RegExp(`\\b${id}\\b`).test(text), `${id} in ${f}`);
}
console.log('placement gate checks: ok');
