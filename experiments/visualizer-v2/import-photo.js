// Reuse one existing mask helper, solely for Conservative foreground protection.
// No old renderer, geometry solver, segmentation model or catalogue runs here.
import {buildConservativeOcclusion} from '/web/scene/conservative-occlusion.js';

const canvas=(w,h)=>Object.assign(document.createElement('canvas'),{width:w,height:h});
const bytes=(cv)=>cv.getContext('2d').getImageData(0,0,cv.width,cv.height).data;
function raster(items,w,h,{rug=false}={}){
 const cv=canvas(w,h),ctx=cv.getContext('2d');ctx.fillStyle='#fff';
 for(const item of items){if(!Array.isArray(item.polygon)||item.polygon.length<3)continue;ctx.beginPath();for(const ring of [item.polygon,...(rug?[]:item.holes||[])]){ring.forEach((p,i)=>{const x=p.x*w,y=p.y*h;i?ctx.lineTo(x,y):ctx.moveTo(x,y)});ctx.closePath();}ctx.fill('evenodd');}
 const rgba=bytes(cv),alpha=new Uint8ClampedArray(w*h);for(let i=0;i<alpha.length;i++)alpha[i]=rgba[i*4+3];return alpha;
}
function maskPNG(alpha,w,h){const cv=canvas(w,h),ctx=cv.getContext('2d'),im=ctx.createImageData(w,h);for(let i=0;i<alpha.length;i++){im.data[i*4]=im.data[i*4+1]=im.data[i*4+2]=alpha[i];im.data[i*4+3]=255}ctx.putImageData(im,0,0);return cv.toDataURL('image/png');}
async function jsonRequest(url,options){const response=await fetch(url,options);let body;try{body=await response.json()}catch{throw Error('Réponse du service illisible. Relancez le lanceur du prototype.')}if(!response.ok)throw Error(body.error||body.detail?.message||'Analyse impossible ('+response.status+').');return body;}

export async function preparePhoto(file,maxSide){
 if(!file||!['image/jpeg','image/png','image/webp'].includes(file.type))throw Error('Choisissez une photo JPEG, PNG ou WebP.');
 if(file.size>20*1024*1024)throw Error('La photo dépasse la limite de 20 Mo.');
 let bitmap;try{bitmap=await createImageBitmap(file,{imageOrientation:'from-image'});}catch{throw Error('Cette image ne peut pas être décodée.');}
 const masterWidth=bitmap.width,masterHeight=bitmap.height;
 if(masterWidth*masterHeight>50_000_000){bitmap.close();throw Error('La photo dépasse la limite de 50 mégapixels.');}
 const ratio=Math.min(1,maxSide/Math.max(masterWidth,masterHeight),Math.sqrt(8_000_000/(masterWidth*masterHeight)));
 const w=Math.max(1,Math.floor(masterWidth*ratio)),h=Math.max(1,Math.floor(masterHeight*ratio));
 const cv=canvas(w,h);cv.getContext('2d').drawImage(bitmap,0,0,w,h);bitmap.close();
 return {canvas:cv,masterWidth,masterHeight,width:w,height:h};
}

export async function analyzePhoto(file,prepared,{signal,onStatus=()=>{}}={}){
 const health=await jsonRequest('/visualizer-v2/analysis-health',{signal});
 if(!health.experimentalFloor)throw Error('La détection du sol n’est pas activée dans le service local. Relancez tools/visualizer-v2.cmd.');
 if(health.experimentalFloor==='error')throw Error('Le modèle existant n’est pas disponible. La photo reste affichée ; vérifiez le service d’analyse.');
 onStatus(health.experimentalFloor==='loading'?'Chargement du modèle existant, puis analyse…':'Analyse du sol et des obstacles…');
 const form=new FormData();form.append('image',file,file.name);
 const started=performance.now(),analysis=await jsonRequest('/visualizer-v2/analyze',{method:'POST',body:form,signal});
 const floor=analysis.experimental?.floor,raw=analysis.sceneData||floor?.sceneData;
 if(analysis.image&&(Math.abs(analysis.image.width/prepared.masterWidth-1)>.005||Math.abs(analysis.image.height/prepared.masterHeight-1)>.005))throw Error('L’orientation de la photo ne correspond pas à l’analyse. Enregistrez-la en JPEG puis réessayez.');
 if(!raw?.floorZones?.length)throw Error(analysis.status==='rejected'?'Photo refusée par l’analyse. Choisissez une photo nette montrant davantage le sol.':'Aucun sol exploitable détecté. Essayez une photo plus large et bien éclairée.');
 onStatus('Sol détecté · préparation du rendu et des protections…');
 // All zones on the same plane are supported. Different physical levels must
 // not be merged under one H; keep the dominant plane and say so explicitly.
 const planeOf=z=>z.plane||raw.planes?.[z.planeRef];
 const area=z=>{const pts=z.mask?.polygon||[];return Math.abs(pts.reduce((s,p,i)=>{const q=pts[(i+1)%pts.length];return s+p.x*q.y-q.x*p.y},0))/2};
 const zones=[...raw.floorZones].sort((a,b)=>area(b)-area(a)),plane=planeOf(zones[0]);
 if(!plane?.quad||!plane.meters)throw Error('Perspective non exploitable dans cette analyse. Essayez une autre photo.');
 const samePlane=z=>JSON.stringify(planeOf(z)?.quad)===JSON.stringify(plane.quad);
 const active=zones.filter(samePlane),omitted=zones.length-active.length;
 const {width:w,height:h}=prepared,coverage=raster(active.map(z=>z.mask),w,h),objects=raw.occluders||[],coarse=raster(objects,w,h);
 const protection=buildConservativeOcclusion({coarse,refined:coarse,rug:raster(objects.filter(o=>o.kind==='rug'),w,h,{rug:true}),lowConfidence:raster(objects.filter(o=>o.confidence==null||o.confidence<.6),w,h),coverage,rgba:bytes(prepared.canvas),width:w,height:h,sourceWidth:w,sourceHeight:h});
 const floorMask=maskPNG(coverage,w,h),occluderMask=maskPNG(protection.merged,w,h);
 const model=await jsonRequest('/visualizer-v2/import-prepare',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({photo:prepared.canvas.toDataURL('image/png'),floorMask,occluderMask,plane}),signal});
 return {model,floorMask,occluderMask,analysis:{status:floor?.sceneStatus||analysis.status,confidence:floor?.sceneConfidence??null,occlusion:protection.stats,omittedPlanes:omitted,analysisMs:performance.now()-started},masterWidth:prepared.masterWidth,masterHeight:prepared.masterHeight};
}
