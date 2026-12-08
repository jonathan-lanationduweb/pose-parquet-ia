/** Placement V3: real manual edit, serialised session restore, canonical/render equality. */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {normalizeScene} from '../web/scene/schema.js';
import {confirmPlacement,placementGuides,capturePlacement,restorePlacement} from '../web/scene/placement-state.js';
import {canonicalFloorPlacement,renderedFloorPlacement,placementHash,compareH} from '../web/scene/placement-canonical.js';
const raw=JSON.parse(fs.readFileSync('review/placement-engine-v1/scenes/new/bureau-vide.json'));
const s=normalizeScene(structuredClone(raw));
const initial=placementHash(renderedFloorPlacement(s.floorZones[0],s.image.width,s.image.height));
const guides=placementGuides(s);guides.horizon-=.01;
confirmPlacement(s,{edited:true,guides,scale:1.1});
const edited=renderedFloorPlacement(s.floorZones[0],s.image.width,s.image.height);
assert.notEqual(placementHash(edited),initial);
const saved=JSON.parse(JSON.stringify(capturePlacement(s)));
// A stale saved diagnostic hash must never override restored geometry.
saved.canonicalPlacements[0].canonicalPlacementHash='deadbeef';
saved.placementGate.canonicalPlacementHash='deadbeef';
const fresh=normalizeScene(structuredClone(raw));
assert.equal(restorePlacement(fresh,saved),true);
const restored=renderedFloorPlacement(fresh.floorZones[0],fresh.image.width,fresh.image.height);
assert.ok(compareH(edited.H_floor_to_image,restored.H_floor_to_image,fresh.image.width).maxReprojPx<.05,'manual H survives fresh-scene restore');
assert.ok(fresh.floorZones[0].plane.canonicalH,'restored manual H is active canonical');
assert.equal(placementHash(canonicalFloorPlacement(fresh)),placementHash(restored));
assert.equal(fresh.placementGate.selectedPlacementSource,'MANUAL');
assert.equal(fresh.manualAdjustment.edited,true);
assert.equal(fresh.placementScale,1.1);
const before=placementHash(restored);fresh.floorZones[0].plane.rotationDeg=37;
assert.equal(placementHash(renderedFloorPlacement(fresh.floorZones[0],fresh.image.width,fresh.image.height)),before);
// A production query cannot disable canonical transport. The debug route remains available.
globalThis.location={hostname:'example.com',search:'?canonicalplacement=0'};
assert.ok(normalizeScene(structuredClone(raw)).floorZones[0].plane.canonicalH);
globalThis.location={hostname:'example.com',search:'?dev=1&canonicalplacement=0&renderer=legacy'};
assert.ok(normalizeScene(structuredClone(raw)).floorZones[0].plane.canonicalH);
globalThis.location={hostname:'127.0.0.1',search:'?dev=1&canonicalplacement=0'};
assert.ok(!normalizeScene(structuredClone(raw)).floorZones[0].plane.canonicalH);
delete globalThis.location;
console.log('placement-safe-gating-v3: manual edit/restore/JSON/rotation/DEV checks OK');
