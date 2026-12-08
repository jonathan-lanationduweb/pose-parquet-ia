import fs from 'node:fs';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
const {chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE);
const root='review/edge-compositing-v1',base='http://127.0.0.1:8000';
const browser=await chromium.launch({channel:'chrome',headless:true});
const watchdog=setTimeout(()=>browser.close(),180000),results=[];
try{
 const page=await browser.newPage({viewport:{width:390,height:844},deviceScaleFactor:2});
 page.setDefaultTimeout(90000);
 for(const id of ['thin-legs','sofa','plant','petite-piece'])await page.route('**/__edge-source/'+id,r=>r.fulfill({contentType:'image/png',body:fs.readFileSync('review/conservative-occlusion-v1/'+id+'/01-original.png')}));
 await page.goto(base+'/tools/product-concept.html?dev=1&prefetch=0');await page.waitForFunction(()=>window.__concept?.adapter.connecte);
 for(const id of ['thin-legs','sofa','plant','petite-piece']){
  const raw=JSON.parse(fs.readFileSync(id==='petite-piece'?'web/data/scenes/petite-piece.json':`review/parquet-placement/${id}/new.json`,'utf8'));
  const approval=JSON.parse(fs.readFileSync(`review/placement-assisted-v3/${id}/calibration.json`));
  const out=await page.evaluate(async({raw,approval,url})=>{
   const c=window.__concept,a=c.adapter;if(!await a.openPhotoScene(raw,url))throw Error(a.refusScene);
   a.confirmPlacement({guides:approval.guides,edited:approval.edited,scale:1});
   const profile=c.PREMIBEL_DEMO_PRODUCTS.find(p=>p.id==='BTRPF39009').renderProfile;
   const frame=await a.applyProfile(profile,0),s=a.diagnosticSnapshot(),png=cv=>cv.toDataURL().split(',')[1];
   if(frame.width!==s.scene.image.width||frame.height!==s.scene.image.height)throw Error('Not source resolution');
   const mask=values=>{const cv=document.createElement('canvas');cv.width=frame.width;cv.height=frame.height;const ctx=cv.getContext('2d'),im=ctx.createImageData(cv.width,cv.height);for(let i=0;i<values.length;i++){im.data.set([values[i],values[i],values[i],255],i*4)}ctx.putImageData(im,0,0);return png(cv)};
   const group=kind=>{const cv=document.createElement('canvas');cv.width=frame.width;cv.height=frame.height;const ctx=cv.getContext('2d');ctx.fillStyle='#fff';for(const o of s.scene.occluders.filter(o=>kind==='rug'?o.kind==='rug':['furniture','rug','mask-opening'].includes(o.kind))){ctx.beginPath();for(let i=0;i<o.polygon.length;i++){const p=o.polygon[i];if(!i)ctx.moveTo(p.x*cv.width,p.y*cv.height);else ctx.lineTo(p.x*cv.width,p.y*cv.height)}ctx.closePath();ctx.fill()}return png(cv)};
   const images={original:png(s.photo),current:png(frame),alpha:mask(s.masks.occlusion),logical:mask(s.masks.confirmedOccluderMask),floor:mask(s.masks.coverage),rug:group('rug'),objects:group('objects')};
   images.floorOnly=png(await a.diagnosticForegroundFrame(profile,0));
   return {images,geometry:s.scene.floorZones.map(z=>z.plane.projection.metric),width:frame.width,height:frame.height,sourceRole:'master, no downscale',baseBuilds:s.masks.occlusionSafety.builds};
  },{raw,approval,url:base+'/__edge-source/'+id});
  const baseline=JSON.parse(fs.readFileSync(`review/conservative-occlusion-v1/${id}/quality.json`));assert.deepEqual(out.geometry,baseline.geometry);
  fs.mkdirSync(`${root}/${id}`,{recursive:true});for(const [key,value]of Object.entries(out.images))fs.writeFileSync(`${root}/${id}/${key}.png`,Buffer.from(value,'base64'));delete out.images;results.push({scene:id,...out});console.log('SOURCE',id,out.width,out.height);
 }
 fs.writeFileSync(root+'/capture.json',JSON.stringify(results,null,2));
}finally{clearTimeout(watchdog);await browser.close()}
