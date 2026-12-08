/** Photo-session approval. Visual confirmation is not a metric measurement. */
import {projectionRuntime} from './metric-runtime.js';
import {validateGeometry} from './geometry-validation.js';
import {manualPlacement} from './auto-calibration.js';
import {renderedFloorPlacement,describe,placementHash,invert3} from './placement-canonical.js';
import {checkPlacementE2E} from './floor-projection.js';

/** A confirmed manual camera/plane becomes the active canonical projective transform. */
function activateManualCanonical(scene) {
  const W=scene.image.width,H=scene.image.height;
  const descriptions=scene.floorZones.map(z=>renderedFloorPlacement(z,W,H));
  if(descriptions.some(p=>!p?.H_image_to_floor||!p.H_floor_to_image.every(Number.isFinite)))throw Error('Placement sauvegardé invalide.');
  scene.floorZones.forEach((z,i)=>{
    const p=descriptions[i];z.plane.canonicalH=[...p.H_floor_to_image];z.plane.canonicalSize=[W,H];
    z.plane.e2e={canonicalPlacementHash:placementHash(p),overriddenBy:'manual-placement',tolerancePx:.05};
  });
  const p=descriptions[0],normalised=p.H_floor_to_image.map((v,i)=>i<3?v/W:i<6?v/H:v);
  const confidence={projectiveConfidence:'LOW',architecturalAxisConfidence:'LOW',scaleConfidence:'LOW',boundaryConfidence:'LOW',cameraPhysicalConfidence:'LOW',orientationSuggestionConfidence:'LOW'};
  scene.floorPlacement={...scene.floorPlacement,source:'MANUAL',status:'MANUAL_CONFIRMED',selectedPath:'MANUAL_CONFIRMED',
    selectedPlacementSource:'MANUAL',selectedPlacementConfidence:confidence,...confidence,gateScaleConfidence:'LOW',
    H_floor_to_image:normalised,H_image_to_floor:invert3(normalised),
    dominantDirectionU:{x:p.floorAxisU[0]/W,y:p.floorAxisU[1]/H,w:p.floorAxisU[2]},
    dominantDirectionV:{x:p.floorAxisV[0]/W,y:p.floorAxisV[1]/H,w:p.floorAxisV[2]},
    horizonLine:p.horizonLine?[p.horizonLine[0]*W,p.horizonLine[1]*H,p.horizonLine[2]]:null,
    provenance:{source:'manual-placement',metricAccuracyMeasured:false,manualAdjustment:structuredClone(scene.manualAdjustment)}};
  checkPlacementE2E(scene);
}

export function initializePlacement(scene) {
  scene.placementResolved = scene.placementQuality?.state === 'PLACEMENT_HIGH_CONFIDENCE';
  if(scene.placementQuality)scene.placementQuality.placementResolved=scene.placementResolved;
  scene.placementScale = 1;
  scene.manualAdjustment = null;
  return scene;
}
/** Display the existing estimate immediately, without fabricating user approval. */
export function enableAutomaticPreview(scene) {
  if(scene.placementResolved===true)return true;
  if(scene.geometryValidation?.status==='failed'||!scene.floorZones?.length)return false;
  const usable=scene.floorZones.every(z=>{
    if(z.plane.projection?.status==='NEEDS_MANUAL_GEOMETRY'&&!z.projectiveOnly)return false;
    if(z.projectiveOnly)return true; // Placement Engine V1: projective-only zone renders from its quad
    const runtime=projectionRuntime(z.plane,scene.image.width,scene.image.height);
    return runtime&&runtime.camera.floorHomography(runtime.floor)?.every(Number.isFinite);
  });
  if(!usable)return false;
  scene.placementResolved=true;
  scene.placementQuality={...scene.placementQuality,placementResolved:true,resolvedBy:'automatic-preview',metricAccuracyMeasured:false};
  return true;
}
export function capturePlacement(scene) {
  return structuredClone({camera:scene.camera,projections:scene.floorZones.map(z=>z.plane.projection),quality:scene.placementQuality,
    geometryValidation:scene.geometryValidation,zoneValidation:scene.floorZones.map(z=>z.geometryValidation),image:{width:scene.image.width,height:scene.image.height},placementResolved:scene.placementResolved===true,
    placementScale:scene.placementScale||1,manualAdjustment:scene.manualAdjustment||null,
    floorPlacement:scene.floorPlacement||null,placementGate:scene.placementGate||null,
    canonicalPlacements:scene.floorZones.map(z=>z.plane.canonicalH?describe(z.plane.canonicalH):null)});
}
export function restorePlacement(scene, saved) {
  if(!saved || saved.image.width!==scene.image.width || saved.image.height!==scene.image.height || saved.projections.length!==scene.floorZones.length)return false;
  scene.camera=structuredClone(saved.camera);scene.floorZones.forEach((z,i)=>{
    z.plane.projection=structuredClone(saved.projections[i]);
    // Never let a fresh scene's old canonical H override the restored projection.
    delete z.plane.canonicalH;delete z.plane.canonicalSize;delete z.plane.e2e;
    const restored=saved.canonicalPlacements?.[i];
    if(restored?.H_floor_to_image){
      const canonical=describe(restored.H_floor_to_image);
      z.plane.canonicalH=[...canonical.H_floor_to_image];z.plane.canonicalSize=[scene.image.width,scene.image.height];
      z.plane.e2e={canonicalPlacementHash:placementHash(canonical),tolerancePx:.05};
    }
    if(saved.zoneValidation)z.geometryValidation=structuredClone(saved.zoneValidation[i]);
  });if(saved.geometryValidation)scene.geometryValidation=structuredClone(saved.geometryValidation);
  if(saved.floorPlacement)scene.floorPlacement=structuredClone(saved.floorPlacement);
  if(saved.placementGate)scene.placementGate=structuredClone(saved.placementGate);
  scene.placementQuality=structuredClone(saved.quality);scene.placementResolved=saved.placementResolved;
  scene.placementScale=saved.placementScale;scene.manualAdjustment=structuredClone(saved.manualAdjustment);
  if(scene.manualAdjustment?.edited)activateManualCanonical(scene);
  else if(saved.canonicalPlacements)checkPlacementE2E(scene);
  return true;
}
export function confirmPlacement(scene,{guides=null,edited=false,scale=1,provenance='user-visual-confirmation'}={}) {
  if(!(scale>=.65&&scale<=1.5))throw Error('Choisissez une taille entre les deux repères.');
  // Validate a candidate atomically: a rejected confirmation must leave the photo untouched.
  const next=edited?structuredClone(scene):scene;
  if(edited){
    manualPlacement(next,guides);
    const validations=next.floorZones.map(z=>{const r=projectionRuntime(z.plane,next.image.width,next.image.height);return z.geometryValidation=validateGeometry(r.source,r.floor,next,z);});
    next.geometryValidation={status:validations.some(v=>v.status==='failed')?'failed':validations.some(v=>v.status==='degraded')?'degraded':'reliable',zones:validations,reasons:[...new Set(validations.flatMap(v=>v.reasons))]};
  }
  if(next.geometryValidation?.status==='failed')throw Error('Ajustez encore les repères pour que la grille suive le sol.');
  if(!next.floorZones.every(z=>z.plane.projection?.cameraModel))throw Error('La grille n’est pas encore disponible.');
  if(edited){scene.camera=next.camera;scene.floorZones.forEach((z,i)=>{z.plane.projection=next.floorZones[i].plane.projection;delete z.plane.canonicalH;delete z.plane.canonicalSize;z.geometryValidation=next.floorZones[i].geometryValidation;});scene.geometryValidation=next.geometryValidation;scene.placementQuality=next.placementQuality;}
  scene.placementScale=scale;scene.placementResolved=true;
  scene.manualAdjustment={version:'placement-assisted@3',guides:structuredClone(guides),edited,scale,provenance,confirmedAt:new Date().toISOString()};
  scene.placementQuality={...scene.placementQuality,placementResolved:true,resolvedBy:provenance,metricAccuracyMeasured:false};
  if(edited)activateManualCanonical(scene);
  return scene;
}
export function placementGuides(scene) {
  const p=scene.floorZones[0].plane.projection,w=scene.image.width,h=scene.image.height;
  const v=p.cameraModel.vanishingPoints.map(a=>[a[0]/w,a[1]/h,a[2]]);
  const l=[v[0][1]*v[1][2]-v[0][2]*v[1][1],v[0][2]*v[1][0]-v[0][0]*v[1][2],v[0][0]*v[1][1]-v[0][1]*v[1][0]];
  const slope=Math.abs(l[1])>1e-8?-l[0]/l[1]:0;
  const horizon=Math.abs(l[1])>1e-8?-(.5*l[0]+l[2])/l[1]:p.cameraModel.horizon;
  const directions=v.map((vp,i)=>{
    const anchor={x:.5,y:.78};let dx=vp[0]-anchor.x*vp[2],dy=vp[1]-anchor.y*vp[2];
    let n=Math.hypot(dx,dy)||1;dx/=n;dy/=n;
    if(dy>0){dx=-dx;dy=-dy;}
    let t=.22;for(const [a,d] of [[anchor.x,dx],[anchor.y,dy]]){if(d>0)t=Math.min(t,(.94-a)/d);if(d<0)t=Math.min(t,(.06-a)/d);}
    return {anchor,tip:{x:anchor.x+dx*t,y:anchor.y+dy*t}};
  });
  return {horizon,horizonSlope:slope,directions};
}
