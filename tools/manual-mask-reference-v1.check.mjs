/** Controlled mask-only counterfactual; production files/scenes are never changed. */
import fs from 'node:fs';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
const {chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE);
const root='review/manual-mask-reference-v1',base='http://127.0.0.1:8000';
const raw=JSON.parse(fs.readFileSync('web/data/scenes/petite-piece.json','utf8'));
const approval=JSON.parse(fs.readFileSync('review/placement-assisted-v3/petite-piece/calibration.json','utf8'));
const browser=await chromium.launch({channel:'chrome',headless:true});
const watchdog=setTimeout(()=>browser.close(),120000);
try{
 const page=await browser.newPage({viewport:{width:390,height:844},deviceScaleFactor:2});page.setDefaultTimeout(90000);
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/__reference-source',r=>r.fulfill({contentType:'image/png',body:fs.readFileSync(root+'/01-original.png')}));
 await page.route('**/__reference-alpha',r=>r.fulfill({contentType:'image/png',body:fs.readFileSync(root+'/03-reference-alpha.png')}));
 await page.route('**/__reference-current-alpha',r=>r.fulfill({contentType:'image/png',body:fs.readFileSync(root+'/02-current-alpha.png')}));
 await page.goto(base+'/tools/product-concept.html?dev=1&prefetch=0');await page.waitForFunction(()=>window.__concept?.adapter.connecte);
 const referenceMeta=JSON.parse(fs.readFileSync(root+'/reference.json','utf8'));
 const out=await page.evaluate(async({raw,approval,base,referenceMeta})=>{
  const a=window.__concept.adapter,c=window.__concept;
  if(!await a.openPhotoScene(raw,base+'/__reference-source'))throw Error(a.refusScene);
  a.confirmPlacement({guides:approval.guides,edited:approval.edited,scale:1,provenance:'fixed-reference-experiment'});
  const profile=c.PREMIBEL_DEMO_PRODUCTS.find(p=>p.id==='BTRPF39009').renderProfile;
  await a.applyProfile(profile,0);
  const s=a.diagnosticSnapshot(),w=s.size.width,h=s.size.height;
  const png=cv=>cv.toDataURL('image/png').split(',')[1];
  const pixels=cv=>cv.getContext('2d').getImageData(0,0,w,h).data;
  const hash=async value=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',typeof value==='string'?new TextEncoder().encode(value):value))).map(v=>v.toString(16).padStart(2,'0')).join('');
  const geometry=JSON.stringify(s.scene.floorZones.map(z=>z.plane.projection.metric));
  const lightHash=await hash(JSON.stringify(s.scene.light)),photoHash=await hash(pixels(s.photo));
  const load=async path=>{const im=new Image();im.src=base+path;await im.decode();if(im.naturalWidth!==w||im.naturalHeight!==h)throw Error('Reference source dimensions differ');const cv=document.createElement('canvas');cv.width=w;cv.height=h;cv.getContext('2d').drawImage(im,0,0);const bytes=pixels(cv),mask=new Uint8ClampedArray(w*h);for(let i=0;i<mask.length;i++)mask[i]=bytes[4*i];return mask};
  const reference=await load('/__reference-alpha'),oldFile=await load('/__reference-current-alpha');
  const actual=s.masks.occlusion,saved=new Uint8ClampedArray(actual),builds=s.masks.occlusionSafety.builds;
  let maskDifference=0;for(let i=0;i<saved.length;i++)maskDifference=Math.max(maskDifference,Math.abs(saved[i]-oldFile[i]));
  if(maskDifference!==0)throw Error('Frozen reference mask differs from current engine: '+maskDifference);
  const images={};
  try{
   images.current=png(await a.diagnosticCompositeFrame(0,profile,0));
   images.currentNoContact=png(await a.diagnosticCompositeFrame(5,profile,0));
   actual.set(reference);
   const candidate=await a.diagnosticCompositeFrame(0,profile,0);
   images.reference=png(candidate);
   const rendered=new Uint8ClampedArray(pixels(candidate)),source=pixels(s.photo);
   images.referenceNoContact=png(await a.diagnosticCompositeFrame(5,profile,0));
   // Feed the same traced contour through the EXISTING mask/refiner/Conservative builder.
   // Install only its final alpha in the original renderer to freeze global lighting.
   const {createSceneMasks}=await import('/web/scene/mask.js');
   const candidateScene=structuredClone(s.scene);
   const target=candidateScene.occluders.find(o=>o.id==='chaise-pied-avant-droit');
   if(!target)throw Error('Stored target occluder missing');
   target.polygon=referenceMeta.polygonSourcePx.map(([x,y])=>({x:x/w,y:y/h}));
   const nativeMasks=createSceneMasks(candidateScene,w,h,s.photo.getContext('2d').getImageData(0,0,w,h),{width:w,height:h});
   const nativeAlpha=new Uint8ClampedArray(nativeMasks.occlusion);
   actual.set(nativeAlpha);
   images.correctedContourPipeline=png(await a.diagnosticCompositeFrame(0,profile,0));
   const alphaCanvas=document.createElement('canvas');alphaCanvas.width=w;alphaCanvas.height=h;
   const alphaContext=alphaCanvas.getContext('2d'),alphaImage=alphaContext.createImageData(w,h);
   for(let i=0;i<nativeAlpha.length;i++)alphaImage.data.set([nativeAlpha[i],nativeAlpha[i],nativeAlpha[i],255],4*i);
   alphaContext.putImageData(alphaImage,0,0);images.correctedContourPipelineAlpha=png(alphaCanvas);
   const nativeStats=nativeMasks.occlusionSafety;

   const after=a.diagnosticSnapshot();
   if(JSON.stringify(after.scene.floorZones.map(z=>z.plane.projection.metric))!==geometry)throw Error('Geometry changed');
   if(await hash(JSON.stringify(after.scene.light))!==lightHash)throw Error('Light data changed');
   if(await hash(pixels(after.photo))!==photoHash)throw Error('Source RGB changed');
   if(after.masks.occlusionSafety.builds!==builds)throw Error('Photo analysis reran');
   let protectedRgbMax=0,protectedCount=0;
   for(let i=0;i<reference.length;i++)if(reference[i]===255){protectedCount++;for(let k=0;k<3;k++)protectedRgbMax=Math.max(protectedRgbMax,Math.abs(rendered[4*i+k]-source[4*i+k]));}
   return {images,correctedContourPipelineStats:nativeStats,sourceSize:[w,h],geometry:JSON.parse(geometry),geometryUnchanged:true,lightHash,lightUnchanged:true,sourceHash:photoHash,sourceUnchanged:true,profile:'BTRPF39009',angle:0,photoBuildsBefore:builds,photoBuildsAfter:after.masks.occlusionSafety.builds,baselineMaskDifference:maskDifference,opaqueSourceRgbMaxDifference:protectedRgbMax,opaqueSourcePixels:protectedCount,humanGT:false,referenceStatus:'AGENT_TRACED_AWAITING_HUMAN_VALIDATION',method:'Overwrite only final foreground alpha in the specified floor ROI; same existing V4 shader, material, light and camera. No inverse unmix or model inference.'};
  }finally{actual.set(saved);}
 },{raw,approval,base,referenceMeta});
 assert.equal(out.opaqueSourceRgbMaxDifference,0);assert.deepEqual(errors,[]);
 for(const [name,data]of Object.entries(out.images))fs.writeFileSync(root+'/'+name+'-final.png',Buffer.from(data,'base64'));
 delete out.images;
 fs.writeFileSync(root+'/render-test.json',JSON.stringify(out,null,2));
 console.log('PASS controlled mask comparison',out.sourceSize,out.geometryUnchanged,out.lightUnchanged,out.opaqueSourceRgbMaxDifference);
}finally{clearTimeout(watchdog);await browser.close()}
