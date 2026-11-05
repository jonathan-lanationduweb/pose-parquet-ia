/** Production bridge to the independent V2 shader. No frozen demo assets. */
import {Renderer} from './projective-v2-core.js';
import {zoneTransform} from './geometry.js';
import {physicalPattern} from './world-pattern.js';
import {TILE_METERS} from './texture.js';

const canvas=(w,h)=>{const c=document.createElement('canvas');c.width=w;c.height=h;return c;};
function raster(w,h,data){const c=canvas(w,h);c.getContext('2d').putImageData(new ImageData(data,w,h),0,0);return c;}
function gray(w,h,values){const data=new Uint8ClampedArray(w*h*4);for(let i=0;i<w*h;i++){data[i*4]=data[i*4+1]=data[i*4+2]=values?.[i]||0;data[i*4+3]=255;}return raster(w,h,data);}
function blur(image,sigma){const c=canvas(image.width,image.height),ctx=c.getContext('2d');ctx.filter=`blur(${sigma}px)`;ctx.drawImage(image,0,0);return ctx.getImageData(0,0,c.width,c.height).data;}
const linear=v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4;
/** Broad, mask-normalized luminance only; old wood colour/grain is excluded. */
export function prepareProjectiveLight(source,coverage,occlusion,residual=null){
 const {width:w,height:h}=source,ratio=Math.min(1,512/Math.max(w,h)),sw=Math.max(1,Math.round(w*ratio)),sh=Math.max(1,Math.round(h*ratio));
 const photo=canvas(sw,sh),ctx=photo.getContext('2d',{willReadFrequently:true});ctx.drawImage(raster(w,h,source.data),0,0,sw,sh);const rgb=ctx.getImageData(0,0,sw,sh).data;
 const support=new Uint8ClampedArray(sw*sh*4),weighted=new Uint8ClampedArray(support.length),values=[];
 for(let y=0;y<sh;y++)for(let x=0;x<sw;x++){const i=y*sw+x,j=Math.min(h-1,Math.floor((y+.5)/ratio))*w+Math.min(w-1,Math.floor((x+.5)/ratio)),s=coverage[j]/255*(1-(occlusion?.[j]||0)/255),v=(linear(rgb[i*4]/255)*.2126+linear(rgb[i*4+1]/255)*.7152+linear(rgb[i*4+2]/255)*.0722)*s;for(let k=0;k<3;k++){support[i*4+k]=Math.round(s*255);weighted[i*4+k]=Math.round(v*255);}support[i*4+3]=weighted[i*4+3]=255;}
 const contact=blur(gray(w,h,occlusion),5);
 const sigma=Math.max(sw,sh)*.045,den=blur(raster(sw,sh,support),sigma),num=blur(raster(sw,sh,weighted),sigma),low=new Float32Array(sw*sh);
 for(let i=0;i<low.length;i++){low[i]=num[i*4]/Math.max(den[i*4],1);if(support[i*4]>204&&den[i*4]>1)values.push(low[i]);}
 values.sort((a,b)=>a-b);const median=Math.max(.03,values[Math.floor(values.length/2)]||1),out=new Uint8ClampedArray(sw*sh*4);
 for(let i=0;i<low.length;i++){const gain=den[i*4]<1?1:Math.max(.35,Math.min(1.8,low[i]/median)),packed=Math.round(gain*16384);out[i*4]=packed%256;out[i*4+1]=packed>>8;const x=i%sw,y=Math.floor(i/sw),j=Math.min(h-1,Math.floor((y+.5)/ratio))*w+Math.min(w-1,Math.floor((x+.5)/ratio));const rx=residual?Math.min(residual.width-1,Math.floor((x+.5)*residual.width/sw)):0,ry=residual?Math.min(residual.height-1,Math.floor((y+.5)*residual.height/sh)):0,shadow=residual?.shadow?.[ry*residual.width+rx]||0,observed=Math.max(shadow,Math.min(1,Math.max(0,1-gain)*2));out[i*4+2]=Math.round(255*Math.max(shadow,Math.max(0,contact[j*4]-(occlusion?.[j]||0))/255*observed));out[i*4+3]=255;}
 const result=raster(sw,sh,out);
 const rw=residual?.width||1,rh=residual?.height||1,highlights=new Uint8Array(rw*rh);for(let i=0;i<highlights.length;i++)highlights[i]=Math.round(255*Math.min(1,(residual?.light?.[i]||0)+.6*(residual?.mid?.[i]||0)));
 result.reflection=gray(rw,rh,highlights);return result;
}
function signature(coverage,occlusion){let a=2166136261,b=2166136261;for(let i=0;i<coverage.length;i++){a=Math.imul(a^coverage[i],16777619);b=Math.imul(b^(occlusion?.[i]||0),16777619);}return `${a>>>0}:${b>>>0}`;}
export function createProjectiveV2(){
 const renderer=new Renderer(canvas(1,1));let cached=null,cachedResidual=null,maskKey='',preparations=0,lastMs=0,draws=0,reason=null;const products=new Map();
 return {
  reportFailure(error){reason=`render-error: ${error.message}`;},
  get diagnostics(){return {engine:'projective-v2',preparations,draws,preparationMs:lastMs,fallbackReason:reason,lighting:'linear luminance + observed contact/reflection residuals',absoluteScale:'inherited; not measured'};},
  draw({source,masks,scene,surfaces,target,shading,residual}){
   reason=null;if(scene.floorZones.length!==1){reason='multiple-floor-zones';return false;}
   const zone=scene.floorZones[0],surface=surfaces.get(zone.surfaceId);if(!surface){reason='missing-surface';return false;}
   if(surface.material.surfaceFamily==='exterior_deck'){reason='exterior-spacing';return false;}
   const {width:w,height:h}=source,transform=zoneTransform(zone,w,h);if(!transform){reason='invalid-projection';return false;}
   const coverage=masks.coverage,occ=masks.occlusion,key=signature(coverage,occ);
   if(cached!==source||key!==maskKey||cachedResidual!==residual){const start=performance.now();renderer.texture('photo',raster(w,h,source.data));renderer.texture('floorMask',gray(w,h,coverage));renderer.texture('occluderMask',gray(w,h,occ));const lighting=prepareProjectiveLight(source,coverage,occ,residual);renderer.texture('lighting',lighting);renderer.texture('reflection',lighting.reflection);cached=source;cachedResidual=residual;maskKey=key;preparations++;lastMs=performance.now()-start;}
   const {config,maps,material}=surface,albedo=maps.albedo[0];let productKey=products.get(albedo);
   if(!productKey){productKey=`material-${draws}-${products.size}`;renderer.texture(productKey,raster(albedo.size,albedo.size,new Uint8ClampedArray(albedo.data)),true);products.set(albedo,productKey);if(products.size>8){const [old,textureKey]=products.entries().next().value;renderer.gl.deleteTexture(renderer.textures.get(textureKey));renderer.textures.delete(textureKey);products.delete(old);}}
   const p=physicalPattern(material,config),M=transform.M,H=M.map((v,i)=>v*(i<3?zone.plane.meters.width:i<6?zone.plane.meters.depth:1));
   const model={width:w,height:h,H_image_to_floor:H,floorOffset:[zone.plane.origin.u+(config.patternOffset?.u||0),zone.plane.origin.v+(config.patternOffset?.v||0)],baseOrientation:zone.plane.rotationDeg||0};
   const product={id:productKey,textureKey:productKey,sourceW:p.sourceW,sourceL:p.sourceL,period:p.period};
   renderer.draw(model,product,{translation:[0,0],scale:1},{mode:0,materialScale:config.scale||1,orientation:config.angle||0,widthM:p.w*TILE_METERS,lengthM:p.l*TILE_METERS,chevronAngle:p.angle*180/Math.PI,pattern:p.type,finishGloss:maps.surface?.clearcoat||0,lightTint:shading?.lightTint||[1,1,1],linearRGB:true,mipmap:true,anisotropy:renderer.maxAnisotropy},w,h);
   const ctx=target.getContext('2d');ctx.clearRect(0,0,w,h);ctx.drawImage(renderer.canvas,0,0);draws++;return true;
  }
 };
}
