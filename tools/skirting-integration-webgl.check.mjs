/** Real demo strategy -> trusted API -> actual WebGL2, at both viewports. */
import fs from 'node:fs';import assert from 'node:assert/strict';import {createRequire} from 'node:module';
const {chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE);
const root='review/skirting-integration-v1',file=root+'/test-only-decisions.json',valid=fs.readFileSync(file,'utf8');
const browser=await chromium.launch({channel:'chrome',headless:true,timeout:20000});const watchdog=setTimeout(()=>browser.close(),180000),rows=[];
try{for(const width of [1440,390])for(const variant of ['baseline','reviewed','invalid']){
 const decision=JSON.parse(valid);if(variant==='baseline')decision.decisions={};if(variant==='invalid')decision.decisions['sejour'].photoHash='0'.repeat(64);fs.writeFileSync(file,JSON.stringify(decision));
 const context=await browser.newContext({viewport:{width,height:900},deviceScaleFactor:width===390?2:1,isMobile:width===390,hasTouch:width===390});const p=await context.newPage(),errors=[];p.on('pageerror',e=>errors.push(e.message));
 await p.route('**/*',r=>['127.0.0.1','localhost'].includes(new URL(r.request().url()).hostname)?r.continue():r.abort());
 let apiCalls=0;p.on('request',r=>{if(r.url().includes('/v1/demo-scenes/sejour'))apiCalls++});
 await p.goto('http://127.0.0.1:8782/tools/product-concept.html?dev=1&prefetch=0',{waitUntil:'domcontentloaded',timeout:15000});await p.waitForFunction(()=>window.__concept?.adapter.connecte);
 await p.evaluate(()=>window.__concept.openRoom('sejour'));await p.waitForFunction(()=>window.__concept.adapter.diagnosticSnapshot()?.scene.id==='sejour',{timeout:30000});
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
  return {review:s.scene.skirtingReview,backend:a.renderQualityDiagnostics().gpu?.backend,frame:frame.toDataURL().split(',')[1],overlay:cv.toDataURL().split(',')[1],frameHash:await hash(frame.getContext('2d').getImageData(0,0,frame.width,frame.height).data),coverageHash:await hash(new Uint8Array(s.masks.coverage)),cameraHash:await hash(JSON.stringify(s.scene.camera)),planeHash:await hash(JSON.stringify(s.scene.floorZones.map(z=>z.plane.projection.metric))),lightHash:await hash(JSON.stringify(s.scene.light)),profileHash:await hash(JSON.stringify(profile))};
 },{approval});
 assert.equal(result.backend,'WebGL2');assert.ok(apiCalls>0,'real demo API not used');assert.equal(result.review.source,variant==='reviewed'?'human':'baseline');if(variant==='invalid')assert.match(result.review.reason,/photoHash/);
 const prefix=`${root}/${width}-${variant}`;for(const key of ['frame','overlay']){fs.writeFileSync(prefix+`-${key}.png`,Buffer.from(result[key],'base64'));delete result[key]}
 await p.evaluate(()=>{const c=window.__concept;const b=document.getElementById('stage').getBoundingClientRect();c.zoomAt(1.5,b.width/2,b.height/2,false)});
 const after=await p.evaluate(()=>{const s=window.__concept.adapter.diagnosticSnapshot();return {camera:JSON.stringify(s.scene.camera),plane:JSON.stringify(s.scene.floorZones.map(z=>z.plane.projection.metric))}});
 const crypto=await import('node:crypto');assert.equal(crypto.createHash('sha256').update(after.camera).digest('hex'),result.cameraHash);assert.equal(crypto.createHash('sha256').update(after.plane).digest('hex'),result.planeHash);
 await p.screenshot({path:prefix+'-zoom.png'});assert.deepEqual(errors,[]);
 const baseline=rows.find(r=>r.width===width&&r.variant==='baseline');if(baseline){for(const k of ['cameraHash','planeHash','lightHash','profileHash'])assert.equal(result[k],baseline[k],k);if(variant==='invalid'){assert.equal(result.frameHash,baseline.frameHash);assert.equal(result.coverageHash,baseline.coverageHash)}else{assert.notEqual(result.frameHash,baseline.frameHash);assert.notEqual(result.coverageHash,baseline.coverageHash)}}
 rows.push({width,dpr:width===390?2:1,variant,...result,apiCalls,errors,zoomGeometryUnchanged:true});await context.close();console.log('PASS WebGL2',width,variant);
}fs.writeFileSync(root+'/webgl-tests.json',JSON.stringify(rows,null,2));}finally{fs.writeFileSync(file,valid);clearTimeout(watchdog);await browser.close()}
