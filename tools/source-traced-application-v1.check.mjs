/** Real before/after render with frozen camera; normal catalogue route is also exercised. */
import fs from 'node:fs';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
const {chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE);
const root='review/source-traced-application-v1',base='http://127.0.0.1:8000',browser=await chromium.launch({channel:'chrome',headless:true});
const watchdog=setTimeout(()=>browser.close(),240000),rows=[];
try{
 for(const variant of ['before','after']){
  const p=await browser.newPage({viewport:{width:1440,height:900},deviceScaleFactor:2});p.setDefaultTimeout(90000);
  const errors=[];p.on('pageerror',e=>errors.push(e.message));
  if(variant==='before')for(const file of ['schema.js','mask.js'])await p.route('**/web/scene/'+file,r=>r.fulfill({contentType:'text/javascript',body:fs.readFileSync(root+'/baseline/web/scene/'+file)}));
  for(const id of ['petite-piece','thin-legs','sofa','plant','chambre'])await p.route('**/__source-application/'+id,r=>r.fulfill({contentType:'image/png',body:fs.readFileSync(`review/conservative-occlusion-v1/${id}/01-original.png`)}));
  await p.goto(base+'/tools/product-concept.html?dev=1&prefetch=0');await p.waitForFunction(()=>window.__concept?.adapter.connecte);
  for(const id of ['petite-piece','thin-legs','sofa','plant','chambre']){
   const rawPath=id==='petite-piece'?(variant==='before'?root+'/baseline/web/data/scenes/petite-piece.json':'web/data/scenes/petite-piece.json'):['sofa','plant','thin-legs'].includes(id)?`review/parquet-placement/${id}/new.json`:`web/data/scenes/${id}.json`;
   const raw=JSON.parse(fs.readFileSync(rawPath,'utf8')),approval=JSON.parse(fs.readFileSync(`review/placement-assisted-v3/${id}/calibration.json`,'utf8'));
   const out=await p.evaluate(async({raw,approval,url,id,variant})=>{
    const c=window.__concept,a=c.adapter;if(!await a.openPhotoScene(raw,url))throw Error(a.refusScene);a.confirmPlacement({guides:approval.guides,edited:approval.edited,scale:1});
    const frame=await a.applyProfile(c.PREMIBEL_DEMO_PRODUCTS.find(p=>p.id==='BTRPF39009').renderProfile,0);if(!frame)throw Error('No frame');const s=a.diagnosticSnapshot(),w=frame.width,h=frame.height,n=w*h;
    const photo=s.photo.getContext('2d').getImageData(0,0,w,h).data,rendered=frame.getContext('2d').getImageData(0,0,w,h).data,alpha=new Uint8Array(s.masks.occlusion);
    const hash=async bytes=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))).map(x=>x.toString(16).padStart(2,'0')).join('');
    const cv=document.createElement('canvas');cv.width=w;cv.height=h;const ctx=cv.getContext('2d'),im=ctx.createImageData(w,h);for(let i=0;i<n;i++)im.data.set([alpha[i],alpha[i],alpha[i],255],i*4);ctx.putImageData(im,0,0);
    let max=0;for(let i=0;i<n;i++)if(alpha[i]===255)for(let k=0;k<3;k++)max=Math.max(max,Math.abs(rendered[4*i+k]-photo[4*i+k]));
    const result={scene:id,variant,size:[w,h],geometry:s.scene.floorZones.map(z=>z.plane.projection.metric),photoHash:await hash(photo),alphaHash:await hash(alpha),frameHash:await hash(rendered),sourceRgbMax:max,stats:s.masks.occlusionSafety,frame:frame.toDataURL().split(',')[1],alpha:cv.toDataURL().split(',')[1]};
    if(id==='petite-piece'&&variant==='after'){
     if(s.scene.occluders.find(o=>o.id==='chaise-pied-avant-droit').contourPolicy!=='source-traced')throw Error('Policy lost in normalizer');
     const builds=s.masks.occlusionSafety.builds;
     for(const productId of ['CHENF36014','POINF36005'])await a.applyProfile(c.PREMIBEL_DEMO_PRODUCTS.find(p=>p.id===productId).renderProfile,0);
     if(s.masks.occlusionSafety.builds!==builds)throw Error('Product recomputed photo masks');result.productMaskBuilds=builds;
    }
    return result;
   },{raw,approval,url:base+'/__source-application/'+id,id,variant});
   assert.equal(out.sourceRgbMax,0);const folder=`${root}/${id}`;fs.mkdirSync(folder,{recursive:true});for(const key of ['frame','alpha']){fs.writeFileSync(`${folder}/${variant}-${key}.png`,Buffer.from(out[key],'base64'));delete out[key]}
   if(variant==='after'){
    const old=rows.find(r=>r.scene===id&&r.variant==='before');assert.deepEqual(out.geometry,old.geometry);assert.equal(out.photoHash,old.photoHash);
    if(id!=='petite-piece'){assert.equal(out.alphaHash,old.alphaHash,id+' masks changed');assert.equal(out.frameHash,old.frameHash,id+' render changed')}
    else{assert.equal(out.stats.sourceTracedCount,1);assert.notEqual(out.alphaHash,old.alphaHash)}
   }
   rows.push(out);console.log('PASS',variant,id,out.stats.sourceTracedCount||0);
  }
  // Ordinary catalogue loading, at desktop and mobile viewport sizes, no diagnostic alpha override.
  if(variant==='after')for(const width of [1440,390]){
   await p.setViewportSize({width,height:900});const approval=JSON.parse(fs.readFileSync('review/placement-assisted-v3/petite-piece/calibration.json','utf8'));
   const result=await p.evaluate(async({approval})=>{
    const a=window.__concept.adapter,c=window.__concept;if(!await a.openRoom('petite-piece'))throw Error('Catalogue open failed');a.confirmPlacement({guides:approval.guides,edited:approval.edited,scale:1});const frame=await a.applyProfile(c.PREMIBEL_DEMO_PRODUCTS.find(p=>p.id==='BTRPF39009').renderProfile,0);if(!frame)throw Error('No catalogue render');const s=a.diagnosticSnapshot();return {size:s.size,stats:s.masks.occlusionSafety,frame:frame.toDataURL().split(',')[1]};
   },{approval});assert.equal(result.stats.sourceTracedCount,1);fs.writeFileSync(`${root}/catalogue-${width}.png`,Buffer.from(result.frame,'base64'));delete result.frame;rows.push({route:'catalogue',viewport:width,...result});
  }
  assert.deepEqual(errors,[]);await p.close();
 }
 fs.writeFileSync(root+'/render-tests.json',JSON.stringify(rows,null,2));console.log('PASS all control scenes unchanged; actual catalogue desktop/mobile, source RGB and cache');
}finally{clearTimeout(watchdog);await browser.close()}
