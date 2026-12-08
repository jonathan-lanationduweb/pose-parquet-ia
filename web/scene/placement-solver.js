/** Bounded pinhole placement hypotheses in SOURCE pixels, never viewport pixels.
 * External VPs constrain direction; mask only checks visibility, not a camera mesh.
 * Absolute scale is assumed until a measured height/reference is supplied.
 */
import {CameraModel,dot,cross,normalized,times} from './camera-model.js';
import {FloorPlane} from './floor-plane.js';
import {invert,apply} from './perspective.js';
const finite=p=>p?.cameraModel&&p?.floorPlane;
const serial=p=>{const {project,atPixel,widthAt,...rest}=p;return rest;};
const principal=(m,w,h)=>({cx:(m.principalPoint?.x??.5)*w,cy:(m.principalPoint?.y??.5)*h});
const evidence=m=>(m.vanishingPoints||[]).filter(p=>Number.isFinite(p.x+p.y)&&(p.weight??1)>=.5&&!/chevron|joints|texture/i.test(p.role||''));
function ray(vp,f,w,h,m){const {cx,cy}=principal(m,w,h);return normalized([(vp.x*w-cx*(vp.w??1))/f,(vp.y*h-cy*(vp.w??1))/f,vp.w??1]);}
function frame(plane,metadata,image,legacy,u,v,f,source){
 const w=image.width,h=image.height,heightM=metadata.heightM??1.5;
 u=normalized(u);v=normalized(v.map((x,i)=>x-dot(u,v)*u[i]));
 // Keep existing pattern-axis meaning and phase when choosing a new camera.
 if(finite(legacy)){
  const old=legacy.floorPlane;
  if(Math.abs(dot(v,old.axisU))+Math.abs(dot(u,old.axisV))>Math.abs(dot(u,old.axisU))+Math.abs(dot(v,old.axisV)))[u,v]=[v,u];
  if(dot(u,old.axisU)<0)u=times(u,-1);if(dot(v,old.axisV)<0)v=times(v,-1);
 }
 let normal=normalized(cross(u,v));if(normal[1]<0)normal=times(normal,-1);
 const {cx,cy}=principal(metadata,w,h);
 const camera=new CameraModel({imageWidth:w,imageHeight:h,fx:f,cx,cy,heightM,near:.01,far:200});
 const q=plane.quad[0],originPixel={x:q.x*w,y:q.y*h};
 let direction=camera.ray(originPixel).direction;
 if(dot(normal,direction)<.015)direction=camera.ray({x:w*.5,y:h*.9}).direction;
 if(!(dot(normal,direction)>.005)||!(heightM>0))return null;
 const origin=times(direction,heightM/dot(normal,direction));
 const floor=new FloorPlane({origin,axisU:u,axisV:v,normal,widthMeters:plane.meters.width,depthMeters:plane.meters.depth});
 const metric=camera.floorHomography(floor),inverse=invert(metric);if(!inverse)return null;
 const project=(u,v)=>apply(metric,u,v),atPixel=(x,y)=>apply(inverse,x,y);
 const widthAt=(x,y,plank=.09)=>{const q=atPixel(x,y),a=project(q.x,q.y),b=project(q.x+plank,q.y),c=project(q.x,q.y+plank);return {u:Math.hypot(a.x-b.x,a.y-b.y),v:Math.hypot(a.x-c.x,a.y-c.y)};};
 const horizon=camera.horizonAt(w/2,floor)/h;
 if(!Number.isFinite(horizon)||horizon<-.5||horizon>.85)return null;
 const H=metric.map((x,i)=>i%3===0?x*plane.meters.width:i%3===1?x*plane.meters.depth:x);
 return {version:legacy.version,imageWidth:w,imageHeight:h,status:source==='vp-pair'&&metadata.heightM?'CALIBRATED_ASSUMED_SCALE':'APPROXIMATE',source,assumedScale:true,shear:0,legacyAxisScale:legacy.legacyAxisScale,
  cameraModel:{projection:'pinhole',focalLength:f,principalPoint:{x:cx,y:cy},position:[0,0,0],rotation:[1,0,0,0,1,0,0,0,1],heightM,horizon,vanishingPoints:[u,v].map(a=>camera.homogeneousDirection(a))},
  floorPlane:{originWorld:origin,axisU:u,axisV:v,normal,widthMeters:plane.meters.width,depthMeters:plane.meters.depth},metric,inverse,H,M:invert(H),project,atPixel,widthAt,
  samples:[.2,.55,.9].map(k=>{const y=(horizon+(1-horizon)*k)*h;return {y,...widthAt(w/2,y)};})};
}
function score(p,metadata,image,polygon){
 if(!finite(p))return {value:-1e6,reason:p.reason||'no-pinhole'};
 const c=p.cameraModel,plane=p.floorPlane,w=image.width,h=image.height;
 const projected=c.vanishingPoints,known=evidence(metadata);
 const probes=[];for(let i=0;i<polygon.length;i+=Math.max(1,Math.ceil(polygon.length/24)))probes.push({x:polygon[i].x*w,y:polygon[i].y*h});
 if(!probes.length)probes.push({x:w*.5,y:h*.85});
 const error=(a,b,point)=>{const ax=a[0]-point.x*a[2],ay=a[1]-point.y*a[2],bx=b.x*w-point.x*(b.w??1),by=b.y*h-point.y*(b.w??1);return Math.atan2(Math.abs(ax*by-ay*bx),Math.abs(ax*bx+ay*by))*180/Math.PI;};
 const permutations=known.length>=2?[[0,1],[1,0]]:known.length===1?[[0],[1]]:[];
 const errors=permutations.map(order=>probes.flatMap(q=>order.map((axis,i)=>error(projected[axis],known[i],q))).filter(Number.isFinite));
 const best=errors.sort((a,b)=>a.reduce((s,v)=>s+v,0)/a.length-b.reduce((s,v)=>s+v,0)/b.length)[0]||[];
 const mean=best.length?best.reduce((s,v)=>s+v,0)/best.length:null,max=best.length?Math.max(...best):null;
 const camera=new CameraModel({imageWidth:w,imageHeight:h,fx:c.focalLength,cx:c.principalPoint.x,cy:c.principalPoint.y,heightM:c.heightM});
 const floor=new FloorPlane(plane);
 let covered=0,roundTrip=0;for(const q of probes){const hit=camera.pixelToFloor(q,floor);if(hit){covered++;const back=camera.project(hit);roundTrip=Math.max(roundTrip,Math.hypot(back.x-q.x,back.y-q.y));}}
 const coverage=covered/probes.length;
 const horizonError=Number.isFinite(metadata.horizon)?Math.abs(c.horizon-metadata.horizon):0;
 const declared=metadata.focalPx>0?metadata.focalPx:metadata.fovDeg>0?w/(2*Math.tan(metadata.fovDeg*Math.PI/360)):w*.7;
 const focalPenalty=known.length<2?Math.abs(Math.log(c.focalLength/declared))*8:0;
 const scales=p.samples||[],plausible=scales.every(s=>Number.isFinite(s.u+s.v)&&s.u>=0&&s.v>=0&&Math.max(s.u,s.v)<w*.35);
 const scalePenalty=plausible?0:35;
 const uncertaintyPenalty=known.length<2?20:8;
 const value=100-uncertaintyPenalty-(mean===null?25:Math.min(65,mean*3))-horizonError*160-(1-coverage)*100-focalPenalty-scalePenalty;
 const normal=plane.normal;
 return {value,calibratedProbability:false,meanDirectionErrorDeg:mean,maxDirectionErrorDeg:max,horizonErrorPx:horizonError*h,floorRayCoverage:coverage,reprojectionRoundTripPx:roundTrip,
  scalePlausible:plausible,absoluteScaleMeasured:false,uncertaintyPenalty,focalPriorPenalty:focalPenalty,yawDeg:Math.atan2(plane.axisU[2],plane.axisU[0])*180/Math.PI,pitchDeg:Math.atan2(normal[2],normal[1])*180/Math.PI,rollDeg:Math.atan2(-normal[0],normal[1])*180/Math.PI};
}
export function solvePlacement(plane,metadata,image,legacy,polygon){
 const start=performance.now(),w=image.width,h=image.height;
 const candidates=[{id:'current-quad',p:legacy}];
 const known=evidence(metadata),{cx,cy}=principal(metadata,w,h);
 const prior=metadata.focalPx>0?metadata.focalPx:metadata.fovDeg>0?w/(2*Math.tan(metadata.fovDeg*Math.PI/360)):w*.7;
 const add=(id,u,v,f,source)=>{try{if(!(f>w*.2&&f<w*3))return;const p=frame(plane,metadata,image,legacy,u,v,f,source);if(p)candidates.push({id,p});}catch{/* invalid local hypothesis is discarded */}};
 if(known.length>=2){
  for(let a=0;a<known.length;a++)for(let b=a+1;b<known.length;b++){
   const x=known[a],y=known[b];if((x.w??1)!==1||(y.w??1)!==1)continue;
   const f2=-((x.x*w-cx)*(y.x*w-cx)+(x.y*h-cy)*(y.y*h-cy));
   if(f2>0){const f=Math.sqrt(f2);add('vp-pair-'+a+'-'+b,ray(x,f,w,h,metadata),ray(y,f,w,h,metadata),f,'vp-pair');}
  }
 }
 if(known.length===1&&Number.isFinite(metadata.horizon)){
  // Bounded local refinement of the underdetermined 1-VP case. Other axis,
  // roll and metric scale remain assumptions, exposed in placementQuality.
  for(const factor of[1,.85,1.15])for(const offset of[0,-.012,.012]){
   const f=prior*factor,hy=(metadata.horizon+offset)*h;
   const oldNormal=legacy.floorPlane?.normal,dx=known[0].x*w-w/2;
   const rollSlope=Math.abs(dx)>.03*w?(known[0].y*h-hy)/dx:oldNormal?-oldNormal[0]/oldNormal[1]:0;
   const n=normalized([-rollSlope,1,(cy+rollSlope*(w/2-cx)-hy)/f]),d=ray(known[0],f,w,h,metadata);
   const u=normalized(d.map((x,i)=>x-dot(d,n)*n[i])),v=cross(n,u);
   add('vp-single-'+factor+'-'+offset,u,v,f,'vp-single');
  }
 }
 const ranked=candidates.map(c=>({...c,quality:score(c.p,metadata,image,polygon)})).sort((a,b)=>b.quality.value-a.quality.value);
 // Keep stable calibrations when the external evidence gives no clear gain.
 const old=ranked.find(c=>c.id==='current-quad'),best=ranked[0];
 const selected=old&&old.quality.value>=best.quality.value-.15?old:best;
 const result=selected.p;
 result.placementQuality={...selected.quality,version:'placement@1',selectedCandidate:selected.id,previousValue:old?.quality.value,
  analysisComplete:true,assumedScale:true,status:selected.quality.value<45?'needs-review':known.length<2?'approximate':'reviewable',
  candidates:ranked.map(c=>({id:c.id,...c.quality,cameraModel:c.p.cameraModel,floorPlane:c.p.floorPlane,selected:c===selected})),solveMs:performance.now()-start};
 return result;
}
export const placementSnapshot=serial;

export {frame as placementFromAxes, score as placementScore, ray as placementRay};
