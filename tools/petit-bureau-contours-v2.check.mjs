/** Two real materials, the same frozen placement, before/after source contour data. */
import fs from 'node:fs';import assert from 'node:assert/strict';import {createRequire} from 'node:module';
const {chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE);
const root='review/petit-bureau-contours-v2',base='http://127.0.0.1:8000',browser=await chromium.launch({channel:'chrome',headless:true});
const watchdog=setTimeout(()=>browser.close(),180000),rows=[];
try{
 const p=await browser.newPage({viewport:{width:1440,height:900},deviceScaleFactor:2});p.setDefaultTimeout(45000);const errors=[];p.on('pageerror',e=>errors.push(e.message));
 await p.route('**/__bureau-master',r=>r.fulfill({contentType:'image/png',body:fs.readFileSync('review/manual-mask-reference-v1/01-original.png')}));
 await p.route('**/*',r=>{const u=new URL(r.request().url());return ['127.0.0.1','localhost'].includes(u.hostname)?r.fallback():r.abort();});
 await p.goto(base+'/tools/product-concept.html?dev=1&prefetch=0',{waitUntil:'domcontentloaded',timeout:15000});await p.waitForFunction(()=>window.__concept?.adapter.connecte);
 const approval=JSON.parse(fs.readFileSync('review/placement-assisted-v3/petite-piece/calibration.json','utf8'));
 for(const variant of ['before','after']){
  const raw=JSON.parse(fs.readFileSync(variant==='before'?root+'/before-scene.json':'web/data/scenes/petite-piece.json','utf8'));
  await p.evaluate(async({raw,approval,url})=>{const a=window.__concept.adapter;if(!await a.openPhotoScene(raw,url))throw Error(a.refusScene);a.confirmPlacement({guides:approval.guides,edited:approval.edited,scale:1});},{raw,approval,url:base+'/__bureau-master'});
  for(const product of ['BTRPF39009','BTRP26000']){
   const out=await p.evaluate(async({product})=>{
    const c=window.__concept,a=c.adapter,item=c.PREMIBEL_DEMO_PRODUCTS.find(p=>p.id===product);if(!item?.renderProfile)throw Error('Missing profile '+product);
    const frame=await a.applyProfile(item.renderProfile,0);if(!frame)throw Error('No frame');const s=a.diagnosticSnapshot(),w=frame.width,h=frame.height,source=s.photo.getContext('2d').getImageData(0,0,w,h).data,actual=frame.getContext('2d').getImageData(0,0,w,h).data,alpha=s.masks.occlusion,coverage=s.masks.coverage;
    const hash=async arr=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',arr))).map(v=>v.toString(16).padStart(2,'0')).join('');
    const encodeMask=values=>{const cv=document.createElement('canvas');cv.width=w;cv.height=h;const ctx=cv.getContext('2d'),im=ctx.createImageData(w,h);for(let i=0;i<values.length;i++)im.data.set([values[i],values[i],values[i],255],4*i);ctx.putImageData(im,0,0);return cv.toDataURL().split(',')[1]};
    let opaqueMax=0,nonFloorMax=0;for(let i=0;i<alpha.length;i++)for(let k=0;k<3;k++){const d=Math.abs(actual[4*i+k]-source[4*i+k]);if(alpha[i]===255)opaqueMax=Math.max(opaqueMax,d);if(coverage[i]===0)nonFloorMax=Math.max(nonFloorMax,d)}
    return {product,name:item.name||item.label,material:item.renderProfile.materialFamily,size:[w,h],geometry:s.scene.floorZones.map(z=>z.plane.projection.metric),photoHash:await hash(source),alphaHash:await hash(new Uint8Array(alpha)),coverageHash:await hash(new Uint8Array(coverage)),opaqueSourceMax:opaqueMax,nonFloorSourceMax:nonFloorMax,stats:s.masks.occlusionSafety,frame:frame.toDataURL().split(',')[1],alpha:encodeMask(alpha),floor:encodeMask(coverage)};
   },{product});
   assert.equal(out.opaqueSourceMax,0);assert.equal(out.nonFloorSourceMax,0);
   const dir=`${root}/${variant}-${product}`;fs.mkdirSync(dir,{recursive:true});for(const key of ['frame','alpha','floor']){fs.writeFileSync(`${dir}/${key}.png`,Buffer.from(out[key],'base64'));delete out[key]}
   const prior=rows.find(r=>r.variant==='before'&&r.product===product);if(prior){assert.deepEqual(out.geometry,prior.geometry,'placement changed');assert.equal(out.photoHash,prior.photoHash)}
   if(product==='BTRP26000'){const first=rows.find(r=>r.variant===variant&&r.product==='BTRPF39009');assert.equal(out.alphaHash,first.alphaHash);assert.equal(out.stats.builds,first.stats.builds)}
   rows.push({variant,...out});console.log('PASS',variant,product,out.stats.sourceTracedCount,out.stats.builds);
  }
 }
 // Exercise the unmodified catalogue flow with the real JPEG, desktop and phone viewport.
 for(const width of [1440,390]){
  await p.setViewportSize({width,height:900});await p.evaluate(async({approval})=>{const a=window.__concept.adapter;if(!await a.openRoom('petite-piece'))throw Error('Catalogue loading failed');a.confirmPlacement({guides:approval.guides,edited:approval.edited,scale:1});},{approval});
  for(const product of ['BTRPF39009','BTRP26000']){
   const r=await p.evaluate(async product=>{const c=window.__concept,a=c.adapter,frame=await a.applyProfile(c.PREMIBEL_DEMO_PRODUCTS.find(p=>p.id===product).renderProfile,0);if(!frame)throw Error('No catalogue frame');return {frame:frame.toDataURL().split(',')[1],stats:a.diagnosticSnapshot().masks.occlusionSafety,size:[frame.width,frame.height]};},product);
   assert.ok(r.stats.sourceTracedCount>=10);fs.writeFileSync(`${root}/catalogue-${width}-${product}.png`,Buffer.from(r.frame,'base64'));delete r.frame;rows.push({route:'catalogue',viewport:width,product,...r});
  }
 }
 assert.deepEqual(errors,[]);fs.writeFileSync(root+'/render-tests.json',JSON.stringify(rows,null,2));console.log('PASS light/dark, catalogue desktop/mobile, unchanged camera matrices, source RGB and photo cache');
}finally{clearTimeout(watchdog);await browser.close()}
