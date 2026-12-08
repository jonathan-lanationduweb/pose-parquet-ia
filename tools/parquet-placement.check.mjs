import assert from 'node:assert/strict';import fs from 'node:fs';
import{metricFloor,previousMetricFloor}from'../web/scene/floor-projection.js';
import{normalizeScene}from'../web/scene/schema.js';import{projectionRuntime}from'../web/scene/metric-runtime.js';
const raw=JSON.parse(fs.readFileSync('review/parquet-placement/thin-legs/new.json','utf8'));
const s=normalizeScene(raw),p=s.floorZones[0].plane.projection,rt=projectionRuntime(s.floorZones[0].plane,raw.image.width,raw.image.height);
assert.match(p.placementQuality.selectedCandidate,/vp-single/);assert.ok(p.placementQuality.meanDirectionErrorDeg<1e-8);assert.ok(p.placementQuality.previousValue<p.placementQuality.value-10);
for(const pixel of[{x:550,y:550},{x:750,y:680}]){const hit=rt.camera.pixelToFloor(pixel,rt.floor),back=rt.camera.project(hit);assert.ok(Math.hypot(back.x-pixel.x,back.y-pixel.y)<1e-6);}
for(const [w,h]of[[1440,900],[390,844],[780,1688]]){const r=projectionRuntime(s.floorZones[0].plane,w,h);const pixel={x:w*.6,y:h*.85};const q=r.floor.pixelToFloorLocal(pixel,r.camera);const source=rt.floor.pixelToFloorLocal({x:raw.image.width*.6,y:raw.image.height*.85},rt.camera);assert.ok(Math.hypot(q.u-source.u,q.v-source.v)<1e-6);}
const cropped=JSON.parse(fs.readFileSync('web/data/scenes/chambre-parisienne.json','utf8'));const c=normalizeScene(cropped),cp=c.floorZones[0].plane.projection;
assert.equal(c.camera.principalPoint.x,cropped.camera.principalPoint.x);assert.equal(cp.cameraModel.principalPoint.x,cropped.camera.principalPoint.x*cropped.image.width);
assert.ok(c.camera.vanishingPoints.some(p=>p.role?.includes('chevron')));assert.ok(cp.placementQuality.meanDirectionErrorDeg<1e-6);
const bedroom=normalizeScene(JSON.parse(fs.readFileSync('review/parquet-placement/plant/new.json','utf8')));
assert.ok(bedroom.floorZones[0].plane.projection.cameraModel.horizon<0);assert.notEqual(bedroom.geometryValidation.status,'failed');
const plane=s.floorZones[0].plane;const first=metricFloor(plane,s.camera,s.image,plane.mask?.polygon||s.floorZones[0].mask.polygon),again=metricFloor(plane,s.camera,s.image,s.floorZones[0].mask.polygon);assert.equal(first,again);
console.log('PASS placement: measured single VP recovered; source projection/inverse/DPR invariant; cropped principal point preserved; texture VPs separated; negative horizon; cache reused');
