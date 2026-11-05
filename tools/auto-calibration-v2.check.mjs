import assert from 'node:assert/strict';
import fs from 'node:fs';
import {normalizeScene} from '../web/scene/schema.js';
import {solveAutoCalibration,manualPlacement,SCALE_STATES} from '../web/scene/auto-calibration.js';
import {placementFromAxes,placementRay} from '../web/scene/placement-solver.js';
import {dot} from '../web/scene/camera-model.js';
const s=normalizeScene(JSON.parse(fs.readFileSync('web/data/scenes/petite-piece.json','utf8'))),z=s.floorZones[0],old=z.plane.projection;
const result=solveAutoCalibration(z.plane,s.camera,s.image,old,z.mask.polygon,{lines:[],vanishingPoints:[],counts:{}});
assert.equal(result.placementQuality.state,'PLACEMENT_MANUAL_REVIEW');assert.equal(result.placementQuality.selectedCandidate,'keep-v1');assert.deepEqual(result.metric,old.metric);assert.notEqual(result.placementQuality.scaleState,'MEASURED_REFERENCE');assert.equal(result.placementQuality.calibratedProbability,false);
assert.ok(result.placementQuality.stability.score>=0);assert.equal(SCALE_STATES.length,4);
const p=old.cameraModel,w=s.image.width,h=s.image.height;
// Use a synthetic consistent horizontal horizon to isolate the public manual contract.
const options={horizon:.35,directions:[{anchor:{x:.5,y:.8},tip:{x:.2,y:.65}},{anchor:{x:.5,y:.8},tip:{x:.65,y:.65}}]};
manualPlacement(s,options);const manual=s.floorZones[0].plane.projection;
assert.ok(Math.abs(dot(manual.floorPlane.axisU,manual.floorPlane.axisV))<1e-9);assert.equal(manual.source,'manual-pinhole');assert.notDeepEqual(manual.metric,old.metric);assert.equal(manual.placementQuality.scaleState,'ASSUMED_REFERENCE');
manualPlacement(s,{...options,measuredHeightM:1.25});assert.equal(s.floorZones[0].plane.projection.cameraModel.heightM,1.25);assert.equal(s.floorZones[0].plane.projection.placementQuality.scaleState,'MEASURED_REFERENCE');assert.equal(s.placementQuality.state,'PLACEMENT_APPROXIMATE');
assert.throws(()=>manualPlacement(s,{...options,directions:[options.directions[0],options.directions[0]]}));
console.log('PASS V2: underconstraint retains prior camera and requests manual review; perturbation, explicit scale provenance; manual orthogonal pinhole changes actual metric projection');

const image=s.image,meta={...s.camera,scaleReference:null,principalPoint:{x:.5,y:.5},heightM:1.5,horizon:.28};const vps=[{x:-.8,y:.28,w:1,reliable:true,structuralCount:12},{x:.9,y:.28,w:1,reliable:true,structuralCount:12}];
const f=Math.sqrt(-((vps[0].x-.5)*(vps[1].x-.5)*image.width**2+(.28-.5)**2*image.height**2));
const truth=placementFromAxes(z.plane,meta,image,old,placementRay(vps[0],f,image.width,image.height,meta),placementRay(vps[1],f,image.width,image.height,meta),f,'synthetic-truth');
const lines=[];for(const vp of vps)for(let i=0;i<12;i++){const a=[.08+i*.075,.6+(i%3)*.1],len=Math.hypot(vp.x-a[0],vp.y-a[1]);const b=[a[0]+.12*(vp.x-a[0])/len,a[1]+.12*(vp.y-a[1])/len];lines.push({a,b,weight:.85,family:'horizontal room axis A',boundary:true});}
const recovered=solveAutoCalibration(z.plane,meta,image,old,z.mask.polygon,{lines,vanishingPoints:vps,counts:{}});
assert.notEqual(recovered.placementQuality.selectedCandidate,'keep-v1');assert.ok(recovered.placementQuality.gain>=3);assert.ok(recovered.placementQuality.lineResidualDeg<1);assert.equal(recovered.placementQuality.scaleState,'ASSUMED_REFERENCE');
console.log('PASS synthetic independent 2-VP evidence changes the camera only with meaningful stable gain:',recovered.placementQuality.selectedCandidate);
