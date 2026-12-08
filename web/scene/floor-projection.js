import { diagnosticParam } from './dev-flags.js';
import {solvePlacement} from './placement-solver.js';
import { projectionRuntime } from './metric-runtime.js';
import { validateGeometry } from './geometry-validation.js';
import { CameraModel } from './camera-model.js';
import { FloorPlane } from './floor-plane.js';
/** One calibrated pinhole camera and an orthonormal metric ground plane.
 * The homography below is K [axisU axisV origin], not a second image warp.
 * Camera height is an explicit assumption, never a measured room dimension.
 */
import { squareToQuad, invert, apply } from './perspective.js';
import { canonicalFloorPlacement, renderedFloorPlacement, compareH, placementHash, E2E_TOLERANCE_PX } from './placement-canonical.js';
export const GEOMETRY_VERSION = 'floor-projection-metric@1';
/* Placement Engine V1: reasons that only say the PHYSICAL pinhole camera is uncertain. When the
   analysis supplies a reliable projective FloorPlacement, these no longer block the render
   (PHYSICAL_CAMERA_UNCERTAIN). Projective failures (scale jumps, explosion, floor not visible,
   floor facing camera, coverage collapse) still block. */
export const PHYSICAL_ONLY_REASONS = new Set(['architectural_directions_mismatch','horizon_reprojection_mismatch',
 'camera_height_implausible','visible_floor_width_implausible','camera_estimate_approximate','horizon_not_measured',
 'architecture_not_measured','placement_quality_low','camera-plane-disagreement','implausible-focal','implausible-horizon']);
export const PROJECTIVE_CLASSES = new Set(['AUTO_HIGH','AUTO_MEDIUM','PROJECTIVE_ONLY']);
/** Physical gate kept; its consequence changes only with a reliable projective placement. */
export function applyProjectiveGate(scene){
 const fp=scene.floorPlacement;if(!fp||!PROJECTIVE_CLASSES.has(fp.status)||!scene.geometryValidation)return scene;
 let projective=false;
 for(const zone of scene.floorZones){
  const v=zone.geometryValidation;if(!v||v.status!=='failed')continue;
  const blocking=(v.failures||[zone.plane.projection?.reason]).filter(Boolean).filter(r=>!PHYSICAL_ONLY_REASONS.has(r));
  const reasons=v.reasons||[];
  if(blocking.length)continue;
  v.status='degraded';v.decision='PROJECTIVE_AUTO_RENDER';v.reasons=[...new Set([...reasons,'PHYSICAL_CAMERA_UNCERTAIN'])];
  if(zone.plane.projection?.status==='NEEDS_MANUAL_GEOMETRY')zone.projectiveOnly=true;projective=true;
 }
 if(projective){const vs=scene.floorZones.map(z=>z.geometryValidation);
  scene.geometryValidation={...scene.geometryValidation,status:vs.some(v=>v.status==='failed')?'failed':'degraded',reasons:[...new Set(vs.flatMap(v=>v.reasons||[]))],
   decision:vs.some(v=>v.status==='failed')?'MANUAL_REQUIRED':'PROJECTIVE_AUTO_RENDER',cameraPhysics:'UNCERTAIN',placement:{status:fp.status,source:fp.source}};}
 return scene;
}
const dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0);
const mul=(a,s)=>a.map(v=>v*s);
const sub=(a,b)=>a.map((v,i)=>v-b[i]);
const unit=a=>mul(a,1/Math.hypot(...a));
const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const column=(m,i)=>[m[i],m[i+3],m[i+6]];
export function previousMetricFloor(plane,camera={},image={}) {
 const width=image.width,height=image.height;
 const fail=reason=>({version:GEOMETRY_VERSION,status:'NEEDS_MANUAL_GEOMETRY',reason});
 if(!(width>0&&height>0))return fail('missing-image-dimensions');
 const H=squareToQuad(plane.quad.map(p=>({x:p.x*width,y:p.y*height})));
 if(!H)return fail('degenerate-plane');
 // Convert the legacy unit-square homography to metres before decomposition.
 const old=H.map((v,i)=>i%3===0?v/plane.meters.width:i%3===1?v/plane.meters.depth:v);
 let focal=camera.focalPx;
 if(!(focal>0)&&camera.fovDeg>0&&camera.fovDeg<170)focal=width/(2*Math.tan(camera.fovDeg*Math.PI/360));
 const cx=width/2,cy=height/2;
 // The two columns encode the plane VPs even when the metadata lost focalPx.
 const a=column(old,0),b=column(old,1);
 const inferred=-((a[0]-cx*a[2])*(b[0]-cx*b[2])+(a[1]-cy*a[2])*(b[1]-cy*b[2]))/(a[2]*b[2]);
 let source='declared';
 if(!(focal>0)){focal=inferred>0?Math.sqrt(inferred):width*.7;source=inferred>0?'plane-orthogonality':'prior';}
 if(!(focal>width*.2&&focal<width*3))return fail('implausible-focal');
 const unproject=p=>[(p[0]-cx*p[2])/focal,(p[1]-cy*p[2])/focal,p[2]];
 let u=unit(unproject(a)),v0=unit(unproject(b));
 const shear=dot(u,v0);
 if(!Number.isFinite(shear)||Math.abs(shear)>.25)return fail('camera-plane-disagreement');
 // Symmetric orthogonalization, avoiding a preferred material/pattern axis.
 const diagonal=unit(u.map((x,i)=>x+v0[i])),anti=unit(sub(u,v0));
 u=mul(diagonal.map((x,i)=>x+anti[i]),Math.SQRT1_2);
 const v=mul(sub(diagonal,anti),Math.SQRT1_2);
 let normal=unit(cross(u,v));if(normal[1]<0)normal=mul(normal,-1);
 const heightM=Number.isFinite(camera.heightM)?camera.heightM:1.5;
 if(heightM<=0)return fail('invalid-camera-height');
 const oldOrigin=unproject(column(old,2)),distance=dot(normal,oldOrigin);
 if(!(distance>1e-8))return fail('plane-behind-camera');
 const origin=mul(oldOrigin,heightM/distance);
 const centralCamera=new CameraModel({imageWidth:width,imageHeight:height,fx:focal,fy:focal,cx,cy,heightM:heightM});
 const centralFloor=new FloorPlane({origin,axisU:u,axisV:v,normal,widthMeters:plane.meters.width,depthMeters:plane.meters.depth});
 const metric=centralCamera.floorHomography(centralFloor),inverse=invert(metric);
 if(!inverse)return fail('singular-projection');
 const cu=centralCamera.homogeneousDirection(u),cv=centralCamera.homogeneousDirection(v);
 const horizonY=centralCamera.horizonAt(cx,centralFloor); if(!Number.isFinite(horizonY)||horizonY>height*.85||horizonY< -height*.25)return fail('implausible-horizon');
 const project=(x,y)=>apply(metric,x,y);
 const atPixel=(x,y)=>apply(inverse,x,y);
 const widthAt=(x,y,plank=.09)=>{
  const q=atPixel(x,y),p=project(q.x,q.y),pu=project(q.x+plank,q.y),pv=project(q.x,q.y+plank);
  return {u:Math.hypot(pu.x-p.x,pu.y-p.y),v:Math.hypot(pv.x-p.x,pv.y-p.y)};
 };
 // Uniform samples below the horizon; reject poles or nonphysical scale jumps.
 const samples=[.2,.55,.9].map(k=>{const y=horizonY+(height-horizonY)*k;return {y,...widthAt(cx,y)};});
 const ratios=['u','v'].flatMap(axis=>samples.slice(1).map((s,i)=>s[axis]/samples[i][axis]));
 if(samples.some(s=>!Number.isFinite(s.u+s.v)||Math.max(s.u,s.v)>width*.3)||ratios.some(r=>r<.8||r>12))return fail('scale-sanity');
 const unitH=metric.map((x,i)=>i%3===0?x*plane.meters.width:i%3===1?x*plane.meters.depth:x);
 const confidence=source==='prior'||Math.abs(shear)>.05||!camera.heightM?'APPROXIMATE':'CALIBRATED_ASSUMED_SCALE';
 return {version:GEOMETRY_VERSION,imageWidth:width,imageHeight:height,status:confidence,source,assumedScale:true,legacyAxisScale:[Math.hypot(...unproject(a))*heightM/distance,Math.hypot(...unproject(b))*heightM/distance],shear,
  cameraModel:{projection:'pinhole',focalLength:focal,principalPoint:{x:cx,y:cy},position:[0,0,0],rotation:[1,0,0,0,1,0,0,0,1],heightM,horizon:horizonY/height,vanishingPoints:[cu,cv]},
  floorPlane:{originWorld:origin,axisU:u,axisV:v,normal,widthMeters:plane.meters.width,depthMeters:plane.meters.depth},
  metric, inverse, H:unitH, M:invert(unitH),samples,project,atPixel,widthAt};
}
const placementCache=new Map();
/** E2E invariant: the canonical placement must be EXACTLY the placement the renderer consumes. */
export function checkPlacementE2E(scene){
 const fp=scene.floorPlacement;if(!fp)return;
 const zone=scene.floorZones[0],e2e=zone?.plane.e2e;
 const gate={selectedPlacementSource:fp.selectedPlacementSource||(fp.source==='CURRENT'?'CURRENT':'PROJECTIVE'),selectedPlacementConfidence:fp.selectedPlacementConfidence||null,evidenceFamilyCount:fp.evidenceFamilyCount??fp.independentEvidenceCount??null,selectedPath:fp.selectedPath||null,fallbackReason:fp.fallbackReason||null,sceneDomain:fp.sceneDomain||null,
  projectiveConfidence:fp.projectiveConfidence||fp.perspectiveConfidence||null,architecturalAxisConfidence:fp.architecturalAxisConfidence||null,
  scaleConfidence:fp.gateScaleConfidence||fp.scaleConfidence||null,boundaryConfidence:fp.boundaryConfidence||fp.floorBoundaryConfidence||null,
  orientationSuggestionConfidence:fp.orientationSuggestionConfidence||null,cameraPhysicalConfidence:fp.cameraPhysicalConfidence||null,
  independentEvidenceCount:fp.independentEvidenceCount??null,evidenceContradiction:fp.evidenceContradiction??null,
  canonicalPlacementHash:null,rendererPlacementHash:null,e2e:'LEGACY_CURRENT_PIPELINE'};
 if(e2e&&zone.plane.canonicalH){
  const rendered=renderedFloorPlacement(zone,scene.image.width,scene.image.height);
  gate.canonicalPlacementHash=e2e.canonicalPlacementHash;gate.rendererPlacementHash=placementHash(rendered);
  const evaluated=canonicalFloorPlacement(scene),delta=compareH(evaluated.H_floor_to_image,rendered.H_floor_to_image,scene.image.width);gate.maxReprojPx=delta.maxReprojPx;
  const ok=gate.canonicalPlacementHash===gate.rendererPlacementHash&&Number.isFinite(delta.maxReprojPx)&&delta.maxReprojPx<=E2E_TOLERANCE_PX;gate.e2e=ok?'H_EVALUATED_EQUALS_H_RENDERED':'PLACEMENT_PIPELINE_MISMATCH';
  if(!ok){const v=zone.geometryValidation||{};zone.geometryValidation={...v,status:'failed',reasons:[...new Set([...(v.reasons||[]),'PLACEMENT_PIPELINE_MISMATCH'])]};
   scene.geometryValidation={...scene.geometryValidation,status:'failed',decision:'MANUAL_REQUIRED',reasons:[...new Set([...(scene.geometryValidation?.reasons||[]),'PLACEMENT_PIPELINE_MISMATCH'])]};}
 }
 scene.placementGate=gate;
}
/** The zone that carries the canonical FloorPlacement: the engine places the main floor plane only. */
function canonicalZone(scene,zone){
 if(!scene.floorPlacement?.H_floor_to_image||zone!==scene.floorZones[0])return null;
 // Every path (NEW and CURRENT alike) renders the H that the engine evaluated: the legacy JS
 // re-solve (vp-single candidates) or the browser auto-calibration would render an unevaluated H.
 if(diagnosticParam('canonicalplacement')==='0')return null; // DEV comparison only (dev=1 on a loopback host, dev-flags.js)
 return canonicalFloorPlacement(scene);
}
/** The renderer consumes this H directly; the pinhole decomposition only serves lighting/validation. */
function bindCanonical(scene,zone,canonical){
 const W=scene.image.width,Hh=scene.image.height;
 zone.plane.canonicalH=[...canonical.H_floor_to_image];zone.plane.canonicalSize=[W,Hh];
 const p=zone.plane.projection;let decomposition=null;
 if(p?.metric){const Hm=p.metric.map((v,i)=>v);decomposition=compareH(canonical.H_floor_to_image,Hm,W).maxReprojPx;}
 zone.plane.e2e={canonicalPlacementHash:placementHash(canonical),cameraDecompositionMaxPx:decomposition,
  cameraDecompositionWithinTolerance:decomposition!=null&&decomposition<=1,tolerancePx:E2E_TOLERANCE_PX};
}
export function metricFloor(plane,camera={},image={},polygon=[],canonical=null){
 const old=previousMetricFloor(plane,camera,image);
 // Placement E2E V1: a canonical FloorPlacement is never re-solved here (its quad is derived from it).
 if(canonical)return old;
 if(diagnosticParam('placement')==='previous')return old; // DEV comparison only
 const key=JSON.stringify([plane.quad,plane.meters,camera,image.width,image.height,polygon.filter((_,i)=>i%Math.max(1,Math.ceil(polygon.length/24))===0)]);
 if(placementCache.has(key))return placementCache.get(key);
 const result=solvePlacement(plane,camera,image,old,polygon);
 if(placementCache.size>=32)placementCache.delete(placementCache.keys().next().value);
 placementCache.set(key,result);return result;
}
/** No pattern, material, screen crop or rotation can change this calibration. */
export function installMetricProjection(scene) {
 // Metric projection is the product path. The historical renderer is an explicit DEV comparison only (dev=1 on a loopback host).
 const legacy=diagnosticParam('renderer')==='legacy';
 for(const z of scene.floorZones){
  if(legacy){z.plane.projection=null;continue;}
  const canonical=canonicalZone(scene,z);
  const {project,atPixel,widthAt,...serializable}=metricFloor(z.plane,scene.camera,scene.image,z.mask.polygon,canonical);
  z.plane.projection=serializable;
  if(canonical)bindCanonical(scene,z,canonical);else{delete z.plane.canonicalH;delete z.plane.e2e;}
 }
 if(!legacy){
  for(const zone of scene.floorZones){
   const runtime=projectionRuntime(zone.plane,scene.image.width,scene.image.height);
   zone.geometryValidation=runtime?validateGeometry(runtime.source,runtime.floor,scene,zone):{status:'failed',reasons:[zone.plane.projection.reason]};
  }
  for(const zone of scene.floorZones){if(zone.plane.projection.placementQuality?.status==='needs-review'){zone.geometryValidation.status='failed';zone.geometryValidation.reasons.push('placement_quality_low');}}
  const validations=scene.floorZones.map(z=>z.geometryValidation);
  scene.geometryValidation={status:validations.some(v=>v.status==='failed')?'failed':validations.some(v=>v.status==='degraded')?'degraded':'reliable',zones:validations,reasons:[...new Set(validations.flatMap(v=>v.reasons))]};
 }
 if(scene.geometryValidation)scene.geometryValidation.decision=scene.geometryValidation.status==='failed'?'MANUAL_REQUIRED':scene.geometryValidation.status==='degraded'?'APPROXIMATE':'AUTO_RENDER';
 if(!legacy)applyProjectiveGate(scene);
 if(!legacy)checkPlacementE2E(scene);
 if(!legacy)scene.placementQuality={analysisComplete:true,calibratedProbability:false,assumedScale:true,boundaryImageAlignment:null,boundaryCheck:'inspect-source-boundary-overlay',floorCoverage:Math.min(...scene.floorZones.map(z=>z.geometryValidation.floorCoverage??0)),value:Math.min(...scene.floorZones.map(z=>z.plane.projection.placementQuality?.value??0)),zones:scene.floorZones.map(z=>z.plane.projection.placementQuality)};
 scene.geometryVersion=legacy?'legacy':GEOMETRY_VERSION;
 return scene;
}
