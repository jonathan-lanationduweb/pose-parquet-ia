/** Production bridge to the independent V2 shader. No frozen demo assets. */
import {Renderer} from './projective-v2-core.js';
import {devDiagnosticsAllowed,diagnosticParam,diagnosticQuery} from './dev-flags.js';
import {zoneTransform} from './geometry.js';
import {describe as describePlacement,placementHash,invert3 as invertPlacement} from './placement-canonical.js';
import {physicalPattern} from './world-pattern.js';
import {TILE_METERS} from './texture.js';
import {normalizeFinish,FINISH_CATEGORIES} from './material-finish.js';
import {albedoInUse,screenPixelsPerMeter} from './material-assets.js';

const canvas=(w,h)=>{const c=document.createElement('canvas');c.width=w;c.height=h;return c;};
function raster(w,h,data){const c=canvas(w,h);c.getContext('2d').putImageData(new ImageData(data,w,h),0,0);return c;}
// Edge Upscale Smoothing V1 (04/12/2026): masks drawn from source-resolution pixel cells show a staircase
// once the render is larger than the analysed photo (small imported photos are rendered at >=1600 px).
// A gaussian of sigma = 0.55 x scale turns each step into a smooth edge at the SAME position (0.5 stays on
// the original boundary). Scale <= 1.15: untouched. `?dev=1&edgesmooth=0` (loopback) disables it.
function smoothMask(values,w,h,sigma){if(!values||!(sigma>0.3))return values;const r=Math.ceil(sigma*2.5),k=new Float32Array(2*r+1);let s=0;for(let i=-r;i<=r;i++){k[i+r]=Math.exp(-i*i/(2*sigma*sigma));s+=k[i+r];}for(let i=0;i<k.length;i++)k[i]/=s;
 const tmp=new Float32Array(w*h),out=new Uint8ClampedArray(w*h);
 for(let y=0;y<h;y++){const o=y*w;for(let x=0;x<w;x++){let a=0;for(let i=-r;i<=r;i++){const xx=x+i<0?0:x+i>=w?w-1:x+i;a+=k[i+r]*(values[o+xx]||0);}tmp[o+x]=a;}}
 for(let y=0;y<h;y++)for(let x=0;x<w;x++){let a=0;for(let i=-r;i<=r;i++){const yy=y+i<0?0:y+i>=h?h-1:y+i;a+=k[i+r]*tmp[yy*w+x];}out[y*w+x]=Math.round(a);}
 return out;}
const edgeSmoothing=()=>diagnosticParam('edgesmooth')!=='0';
function gray(w,h,values){const data=new Uint8ClampedArray(w*h*4);for(let i=0;i<w*h;i++){data[i*4]=data[i*4+1]=data[i*4+2]=values?.[i]||0;data[i*4+3]=255;}return raster(w,h,data);}
function blur(image,sigma){const c=canvas(image.width,image.height),ctx=c.getContext('2d');ctx.filter=`blur(${sigma}px)`;ctx.drawImage(image,0,0);return ctx.getImageData(0,0,c.width,c.height).data;}
const linear=v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4;
/** Broad, mask-normalized luminance only; old wood colour/grain is excluded. */
/** Local Light Tint V1 — actif par défaut ; `?dev=1&tintmap=0` rend l'ancienne teinte globale (comparaison). */
export function useLocalTint(){return diagnosticParam('tintmap')!=='0';}
export function prepareProjectiveLight(source,coverage,occlusion,residual=null){
 const {width:w,height:h}=source,ratio=Math.min(1,512/Math.max(w,h)),sw=Math.max(1,Math.round(w*ratio)),sh=Math.max(1,Math.round(h*ratio));
 const photo=canvas(sw,sh),ctx=photo.getContext('2d',{willReadFrequently:true});ctx.drawImage(raster(w,h,source.data),0,0,sw,sh);const rgb=ctx.getImageData(0,0,sw,sh).data;
 const support=new Uint8ClampedArray(sw*sh*4),weighted=new Uint8ClampedArray(support.length),colour=new Uint8ClampedArray(support.length),values=[];
 for(let y=0;y<sh;y++)for(let x=0;x<sw;x++){const i=y*sw+x,j=Math.min(h-1,Math.floor((y+.5)/ratio))*w+Math.min(w-1,Math.floor((x+.5)/ratio)),s=coverage[j]/255*(1-(occlusion?.[j]||0)/255),v=(linear(rgb[i*4]/255)*.2126+linear(rgb[i*4+1]/255)*.7152+linear(rgb[i*4+2]/255)*.0722)*s;for(let k=0;k<3;k++){support[i*4+k]=Math.round(s*255);weighted[i*4+k]=Math.round(v*255);colour[i*4+k]=Math.round(rgb[i*4+k]*s);}support[i*4+3]=weighted[i*4+3]=colour[i*4+3]=255;}
 const contact=blur(gray(w,h,occlusion),5);
 const sigma=Math.max(sw,sh)*.045,den=blur(raster(sw,sh,support),sigma),num=blur(raster(sw,sh,weighted),sigma),low=new Float32Array(sw*sh);
 for(let i=0;i<low.length;i++){low[i]=num[i*4]/Math.max(den[i*4],1);if(support[i*4]>204&&den[i*4]>1)values.push(low[i]);}
 values.sort((a,b)=>a-b);const median=Math.max(.03,values[Math.floor(values.length/2)]||1),out=new Uint8ClampedArray(sw*sh*4);
 for(let i=0;i<low.length;i++){const gain=den[i*4]<1?1:Math.max(.35,Math.min(1.8,low[i]/median)),packed=Math.round(gain*16384);out[i*4]=packed%256;out[i*4+1]=packed>>8;const x=i%sw,y=Math.floor(i/sw),j=Math.min(h-1,Math.floor((y+.5)/ratio))*w+Math.min(w-1,Math.floor((x+.5)/ratio));const rx=residual?Math.min(residual.width-1,Math.floor((x+.5)*residual.width/sw)):0,ry=residual?Math.min(residual.height-1,Math.floor((y+.5)*residual.height/sh)):0,shadow=residual?.shadow?.[ry*residual.width+rx]||0,observed=Math.max(shadow,Math.min(1,Math.max(0,1-gain)*2));out[i*4+2]=Math.round(255*Math.max(shadow,Math.max(0,contact[j*4]-(occlusion?.[j]||0))/255*observed));out[i*4+3]=255;}
 const result=raster(sw,sh,out);
 /* Local Light Tint V1 : couleur BASSE FRÉQUENCE de la lumière sur le sol = couleur locale du sol (moyennée en sRGB,
    précise sur 8 bits, puis passée en linéaire ; même flou que la luminance) rapportée à sa couleur médiane, ramenée à luminance 1 et bornée
    à ±10 %. Neutre en moyenne par construction : pas de dominante globale (l'ancienne teinte
    unique prenait le soleil délavé pour une lumière froide sur un bois orangé). */
 {const cn=blur(raster(sw,sh,colour),sigma),med=[0,1,2].map(c=>{const a=[];for(let i=0;i<low.length;i++)if(support[i*4]>204&&den[i*4]>1)a.push(cn[i*4+c]/den[i*4]);a.sort((x,y)=>x-y);return Math.max(1e-3,a[Math.floor(a.length/2)]||1);}),tint=new Uint8ClampedArray(sw*sh*4);
  for(let i=0;i<low.length;i++){let r=[1,1,1];if(den[i*4]>=1){r=[0,1,2].map(c=>linear(Math.min(1,cn[i*4+c]/den[i*4]/255))/linear(Math.min(1,med[c]/255)));const l=.2126*r[0]+.7152*r[1]+.0722*r[2];r=r.map(v=>l>0?v/l:1);}for(let c=0;c<3;c++)tint[i*4+c]=Math.round(128+1280*Math.max(-.1,Math.min(.1,r[c]-1)));tint[i*4+3]=255;}
  result.localTint=raster(sw,sh,tint);}
 const rw=residual?.width||1,rh=residual?.height||1,highlights=new Uint8Array(rw*rh);for(let i=0;i<highlights.length;i++)highlights[i]=Math.round(255*Math.min(1,(residual?.light?.[i]||0)+.6*(residual?.mid?.[i]||0)));
 result.reflection=gray(rw,rh,highlights);return result;
}
/* ---------------- Renderer realism V1 ----------------
   Active only when the analysed scene carries `light.realismV1` (server flag
   PPAI_RENDERER_REALISM_V1, OFF by default). `?realism=off` forces the historical
   path for comparison. Maps are decoded and uploaded ONCE per photo; product
   statistics (exposure reference, joint phases) are cached per texture. */
export function realismDisabled(){return diagnosticParam('realism')==='off';}
const realismDecoded=new WeakMap();
function loadDataImage(src){const img=new Image();img.src=src;return img.decode().then(()=>img);}
/** Decode once per realismV1 object; resolves immediately afterwards. */
export function prepareRealism(realism){
 if(!realism||realismDisabled())return null;
 let entry=realismDecoded.get(realism);
 if(!entry){const t0=performance.now();entry=Promise.all([realism.illumination,realism.tint,realism.contact,realism.diffuse,realism.directional].map(m=>m?loadDataImage(m.data):null)).then(([illum,tint,contact,diffuse,directional])=>{const v={illum,tint,contact,diffuse,directional,stats:realism.stats||{},decodeMs:performance.now()-t0};realismDecoded.set(realism,v);return v;});realismDecoded.set(realism,entry);}
 return entry instanceof Promise?entry:Promise.resolve(entry);
}
const SRGB_LINEAR=Float32Array.from({length:256},(_,i)=>{const v=i/255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;});
/** Per texture, computed once: median linear luminance (exposure reference) and, for
 * straight planks, the joint phase of every source row (no fake joint mid-board). */
export function materialStatistics(albedo,sourceW,sourceL,straight){
 const t0=performance.now(),S=albedo.size,d=albedo.data,hist=new Uint32Array(4096);
 for(let i=0;i<S*S;i++){const j=i*4,l=.2126*SRGB_LINEAR[d[j]]+.7152*SRGB_LINEAR[d[j+1]]+.0722*SRGB_LINEAR[d[j+2]];hist[Math.min(4095,Math.floor(l*4096))]++;}
 let acc=0,median=0;for(let b=0;b<4096;b++){acc+=hist[b];if(acc>=S*S/2){median=(b+.5)/4096;break;}}
 let rowPhase=null;
 if(straight){const n=Math.round(1/sourceW),L=Math.round(S*sourceL);rowPhase=[];
  for(let r=0;r<Math.min(n,64);r++){const y0=Math.round(r*S/n)+2,y1=Math.round((r+1)*S/n)-2,e=new Float32Array(S);
   for(let y=y0;y<y1;y++){const row=y*S*4;for(let x=0;x<S;x++){const i=row+x*4,k=row+((x+1)%S)*4;e[x]+=Math.abs((d[i]+d[i+1]+d[i+2])-(d[k]+d[k+1]+d[k+2]));}}
   let best=0,bv=-1;for(let q=0;q<L;q++){let v=0;for(let x=q;x<S;x+=L)v+=e[x];if(v>bv){bv=v;best=q;}}rowPhase.push((best+1)/S);}}
 return {medianLinLum:median,rowPhase,ms:performance.now()-t0};
}
function seedOf(text){let h=2166136261;for(const ch of text)h=Math.imul(h^ch.charCodeAt(0),16777619);return (h>>>0)%997;}
/* ---------------- Material Response V1 ----------------
   Physically-inspired floor material response on top of Realism V1 (flag
   PPAI_MATERIAL_RESPONSE_V1, OFF by default; `?material=off` forces Realism V1).
   GGX specular + Fresnel + roughness + optional micro-normal / board anisotropy /
   luminance shoulder. No environment map, no 3D lights, no manufacturer maps:
   NOT a complete PBR. Geometry is only READ (camera, plane), never changed. */
export const MR_FINISHES={matte:{roughness:.72,specF0:.035},satin:{roughness:.5,specF0:.04},gloss:{roughness:.32,specF0:.045}};
const MR_MICRO={off:0,low:.6,medium:1.5};
export function materialResponseConfig(scene){
 if(typeof location==='undefined')return null;
 const q=diagnosticQuery();if(q.get('material')==='off')return null; // empty query unless dev=1 on a loopback host
 const dev=devDiagnosticsAllowed(),marker=scene.light?.materialResponseV1;
 if(!marker&&!(dev&&q.get('material')==='v1'))return null;
 const bricks=new Set(dev&&q.has('mr')?q.get('mr').split(',').filter(Boolean):(marker?.bricks||['spec','micro','aniso','tone']));
 let finish=(dev&&q.get('finish'))||marker?.finish||'satin';if(!MR_FINISHES[finish]&&!FINISH_CATEGORIES[String(finish).toUpperCase()])finish='satin';
 const finishOverride=Boolean(dev&&q.get('finish')),productFinish=q.get('productfinish')==='off'?false:Boolean(marker?.productFinish||(dev&&q.get('productfinish')==='1'));
 const microKey=(dev&&q.get('micro'))||marker?.micro||'low',microAmp=MR_MICRO[microKey]??MR_MICRO.low;
 const materialAssets=q.get('materialassets')==='off'?false:Boolean(marker?.materialAssets||(dev&&q.get('materialassets')==='1'));
 const debug={spec:1,normal:2,rough:3,light:4}[dev?q.get('mrdebug')||'':'']||0;
 const share=Number(dev&&q.get('share'));
 const sep=q.get('separation')==='off'?new Set():new Set(dev&&q.has('sep')?q.get('sep').split(',').filter(Boolean):['diffuse','budget']);  // 'strength' (evidence-driven confidence) kept dev-only: too conservative with several windows
 return {spec:bricks.has('spec'),micro:bricks.has('micro')&&microAmp>0,aniso:bricks.has('aniso'),tone:bricks.has('tone'),finish,microLevel:microKey,microAmp,debug,lightShare:share>0&&share<=1?share:.25,sep,finishOverride,productFinish,materialAssets};
}
/** Dev diagnostics of the real material asset (never used for colour). */
function materialAssetDiagnostic(asset,use,model,p,w,h){
 const ppm=screenPixelsPerMeter(model.H_image_to_floor,w/2,h*.92),bw=p.w*TILE_METERS,screen=ppm?ppm*bw:null,truePx=asset.albedo?.effectivePixelsPerBoardWidth||null;
 return {productId:asset.productId,hash:asset.hash,sourceKind:asset.sourceKind,assetConfidence:asset.assetConfidence,detailConfidence:asset.detailConfidence,
  fallback:asset.fallback,albedo:use.albedo,warning:use.warning||null,flags:asset.flags||[],microNormalScale:use.microNormalScale,
  sourceWidth:asset.sourceWidth,sourceHeight:asset.sourceHeight,atlas:asset.albedo?{fileWidth:asset.albedo.fileWidth,fileHeight:asset.albedo.fileHeight,trueDetailWidth:asset.albedo.trueDetailWidth,trueDetailHeight:asset.albedo.trueDetailHeight,truePxPerMm:asset.albedo.truePxPerMm}:null,
  realSourceVariants:asset.realSourceVariants,screenPxPerBoardWidthForeground:screen&&Math.round(screen*10)/10,trueSourcePxPerBoardWidth:truePx,
  foregroundMagnification:screen&&truePx?Math.round(screen/truePx*100)/100:null};
}
const v3={sub:(a,b)=>a.map((x,i)=>x-b[i]),add:(a,b)=>a.map((x,i)=>x+b[i]),mul:(a,s)=>a.map(x=>x*s),dot:(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2],norm:a=>{const l=Math.hypot(...a)||1;return a.map(x=>x/l);}};
const smooth=(e0,e1,x)=>{const t=Math.min(1,Math.max(0,(x-e0)/(e1-e0)));return t*t*(3-2*t);};
/** Camera rays, floor normal, board tangent axes and dominant light, from data already known:
 * the calibrated projection (camera + plane), the photo illumination map and the visible floor. */
export function materialResponseGeometry(projection,model,realism,masks,w,h,useEvidence=false){
 const cm=projection?.cameraModel,fp=projection?.floorPlane;
 if(!cm||!fp||!realism?.illum)return null;
 const s=w/(projection.imageWidth||w),f=cm.focalLength*s,cx=cm.principalPoint.x*s,cy=cm.principalPoint.y*s;
 const R=cm.rotation||[1,0,0,0,1,0,0,0,1],C=cm.position||[0,0,0];
 const ray=(x,y)=>{const d=[(x-cx)/f,(y-cy)/f,1];return v3.norm([0,1,2].map(i=>R[i]*d[0]+R[i+3]*d[1]+R[i+6]*d[2]));};
 const toPlane=d=>{const t=v3.dot(fp.normal,v3.sub(fp.originWorld,C))/v3.dot(fp.normal,d);return t>0?v3.add(C,v3.mul(d,t)):null;};
 const project=X=>{const p=[0,1,2].map(i=>R[i*3]*(X[0]-C[0])+R[i*3+1]*(X[1]-C[1])+R[i*3+2]*(X[2]-C[2]));return p[2]>0?[f*p[0]/p[2]+cx,f*p[1]/p[2]+cy]:null;};
 let N=v3.mul(fp.normal,-1);if(v3.dot(N,ray(w/2,h*.95))>0)N=v3.mul(N,-1);  // towards the camera side
 // Visible-floor illumination statistics on the map grid.
 const evidence=useEvidence&&realism.directional?realism.directional:null,src=evidence||realism.illum;
 const gw=src.width,gh=src.height,cv=document.createElement('canvas');cv.width=gw;cv.height=gh;
 const cx2=cv.getContext('2d',{willReadFrequently:true});cx2.drawImage(src,0,0);const px=cx2.getImageData(0,0,gw,gh).data;
 const cells=[];
 for(let gy=0;gy<gh;gy++)for(let gx=0;gx<gw;gx++){const ix=Math.min(w-1,Math.floor((gx+.5)*w/gw)),iy=Math.min(h-1,Math.floor((gy+.5)*h/gh)),j=iy*w+ix;
  if((masks.coverage[j]||0)>127&&((masks.lightingOcclusion||masks.occlusion)?.[j]||0)<20){const k=(gy*gw+gx)*4;cells.push([ix,iy,(px[k]+px[k+1]*256)/16384]);}}
 if(cells.length<32)return null;
 const g=cells.map(c=>c[2]).sort((a,b)=>a-b),q=p=>g[Math.min(g.length-1,Math.floor(p*(g.length-1)))];
 const median=q(.5),p90=q(.9),p99=q(.99);let sw=0,mx=0,my=0;
 // Evidence mode: weights ARE the separated directional excess (not the total illumination).
 const weight=v=>evidence?v:Math.max(0,v-p90);
 for(const [x,y,v] of cells){const wgt=weight(v);sw+=wgt;mx+=wgt*x;my+=wgt*y;}
 let conf=0,L=[...N],centroid=null,arrow=null,spread=null;
 if(sw>0){mx/=sw;my/=sw;centroid=[mx,my];let sv=0;for(const [x,y,v] of cells){const wgt=weight(v);sv+=wgt*((x-mx)**2+(y-my)**2);}
  spread=Math.sqrt(sv/sw)/Math.sqrt(cells.length*(w/gw)*(h/gh));
  const d=ray(mx,my);L=v3.norm(v3.sub(d,v3.mul(N,2*v3.dot(d,N))));  // mirror of the camera ray at the observed highlight
  const peak=evidence?smooth(.15,.6,p99):smooth(1.3,2,p99/Math.max(median,1e-4));
  conf=peak*(1-smooth(.25,.6,spread))*smooth(.05,.2,v3.dot(L,N));
  const Xb=toPlane(d),Lh=v3.norm(v3.sub(L,v3.mul(N,v3.dot(L,N))));if(Xb)arrow=[project(Xb),project(v3.add(Xb,v3.mul(Lh,.6)))];}
 // Floor-UV axes in world space (affine on the plane): image of floorUV + delta, back-projected.
 const Hm=model.H_image_to_floor,inv=invert3(Hm),apply=(M,x,y)=>{const z=M[6]*x+M[7]*y+M[8];return [(M[0]*x+M[1]*y+M[2])/z,(M[3]*x+M[4]*y+M[5])/z];};
 const ref=centroid||[w/2,h*.8],u0=apply(Hm,ref[0],ref[1]),pt=(du,dv)=>{const [x,y]=apply(inv,u0[0]+du,u0[1]+dv);return toPlane(ray(x,y));};
 const X0=pt(0,0),Xu=pt(.2,0),Xv=pt(0,.2);if(!X0||!Xu||!Xv)return null;
 return {camF:[f,f],camC:[cx,cy],camToWorld:R,floorN:N,lightL:L,lightConf:conf,Tu:v3.norm(v3.sub(Xu,X0)),Tv:v3.norm(v3.sub(Xv,X0)),
  light:{direction:L.map(x=>+x.toFixed(4)),confidence:+conf.toFixed(3),centroidPx:centroid&&centroid.map(Math.round),peakOverMedian:evidence?null:+(p99/Math.max(median,1e-4)).toFixed(3),evidenceP99:evidence?+p99.toFixed(4):null,source:evidence?'directional-evidence':'total-illumination',spread:spread==null?null:+spread.toFixed(3),elevationDeg:+(Math.asin(Math.min(1,v3.dot(L,N)))*180/Math.PI).toFixed(1),arrowPx:arrow}};
}
function invert3(m){const [a,b,c,d,e,f,g,h,i]=m,A=e*i-f*h,B=-(d*i-f*g),Cc=d*h-e*g,det=a*A+b*B+c*Cc;return [A,-(b*i-c*h),b*f-c*e,B,a*i-c*g,-(a*f-c*d),Cc,-(a*h-b*g),a*e-b*d].map(x=>x/det);}
function signature(coverage,occlusion){let a=2166136261,b=2166136261;for(let i=0;i<coverage.length;i++){a=Math.imul(a^coverage[i],16777619);b=Math.imul(b^(occlusion?.[i]||0),16777619);}return `${a>>>0}:${b>>>0}`;}
export function createProjectiveV2(){
 const renderer=new Renderer(canvas(1,1));let cached=null,cachedResidual=null,maskKey='',preparations=0,lastMs=0,draws=0,reason=null;const products=new Map();
 let realismUploaded=null,realismUploads=0,realismUploadMs=0,realismInfo=null;const materialStats=new Map();
 let mrGeometry=null,mrKey='',mrComputations=0,mrMs=0,rendererPlacementHash=null;
 return {
  reportFailure(error){reason=`render-error: ${error.message}`;},
  get diagnostics(){return {engine:'projective-v2',rendererPlacementHash,preparations,draws,preparationMs:lastMs,fallbackReason:reason,lighting:realismInfo?.active?'renderer-realism-v1 (photo illumination + contact maps)':'linear luminance + observed contact/reflection residuals',absoluteScale:'inherited; not measured',realism:realismInfo?{...realismInfo,uploads:realismUploads,uploadMs:realismUploadMs,materialStatsCached:materialStats.size}:null};},
  draw({source,masks,scene,surfaces,target,shading,residual}){
   reason=null;if(scene.floorZones.length!==1){reason='multiple-floor-zones';return false;}
   const zone=scene.floorZones[0],surface=surfaces.get(zone.surfaceId);if(!surface){reason='missing-surface';return false;}
   if(surface.material.surfaceFamily==='exterior_deck'){reason='exterior-spacing';return false;}
   const {width:w,height:h}=source,transform=zoneTransform(zone,w,h);if(!transform){reason='invalid-projection';return false;}
   const coverage=masks.coverage,occ=masks.occlusion,key=signature(coverage,occ);
   if(cached!==source||key!==maskKey||cachedResidual!==residual){const start=performance.now();renderer.texture('photo',raster(w,h,source.data));{const up=w/Math.max(1,scene.image?.width||w),sg=edgeSmoothing()&&up>1.15?.55*up:0;renderer.texture('floorMask',gray(w,h,sg?smoothMask(coverage,w,h,sg):coverage));renderer.texture('occluderMask',gray(w,h,sg?smoothMask(occ,w,h,sg):occ));}const lighting=prepareProjectiveLight(masks.lightingSource||source,coverage,masks.lightingOcclusion||occ,residual);renderer.texture('lighting',lighting);renderer.texture('reflection',lighting.reflection);if(lighting.localTint)renderer.texture('localTint',lighting.localTint);cached=source;cachedResidual=residual;maskKey=key;preparations++;lastMs=performance.now()-start;}
   const {config,maps,material}=surface,albedo=maps.albedo[0];let productKey=products.get(albedo);
   if(!productKey){productKey=`material-${draws}-${products.size}`;renderer.texture(productKey,raster(albedo.size,albedo.size,new Uint8ClampedArray(albedo.data)),true);products.set(albedo,productKey);if(products.size>8){const [old,textureKey]=products.entries().next().value;renderer.gl.deleteTexture(renderer.textures.get(textureKey));renderer.textures.delete(textureKey);products.delete(old);}}
   // Realism V1: maps decoded during renderer.preparer(); uploaded once per photo.
   const realism=scene.light?.realismV1&&!realismDisabled()?realismDecoded.get(scene.light.realismV1):null,live=Boolean(realism)&&!(realism instanceof Promise);
   if(live&&realismUploaded!==realism){const t=performance.now();renderer.texture('illumMap',realism.illum);renderer.texture('tintMap',realism.tint);renderer.texture('contactMap',realism.contact);if(realism.diffuse){renderer.texture('diffuseMap',realism.diffuse);renderer.texture('dirMap',realism.directional);}renderer.gl.finish();realismUploadMs=performance.now()-t;realismUploads++;realismUploaded=realism;}
   const p=physicalPattern(material,config),M=transform.M,H=M.map((v,i)=>v*(i<3?zone.plane.meters.width:i<6?zone.plane.meters.depth:1));
   // Placement E2E V1: hash of the placement EXACTLY handed to the shader (raster px -> metres), in source px.
   {const sx=w/scene.image.width,sy=h/scene.image.height,Hs=[H[0]*sx,H[1]*sy,H[2],H[3]*sx,H[4]*sy,H[5],H[6]*sx,H[7]*sy,H[8]],F=invertPlacement(Hs);rendererPlacementHash=F?placementHash(describePlacement(F)):null;}
   const model={width:w,height:h,H_image_to_floor:H,floorOffset:[zone.plane.origin.u+(config.patternOffset?.u||0),zone.plane.origin.v+(config.patternOffset?.v||0)],baseOrientation:zone.plane.rotationDeg||0};
   const product={id:productKey,textureKey:productKey,sourceW:p.sourceW,sourceL:p.sourceL,period:p.period};
   let realismState={};
   if(live){const straight=p.type===1;let ms=materialStats.get(albedo);if(!ms){ms=materialStatistics(albedo,p.sourceW,p.sourceL,straight);materialStats.set(albedo,ms);if(materialStats.size>16)materialStats.delete(materialStats.keys().next().value);}
    const exposure=Math.min(1,Math.max(.6,Math.sqrt((realism.stats.sourceFloorLinearLum||ms.medianLinLum)/Math.max(ms.medianLinLum,1e-4))));
    const seed=seedOf(`${material.id}|${p.type}|${config.width}|${config.plankLength}`);
    realismState={useIllum:true,useContact:true,useVariation:straight,useJointFix:straight,exposure,materialSeed:seed,rowPhase:ms.rowPhase};
    realismInfo={active:true,version:realism.stats.version,exposure,materialSeed:seed,variation:straight,jointFix:straight,materialStatsMs:ms.ms,decodeMs:realism.decodeMs,chosenCoringK:realism.stats.chosenCoringK,leakageSlope:realism.stats.leakageSlope};
    const mrc=materialResponseConfig(scene);
    if(mrc){const sepOn=Boolean(realism.diffuse),useEvidence=sepOn&&mrc.sep.has('strength'),key=`${maskKey}|${JSON.stringify(zone.plane.projection?.metric)}|${w}x${h}|${useEvidence}`;
     if(key!==mrKey||mrGeometry?.realism!==realism){const t=performance.now();mrGeometry=materialResponseGeometry(zone.plane.projection,model,realism,masks,w,h,useEvidence);if(mrGeometry)mrGeometry.realism=realism;mrKey=key;mrComputations++;mrMs=performance.now()-t;}
     if(mrGeometry){const th=((config.angle||0)+(zone.plane.rotationDeg||0))*Math.PI/180,c=Math.cos(th),sn=Math.sin(th);
      const T=[0,1,2].map(i=>c*mrGeometry.Tu[i]-sn*mrGeometry.Tv[i]);
      // Finish actually sent to the shader, with its provenance (never silent).
      const pf=mrc.productFinish&&!mrc.finishOverride&&config.productFinish?normalizeFinish(config.productFinish):null;
      const cat=FINISH_CATEGORIES[String(mrc.finish).toUpperCase()],fin=pf?{roughness:pf.roughness,specF0:pf.specF0}:cat?{roughness:cat.roughness,specF0:cat.specF0}:MR_FINISHES[mrc.finish];
      const finishInfo=pf?{source:pf.fallback?'product-fallback-satin':'product',category:pf.category,confidence:pf.confidence,raw:pf.raw,surfaceTokens:pf.surfaceTokens}:{source:mrc.finishOverride?'dev-override':'marker-default',category:mrc.finish.toUpperCase(),raw:config.productFinish||null};
      // Material Assets V1: only the micro-normal PROXY is attenuated when the albedo's fine detail is not real.
      const asset=mrc.materialAssets?config.materialAsset||null:null,use=asset?albedoInUse(asset,material):null,microScale=use?use.microNormalScale:1;
      realismState.materialResponse={...mrc,microAmp:mrc.microAmp*microScale,camF:mrGeometry.camF,camC:mrGeometry.camC,camToWorld:mrGeometry.camToWorld,floorN:mrGeometry.floorN,lightL:mrGeometry.lightL,boardT:T,lightConf:mrGeometry.lightConf,
       roughness:fin.roughness,specF0:fin.specF0,roughVar:.04,anisotropy:.3,lightShare:mrc.lightShare,texel:1/albedo.size,straight,sepDiffuse:sepOn&&mrc.sep.has('diffuse'),sepBudget:sepOn&&mrc.sep.has('budget'),srcFloorLum:realism.stats.sourceFloorLinearLum||0};
      realismInfo.materialResponse={active:true,finish:pf?pf.category:mrc.finish,finishInfo,roughness:fin.roughness,specF0:fin.specF0,bricks:{spec:mrc.spec,micro:mrc.micro,aniso:mrc.aniso&&straight,tone:mrc.tone},micro:mrc.micro?mrc.microAmp*microScale:0,microNormalScale:microScale,materialAsset:asset?materialAssetDiagnostic(asset,use,model,p,w,h):null,microLevel:mrc.microLevel,lightShare:mrc.lightShare,separation:sepOn?{diffuse:mrc.sep.has('diffuse'),budget:mrc.sep.has('budget'),strength:useEvidence}:null,straightBoards:straight,debug:mrc.debug,light:mrGeometry.light,geometryComputations:mrComputations,geometryMs:mrMs};}
     else realismInfo.materialResponse={active:false,reason:'no-camera-or-plane'};}}
   else realismInfo=scene.light?.realismV1?{active:false,reason:realismDisabled()?'disabled-by-query':'maps-not-decoded'}:null;
   renderer.draw(model,product,{translation:[0,0],scale:1},{...realismState,mode:0,materialScale:config.scale||1,orientation:config.angle||0,widthM:p.w*TILE_METERS,lengthM:p.l*TILE_METERS,chevronAngle:p.angle*180/Math.PI,pattern:p.type,finishGloss:maps.surface?.clearcoat||0,lightTint:(useLocalTint()?null:shading?.lightTint)||[1,1,1],useLocalTint:useLocalTint(),linearRGB:true,mipmap:true,anisotropy:renderer.maxAnisotropy},w,h);
   const ctx=target.getContext('2d');ctx.clearRect(0,0,w,h);ctx.drawImage(renderer.canvas,0,0);draws++;return true;
  }
 };
}
