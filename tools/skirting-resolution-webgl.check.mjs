/** Real demo strategy -> trusted API -> actual WebGL2, at both viewports. */
import fs from 'node:fs';import assert from 'node:assert/strict';import {createRequire} from 'node:module';
const {chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE);
const sceneId=process.env.PPAI_TEST_SCENE||'sejour',root=process.env.PPAI_TEST_OUT||'review/skirting-resolution-v1',file=process.env.PPAI_TEST_DECISIONS||root+'/test-only-decisions.json',valid=fs.readFileSync(file,'utf8');fs.mkdirSync(root,{recursive:true});
const browser=await chromium.launch({channel:'chrome',headless:true,timeout:20000});const watchdog=setTimeout(()=>browser.close(),180000),rows=[];
try{for(const width of [1440,390])for(const variant of ['baseline','reviewed','invalid','refused']){
 const decision=JSON.parse(valid);if(variant==='baseline')decision.decisions={};if(variant==='invalid')decision.decisions[sceneId].photoHash='0'.repeat(64);if(variant==='refused')decision.decisions[sceneId].decision='rejected';fs.writeFileSync(file,JSON.stringify(decision));
 const context=await browser.newContext({viewport:{width,height:900},deviceScaleFactor:width===390?2:1,isMobile:width===390,hasTouch:width===390});const p=await context.newPage(),errors=[];p.on('pageerror',e=>errors.push(e.message));
 await p.route('**/*',r=>['127.0.0.1','localhost'].includes(new URL(r.request().url()).hostname)?r.continue():r.abort());
 let apiCalls=0;p.on('request',r=>{if(r.url().includes(`/v1/demo-scenes/${sceneId}`))apiCalls++});
 await p.goto('http://127.0.0.1:8782/tools/product-concept.html?dev=1&prefetch=0',{waitUntil:'domcontentloaded',timeout:15000});await p.waitForFunction(()=>window.__concept?.adapter.connecte);
 await p.evaluate(id=>window.__concept.openRoom(id),sceneId);await p.waitForFunction(id=>window.__concept.adapter.diagnosticSnapshot()?.scene.id===id,sceneId,{timeout:30000});
 await p.evaluate(()=>window.__concept.select('BTRPF39009'));
 await p.waitForFunction(()=>document.getElementById('placementControlPanel') && !document.getElementById('placementControlPanel').hidden);
 await p.locator('#placementControlPanel [data-apply]').click();
 await p.waitForFunction(()=>document.getElementById('placementControlPanel').hidden && window.__concept.adapter.placementResolved && !window.__concept.state.applying && window.__concept.state.applied.source==='live');
 const approval=null;
 const result=await p.evaluate(async({approval})=>{
  const c=window.__concept,a=c.adapter;
  const profile=c.PREMIBEL_DEMO_PRODUCTS.find(p=>p.id==='BTRPF39009').renderProfile;
  const frame=await a.applyProfile(profile,0);if(!frame)throw Error('No frame');const s=a.diagnosticSnapshot();
  const hash=async value=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',typeof value==='string'?new TextEncoder().encode(value):value))).map(v=>v.toString(16).padStart(2,'0')).join('');
  const cv=document.createElement('canvas');cv.width=frame.width;cv.height=frame.height;const ctx=cv.getContext('2d');ctx.drawImage(s.photo,0,0);const im=ctx.getImageData(0,0,cv.width,cv.height);for(let i=0;i<s.masks.coverage.length;i++)if(s.masks.coverage[i]>127){im.data[i*4]=Math.round(im.data[i*4]*.7);im.data[i*4+1]=Math.round(im.data[i*4+1]*.7+75);im.data[i*4+2]=Math.round(im.data[i*4+2]*.7+30);}ctx.putImageData(im,0,0);
  return {review:s.scene.skirtingReview,backend:a.renderQualityDiagnostics().gpu?.backend,frame:frame.toDataURL().split(',')[1],overlay:cv.toDataURL().split(',')[1],frameHash:await hash(frame.getContext('2d').getImageData(0,0,frame.width,frame.height).data),coverageHash:await hash(new Uint8Array(s.masks.coverage)),foregroundHash:await hash(new Uint8Array(s.masks.occlusion)),occluderGeometryHash:await hash(JSON.stringify(s.scene.occluders)),foregroundSamples:s.masks.occlusion?.length||0,foregroundNonzero:s.masks.occlusion?Array.from(s.masks.occlusion).filter(v=>v>0).length:0,cameraHash:await hash(JSON.stringify(s.scene.camera)),planeHash:await hash(JSON.stringify(s.scene.floorZones.map(z=>z.plane.projection.metric))),lightHash:await hash(JSON.stringify(s.scene.light)),profileHash:await hash(JSON.stringify(profile))};
 },{approval});
 assert.equal(result.backend,'WebGL2');assert.ok(apiCalls>0,'real demo API not used');assert.equal(result.review.source,['reviewed','refused'].includes(variant)?'human':'baseline');if(variant==='invalid')assert.match(result.review.reason,/photoHash/);
 const prefix=`${root}/${width}-${variant}`;for(const key of ['frame','overlay']){fs.writeFileSync(prefix+`-${key}.png`,Buffer.from(result[key],'base64'));delete result[key]}
 await p.evaluate(()=>{const c=window.__concept;const b=document.getElementById('stage').getBoundingClientRect();c.zoomAt(1.5,b.width/2,b.height/2,false)});
 const after=await p.evaluate(()=>{const s=window.__concept.adapter.diagnosticSnapshot();return {camera:JSON.stringify(s.scene.camera),plane:JSON.stringify(s.scene.floorZones.map(z=>z.plane.projection.metric))}});
 const crypto=await import('node:crypto');assert.equal(crypto.createHash('sha256').update(after.camera).digest('hex'),result.cameraHash);assert.equal(crypto.createHash('sha256').update(after.plane).digest('hex'),result.planeHash);
 const products=[];
 if(variant==='reviewed')for(const product of ['CHENF36014','POINF36005','CHENF36015','CHENF39031','BTRP26000']) {
  const requestsBefore=apiCalls;
  await p.evaluate(id=>window.__concept.select(id),product);
  await p.waitForFunction(()=>!window.__concept.state.applying && window.__concept.state.applied.source==='live');
  const check=await p.evaluate(async()=>{const a=window.__concept.adapter,s=a.diagnosticSnapshot();const hash=async v=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',typeof v==='string'?new TextEncoder().encode(v):v))).map(v=>v.toString(16).padStart(2,'0')).join('');return {coverageHash:await hash(new Uint8Array(s.masks.coverage)),foregroundHash:await hash(new Uint8Array(s.masks.occlusion)),lightHash:await hash(JSON.stringify(s.scene.light)),cameraHash:await hash(JSON.stringify(s.scene.camera)),planeHash:await hash(JSON.stringify(s.scene.floorZones.map(z=>z.plane.projection.metric))),builds:s.masks.occlusionSafety?.builds};});
  for(const k of ['coverageHash','foregroundHash','lightHash','cameraHash','planeHash'])assert.equal(check[k],result[k],`product ${product} ${k}`);
  assert.equal(apiCalls,requestsBefore,'product triggered a new demo/Skirting calculation');products.push({product,...check,newSkirtingRequests:0});
 }
 result.products=products;
 await p.screenshot({path:prefix+'-zoom.png'});assert.deepEqual(errors,[]);
 if(variant==='reviewed') {
  const revoked=JSON.parse(valid);revoked.decisions[sceneId].decision='rejected';fs.writeFileSync(file,JSON.stringify(revoked));
  const callsBefore=apiCalls;
  await p.evaluate(id=>window.__concept.openRoom(id),sceneId);
  await p.waitForFunction(()=>window.__concept.adapter.diagnosticSnapshot()?.scene.skirtingReview?.reason==='human-reviewed-rejected');
  const live=await p.evaluate(async()=>{const s=window.__concept.adapter.diagnosticSnapshot();const bytes=await crypto.subtle.digest('SHA-256',new Uint8Array(s.masks.coverage));return {reason:s.scene.skirtingReview.reason,coverageHash:Array.from(new Uint8Array(bytes)).map(v=>v.toString(16).padStart(2,'0')).join(''),photoHash:s.scene.skirtingReview.sourcePhotoHash};});
  const prior=rows.find(r=>r.width===width&&r.variant==='baseline');assert.equal(live.coverageHash,prior.coverageHash);assert.ok(apiCalls>callsBefore,'explicit reselection reused stale scene cache');assert.equal(live.photoHash.length,64);result.explicitReselectionAfterRefusal={...live,apiCalls:apiCalls-callsBefore};
 }

 const baseline=rows.find(r=>r.width===width&&r.variant==='baseline');if(baseline){for(const k of ['cameraHash','planeHash','lightHash','profileHash','foregroundHash','occluderGeometryHash'])assert.equal(result[k],baseline[k],k);if(['invalid','refused'].includes(variant)){assert.equal(result.frameHash,baseline.frameHash);assert.equal(result.coverageHash,baseline.coverageHash)}else{assert.notEqual(result.frameHash,baseline.frameHash);assert.notEqual(result.coverageHash,baseline.coverageHash)}}
 rows.push({width,dpr:width===390?2:1,variant,...result,apiCalls,errors,zoomGeometryUnchanged:true});await context.close();console.log('PASS WebGL2',width,variant);
}fs.writeFileSync(root+'/webgl-tests.json',JSON.stringify(rows,null,2));}finally{fs.writeFileSync(file,valid);clearTimeout(watchdog);await browser.close()}
