import assert from 'node:assert/strict';import fs from 'node:fs';
import {normalizeScene} from '../web/scene/schema.js';
import {initializePlacement,confirmPlacement,capturePlacement,restorePlacement,placementGuides,enableAutomaticPreview} from '../web/scene/placement-state.js';
const raw=JSON.parse(fs.readFileSync('web/data/scenes/petite-piece.json','utf8')),scene=normalizeScene(raw);
scene.placementQuality.state='PLACEMENT_APPROXIMATE';initializePlacement(scene);assert.equal(scene.placementResolved,false);
const initial=structuredClone(scene.floorZones.map(z=>z.plane.projection.metric)),camera=structuredClone(scene.camera),guides=placementGuides(scene);
confirmPlacement(scene,{guides,edited:false,scale:1.2});assert.equal(scene.placementResolved,true);assert.deepEqual(scene.floorZones.map(z=>z.plane.projection.metric),initial);assert.deepEqual(scene.camera,camera);assert.equal(scene.placementScale,1.2);assert.equal(scene.placementQuality.metricAccuracyMeasured,false);assert.equal(scene.manualAdjustment.provenance,'user-visual-confirmation');
const saved=capturePlacement(scene),reopened=normalizeScene(raw);assert.equal(restorePlacement(reopened,saved),true);assert.equal(reopened.placementResolved,true);assert.deepEqual(reopened.camera,scene.camera);assert.deepEqual(reopened.manualAdjustment,scene.manualAdjustment);assert.equal(reopened.placementScale,1.2);
const wrong=normalizeScene(raw);wrong.image.width++;assert.equal(restorePlacement(wrong,saved),false);
const prior=structuredClone(scene);assert.throws(()=>confirmPlacement(scene,{guides:{...guides,directions:[guides.directions[0],guides.directions[0]]},edited:true}));assert.deepEqual(scene,prior,'rejected confirmation must be atomic');assert.throws(()=>confirmPlacement(scene,{scale:20}));assert.deepEqual(scene,prior);
const high=normalizeScene(raw);high.placementQuality.state='PLACEMENT_HIGH_CONFIDENCE';initializePlacement(high);assert.equal(high.placementResolved,true);
const unknown=normalizeScene(raw);unknown.placementQuality={state:'PLACEMENT_MANUAL_REVIEW'};initializePlacement(unknown);assert.equal(unknown.placementResolved,false);
console.log('PASS V3 state: explicit approval gate, unchanged initial geometry, source-space guide initialization, physical scale separate, atomic rejection, photo cache and high-confidence auto path');

const plausible=normalizeScene(raw);plausible.camera.scaleReference={state:'PLAUSIBLE_REFERENCE',provenance:'unmeasured standard door'};confirmPlacement(plausible,{guides:placementGuides(plausible),edited:true});assert.equal(plausible.floorZones[0].plane.projection.placementQuality.scaleState,'PLAUSIBLE_REFERENCE');console.log('PASS V3: a plausible reference never becomes measured merely by visual confirmation');

const auto=normalizeScene(raw);initializePlacement(auto);const autoGeometry=structuredClone(auto.floorZones);assert.equal(enableAutomaticPreview(auto),true);assert.deepEqual(auto.floorZones,autoGeometry);assert.equal(auto.manualAdjustment,null);assert.equal(auto.placementQuality.resolvedBy,'automatic-preview');assert.equal(auto.placementQuality.metricAccuracyMeasured,false);
const invalid=normalizeScene(raw);initializePlacement(invalid);invalid.geometryValidation={status:'failed'};assert.equal(enableAutomaticPreview(invalid),false);assert.equal(invalid.placementResolved,false);
console.log('PASS automatic preview preserves geometry, never fabricates human approval, rejects invalid geometry');
