/** Photo-dependent bounded pinhole refinement. Scores are NOT probabilities. */
import {placementFromAxes,placementRay,placementScore,placementSnapshot} from './placement-solver.js';
import {normalized,cross,dot} from './camera-model.js';
import { diagnosticParam } from './dev-flags.js';
const clamp=(v,a=0,b=1)=>Math.max(a,Math.min(b,v));
export const SCALE_STATES=['MEASURED_REFERENCE','PLAUSIBLE_REFERENCE','ASSUMED_REFERENCE','UNKNOWN'];
const reliableVPs=e=>(e.vanishingPoints||[]).filter(v=>v.reliable&&v.structuralCount>=4);
function lineResidual(p,e,image){
 const c=p.cameraModel;if(!c)return 90;
 let total=0,sum=0;const axes=c.vanishingPoints;
 for(const l of e.lines||[]){

  const a=[l.a[0]*image.width,l.a[1]*image.height],b=[l.b[0]*image.width,l.b[1]*image.height];
  const x=(a[0]+b[0])/2,y=(a[1]+b[1])/2,dx=b[0]-a[0],dy=b[1]-a[1];
  const n=p.floorPlane.normal,f=c.focalLength,pp=c.principalPoint;
  const eligible=l.family==='vertical architecture'?[[n[0]*f+pp.x*n[2],n[1]*f+pp.y*n[2],n[2]]]:axes;
  const err=eligible.map(v=>{const vx=v[0]-x*v[2],vy=v[1]-y*v[2];return Math.atan2(Math.abs(dx*vy-dy*vx),Math.abs(dx*vx+dy*vy))*180/Math.PI;});
  const weight=Math.min(Math.hypot(dx,dy),image.width*.15)*l.weight;
  sum+=weight*Math.min(25,...err);total+=weight;
 }
 return total?sum/total:25;
}
function geometricScore(p,e,meta,image,polygon){
 const base=placementScore(p,meta,image,polygon);if(!p.cameraModel)return {...base,value:-1e6};
 const residual=lineResidual(p,e,image),c=p.cameraModel,w=image.width,h=image.height;
 const pp=c.principalPoint,f=c.focalLength;
 const focal=f>=.3*w&&f<=1.8*w,principal=Math.hypot((pp.x/w)-.5,(pp.y/h)-.5);
 // Boundary is a weak secondary signal: architectural-looking edges near it.
 const boundary={...e,lines:(e.lines||[]).filter(l=>l.boundary&&l.family!=='texture/parquet')};
 const boundaryError=lineResidual(p,boundary,image);
 const terms={VP_SUPPORT:clamp(1-residual/15),HORIZON_COHERENCE:clamp(1-(base.horizonErrorPx||0)/(.15*h)),PRINCIPAL_POINT_PLAUSIBILITY:clamp(1-principal/.15),FLOOR_BOUNDARY_CONSISTENCY:boundary.lines.length?clamp(1-boundaryError/20):.5,RAY_VISIBILITY:base.floorRayCoverage||0,PHYSICAL_SCALE_PLAUSIBILITY:focal&&base.scalePlausible?1:0,REPROJECTION_RESIDUAL:clamp(1-(base.reprojectionRoundTripPx||0)/.5)};
 const value=100*(.49*terms.VP_SUPPORT+.06*terms.HORIZON_COHERENCE+.04*terms.PRINCIPAL_POINT_PLAUSIBILITY+.08*terms.FLOOR_BOUNDARY_CONSISTENCY+.2*terms.RAY_VISIBILITY+.08*terms.PHYSICAL_SCALE_PLAUSIBILITY+.05*terms.REPROJECTION_RESIDUAL);
 return {...base,value:focal?value:value-45,terms,lineResidualDeg:residual};
}
function perturbedStability(candidate,plane,meta,image,old,polygon,e){
 if(!candidate.recipe)return {score:null,reason:'baseline has no independent constraint recipe',gridDisplacementPx:null};
 const {u,v,f,pp}=candidate.recipe,w=image.width,h=image.height;
 const probes=polygon.filter((_,i)=>i%Math.max(1,Math.ceil(polygon.length/10))===0).map(q=>({x:q.x*w,y:q.y*h}));
 let worst=0,valid=0;
 for(const sign of[-1,1])for(const parameter of['vp','focal','principal','horizon']){
  const mm={...meta,principalPoint:{...pp}};
  const du=[...u],dv=[...v];let ff=f;
  if(parameter==='vp'){du[1]+=sign*.002;dv[0]+=sign*.002;}
  if(parameter==='focal')ff*=1+sign*.01;
  if(parameter==='horizon'){const angle=sign*.002*h/f;for(const d of[du,dv]){const y=d[1],z=d[2];d[1]=y*Math.cos(angle)-z*Math.sin(angle);d[2]=y*Math.sin(angle)+z*Math.cos(angle);}}
  if(parameter==='principal')mm.principalPoint={x:pp.x+sign*.002,y:pp.y+sign*.002};
  try{
   const q=placementFromAxes(plane,mm,image,old,du,dv,ff,'v2-stability');if(!q)continue;
   const anchor={x:w*.5,y:h*.9},inverse=candidate.p.inverse;
   const at=(x,y)=>{const den=inverse[6]*x+inverse[7]*y+inverse[8];return {x:(inverse[0]*x+inverse[1]*y+inverse[2])/den,y:(inverse[3]*x+inverse[4]*y+inverse[5])/den};};
   const baseAnchor=at(anchor.x,anchor.y),nextAnchor=q.atPixel(anchor.x,anchor.y);
   for(const point of probes){const uv=at(point.x,point.y),back=q.project(uv.x-baseAnchor.x+nextAnchor.x,uv.y-baseAnchor.y+nextAnchor.y);if(Number.isFinite(back.x+back.y)){worst=Math.max(worst,Math.hypot(back.x-point.x,back.y-point.y)/Math.hypot(w,h));valid++;}}
  }catch{}
 }
 return {score:valid?clamp(1-worst/.04):0,gridDisplacementPx:worst*Math.hypot(w,h),perturbations:8,reason:'VP direction ±0.002; focal ±1%; principal point ±0.2%; horizon ±0.2% image height; source-space grid movement'};
}
export function solveAutoCalibration(plane,meta,image,old,polygon,e){
 const start=performance.now(),w=image.width,h=image.height,vps=reliableVPs(e),candidates=[{id:'keep-v1',p:old}],pp=meta.principalPoint||{x:.5,y:.5};
 if(old.floorPlane&&old.cameraModel)candidates[0].recipe={u:old.floorPlane.axisU,v:old.floorPlane.axisV,f:old.cameraModel.focalLength,pp:{x:old.cameraModel.principalPoint.x/w,y:old.cameraModel.principalPoint.y/h}};
 const prior=old.cameraModel?.focalLength||meta.focalPx||w*.7;
 const add=(id,u,v,f,principal=pp)=>{if(!(f>.3*w&&f<1.8*w))return;try{const p=placementFromAxes(plane,{...meta,principalPoint:principal},image,old,u,v,f,'auto-v2');if(p)candidates.push({id,p,recipe:{u,v,f,pp:principal}});}catch{}};
 // A small principal-point family is permitted only with two independently supported VPs.
 const principals=meta.principalPoint?[pp]:vps.length>=2?[pp,{x:.48,y:.5},{x:.52,y:.5},{x:.5,y:.48},{x:.5,y:.52}]:[pp];
 for(const principal of principals)for(let a=0;a<vps.length;a++)for(let b=a+1;b<vps.length;b++){
  const x=vps[a],y=vps[b],cx=principal.x*w,cy=principal.y*h;
  const f2=-((x.x*w-cx)*(y.x*w-cx)+(x.y*h-cy)*(y.y*h-cy));if(f2<=0)continue;
  const f=Math.sqrt(f2),mm={...meta,principalPoint:principal};
  add(`pair-${a}-${b}-${principal.x}-${principal.y}`,placementRay(x,f,w,h,mm),placementRay(y,f,w,h,mm),f,principal);
 }
 for(const vp of vps){
  const unused=0,hy=Number.isFinite(meta.horizon)?meta.horizon:vp.y;
  for(const factor of[.8,.9,1,1.1,1.2])for(const off of[-.025,0,.025]){
   const f=prior*factor,dx=(vp.x-.5)*w,slope=Math.abs(dx)>.03*w?(vp.y-hy-off)*h/dx:0;
   const n=normalized([-slope,1,(pp.y*h+slope*(w/2-pp.x*w)-(hy+off)*h)/f]);
   const d=placementRay(vp,f,w,h,meta),u=normalized(d.map((x,i)=>x-dot(d,n)*n[i]));add(`single-${factor}-${off}`,u,cross(n,u),f);
  }
 }
 for(const c of candidates)c.quality=geometricScore(c.p,e,meta,image,polygon);
 candidates.sort((a,b)=>b.quality.value-a.quality.value);
 // Bounded local refinement; height and metric reference are deliberately fixed.
 const top=candidates[0];if(top.recipe&&top.id!=='keep-v1'){const r=top.recipe;
  for(const factor of[.99,1.01])add('local-focal-'+factor,r.u,r.v,r.f*factor,r.pp);
  for(const c of candidates)if(!c.quality)c.quality=geometricScore(c.p,e,meta,image,polygon);
  candidates.sort((a,b)=>b.quality.value-a.quality.value);
 }
 for(const c of candidates){c.stability=perturbedStability(c,plane,meta,image,old,polygon,e);c.quality.terms.STABILITY=c.stability.score;c.quality.value=.9*c.quality.value+10*(c.stability.score??0);}
 candidates.sort((a,b)=>b.quality.value-a.quality.value);
 const baseline=candidates.find(c=>c.id==='keep-v1'),best=candidates[0];
 const stability=best.stability;
 // Underconstrained hypotheses are diagnostics, not an excuse to replace a stable camera.
 const compatiblePairs=candidates.filter(c=>c.id.startsWith('pair-')).length;
 const focalChange=best.p.cameraModel&&old.cameraModel?best.p.cameraModel.focalLength/old.cameraModel.focalLength:1;
 const nonRegressionSafe=focalChange>=.67&&focalChange<=1.5;
 const improve=nonRegressionSafe&&compatiblePairs>0&&best.id!=='keep-v1'&&best.recipe&&best.quality.value-baseline.quality.value>=3&&(stability.score??0)>=.65&&best.quality.floorRayCoverage>=baseline.quality.floorRayCoverage-.01;
 const selected=improve?best:baseline;
 const measured=Math.abs((meta.heightM??1.5)-(meta.scaleReference?.cameraHeightM??-1))<1e-6&&meta.scaleReference?.state==='MEASURED_REFERENCE'&&meta.scaleReference?.confirmed===true&&meta.scaleReference?.cameraHeightM>0;
 const scaleState=measured?'MEASURED_REFERENCE':meta.heightM>0?'ASSUMED_REFERENCE':'UNKNOWN';
 const manual=!nonRegressionSafe||compatiblePairs===0||vps.length<2||selected.quality.lineResidualDeg>6||selected.stability.score!==null&&selected.stability.score<.45||selected.quality.floorRayCoverage<.95;
 const state=manual?'PLACEMENT_MANUAL_REVIEW':measured&&meta.principalPoint&&meta.principalPointSource==='measured'&&(stability.score??0)>.8?'PLACEMENT_HIGH_CONFIDENCE':'PLACEMENT_APPROXIMATE';
 const quality={...selected.quality,version:'auto-calibration@2',state,status:manual?'manual-review':'approximate',analysisComplete:true,calibratedProbability:false,
  nonRegression:{safe:nonRegressionSafe,focalRatio:focalChange,reason:nonRegressionSafe?'bounded change':'large focal change without independent physical reference; grid review required'},compatiblePairCount:compatiblePairs,reliableVPCount:vps.length,constraintCount:(e.lines||[]).filter(l=>l.weight>=.35).length,lineFamilies:e.counts,candidateCount:candidates.length,selectedCandidate:selected.id,previousValue:baseline.quality.value,gain:best.quality.value-baseline.quality.value,minimumGain:3,
  stability:selected.stability,scaleState,scaleReference:measured?meta.scaleReference:{provenance:'camera height prior; no known object measured',heightM:meta.heightM??1.5},principalPointCertainty:meta.principalPoint?(meta.principalPointSource==='measured'?'measured':'provided-unverified'):'bounded-hypothesis',
  reason:manual?'insufficient independent directions or unstable geometry; manual correction required':improve?'independent lines support bounded refinement':'existing camera retained: insufficient meaningful and stable gain',
  candidates:candidates.map(c=>({id:c.id,...c.quality,selected:c===selected})),solveMs:performance.now()-start,evidenceMs:e.solveMs};
 quality.terms.STABILITY=selected.stability.score;
 quality.scaleSuggestions=e.scaleReferences||[];
 return {...selected.p,placementQuality:quality};
}
export async function calibratePhoto(scene,canvas){
 if(typeof location==='undefined'||diagnosticParam('calibration')==='v1')return null;
 const snapshot=()=>({projections:scene.floorZones.map(z=>z.plane.projection),quality:scene.placementQuality,camera:scene.camera});
 // Placement E2E V1: the evaluated canonical FloorPlacement IS the rendered placement. A browser-side
 // re-solve would render a placement nobody evaluated (cause of the 56 deg / 10 deg axis mismatches).
 if(scene.floorZones.some(z=>z.plane.canonicalH)){
  scene.placementQuality={...scene.placementQuality,autoCalibration:'skipped: canonical FloorPlacement is the rendered placement'};
  return snapshot();
 }
 try{
  const small=document.createElement('canvas'),ratio=Math.min(1,900/Math.max(canvas.width,canvas.height));small.width=Math.round(canvas.width*ratio);small.height=Math.round(canvas.height*ratio);small.getContext('2d').drawImage(canvas,0,0,small.width,small.height);
  const blob=await new Promise(resolve=>small.toBlob(resolve,'image/jpeg',.9));
  const form=new FormData();form.append('image',blob,'calibration.jpg');form.append('polygon',JSON.stringify((scene.floorZones[0]?.mask.polygon||[]).filter((_,i,a)=>i%Math.max(1,Math.ceil(a.length/1024))===0)));form.append('occluders',JSON.stringify(scene.occluders.filter(o=>o.kind==='furniture'||o.kind==='rug').map(o=>o.polygon)));
  const response=await fetch('/v1/placement-constraints',{method:'POST',body:form,signal:AbortSignal.timeout(12000),redirect:'error'});if(!response.ok)throw Error('constraints HTTP '+response.status);
  const evidence=await response.json();
  for(const z of scene.floorZones)z.plane.projection=placementSnapshot(solveAutoCalibration(z.plane,scene.camera,scene.image,z.plane.projection,z.mask.polygon,evidence));
  scene.placementQuality={...scene.placementQuality,value:Math.min(...scene.floorZones.map(z=>z.plane.projection.placementQuality.value)),version:'auto-calibration@2',state:scene.floorZones.some(z=>z.plane.projection.placementQuality.state==='PLACEMENT_MANUAL_REVIEW')?'PLACEMENT_MANUAL_REVIEW':scene.floorZones.every(z=>z.plane.projection.placementQuality.state==='PLACEMENT_HIGH_CONFIDENCE')?'PLACEMENT_HIGH_CONFIDENCE':'PLACEMENT_APPROXIMATE',analysisComplete:true,calibratedProbability:false,zones:scene.floorZones.map(z=>z.plane.projection.placementQuality),evidence};
 }catch(error){scene.placementQuality={...scene.placementQuality,value:Math.min(...scene.floorZones.map(z=>z.plane.projection.placementQuality.value)),version:'auto-calibration@2',state:'PLACEMENT_MANUAL_REVIEW',analysisComplete:true,reason:'visual constraints unavailable; prior camera retained',error:String(error)};}
 return snapshot();
}
export function restoreCalibration(scene,calibration){if(!calibration)return;scene.floorZones.forEach((z,i)=>{if(calibration.projections[i])z.plane.projection=calibration.projections[i];});scene.placementQuality=calibration.quality;if(calibration.camera)scene.camera=calibration.camera;}

/** Manual directions intersect the horizon; orthogonal pinhole axes, never a post-render warp. */
export function manualPlacement(scene,{horizon,horizonSlope=0,directions,measuredHeightM=null}){
 const image=scene.image,w=image.width,h=image.height,pp=scene.camera.principalPoint||{x:.5,y:.5};
 const [a,b]=directions.map(({anchor,tip})=>{
  const A=anchor.y-tip.y,B=tip.x-anchor.x,C=anchor.x*tip.y-anchor.y*tip.x;
  if(Math.hypot(A,B)<1e-5)throw Error('Écartez un peu le repère.');
  const L=-horizonSlope,M=1,N=-horizon+horizonSlope*.5;
  const x=B*N-C*M,y=C*L-A*N,z=A*M-B*L;
  if(Math.abs(z)<1e-7){const len=Math.hypot(x,y);return {x:x/len,y:y/len,w:0};}
  return {x:x/z,y:y/z,w:1};
 });
 const product=a.w*b.w;
 const numerator=-((a.x-pp.x*a.w)*w*(b.x-pp.x*b.w)*w+(a.y-pp.y*a.w)*h*(b.y-pp.y*b.w)*h);
 // An axis at infinity cannot determine focal length: retain and expose the prior.
 const f2=Math.abs(product)<1e-8?(scene.floorZones[0].plane.projection.cameraModel.focalLength**2):numerator/product;
 if(!(f2>(.3*w)**2&&f2<(1.8*w)**2))throw Error('Alignez les deux repères dans des directions différentes.');
 const f=Math.sqrt(f2),meta={...scene.camera,horizon,principalPoint:pp};
 if(measuredHeightM!==null){if(!(measuredHeightM>.1&&measuredHeightM<5))throw Error('Hauteur mesurée invalide.');meta.heightM=measuredHeightM;meta.scaleReference={state:'MEASURED_REFERENCE',confirmed:true,cameraHeightM:measuredHeightM,provenance:'user-confirmed measured camera height'};}
 const d1=placementRay(a,f,w,h,meta),d2=placementRay(b,f,w,h,meta);
 if(Math.abs(dot(d1,d2))>.15)throw Error('Essayez d’aligner les repères sur deux côtés de la pièce.');
 const next=scene.floorZones.map(z=>{
  const p=placementFromAxes(z.plane,meta,image,z.plane.projection,placementRay(a,f,w,h,meta),placementRay(b,f,w,h,meta),f,'manual-pinhole');
  if(!p)throw Error('Remontez légèrement la ligne jaune.');
  const q=placementScore(p,{...meta,vanishingPoints:[a,b]},image,z.mask.polygon);
  if(q.floorRayCoverage<.95)throw Error('Remontez la ligne jaune au-dessus du sol.');
  const reference=meta.scaleReference,measured=reference?.state==='MEASURED_REFERENCE'&&reference.confirmed===true&&Math.abs(reference.cameraHeightM-p.cameraModel.heightM)<1e-6;
  const scaleState=measured?'MEASURED_REFERENCE':['PLAUSIBLE_REFERENCE','ASSUMED_REFERENCE','UNKNOWN'].includes(reference?.state)?reference.state:'ASSUMED_REFERENCE';
  p.placementQuality={...q,version:'auto-calibration@2',state:'PLACEMENT_APPROXIMATE',status:'approximate',analysisComplete:true,source:'manual visual handles',scaleState,scaleReference:{...(reference||{}),state:scaleState,provenance:reference?.provenance||'camera height prior'},reason:'user visual adjustment; independent accuracy not measured'};
  return placementSnapshot(p);
 });
 scene.camera={...meta,focalPx:f,vanishingPoints:[a,b]};scene.floorZones.forEach((z,i)=>{z.plane.projection=next[i];delete z.plane.canonicalH;delete z.plane.canonicalSize;if(z.plane.e2e)z.plane.e2e={...z.plane.e2e,overriddenBy:'manual-placement'};});scene.placementQuality={...scene.placementQuality,state:'PLACEMENT_APPROXIMATE',source:'manual-pinhole',zones:next.map(p=>p.placementQuality)};
 return true;
}
