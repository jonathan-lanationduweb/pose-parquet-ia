/** Product UI, source-space geometry invariant under viewport, DPR and intentions. */
import fs from 'node:fs';import assert from 'node:assert/strict';import{createRequire}from'node:module';
const{chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE),browser=await chromium.launch({channel:'chrome',headless:true});
const base=process.env.PPAI_BASE||'http://127.0.0.1:8000',rows=[];
try{for(const width of[1440,390]){
 const p=await browser.newPage({viewport:{width,height:width===390?844:900},deviceScaleFactor:2,isMobile:width===390,hasTouch:width===390}),errors=[];let analyses=0;
 p.on('pageerror',e=>errors.push(e.message));p.on('request',r=>{if(r.method()==='POST'&&r.url().includes('analyze-room'))analyses++});
 await p.goto(base+'/tools/product-concept.html?dev=1&prefetch=0');await p.waitForFunction(()=>window.__concept?.adapter.connecte,null,{timeout:90000});
 await p.evaluate(()=>window.__concept.openRoom('salon-angle'));await p.waitForFunction(()=>{const c=window.__concept;return c.adapter.scene==='salon-angle'&&c.state.applied?.source==='live'&&!c.state.applying},null,{timeout:90000});
 const geometry=()=>p.evaluate(()=>{const s=window.__concept.adapter.visitSnapshot();return s.scene.floorZones.map(z=>({camera:z.plane.projection.cameraModel,floor:z.plane.projection.floorPlane,metric:z.plane.projection.metric,inverse:z.plane.projection.inverse,origin:z.plane.origin}));});
 const before=await geometry();
 await p.evaluate(()=>window.__concept.select('CHENF39031'));await p.waitForFunction(()=>{const c=window.__concept;return c.state.productId==='CHENF39031'&&c.state.applied?.source==='live'&&!c.state.applying},null,{timeout:90000});
 await p.evaluate(()=>window.__concept.setOrientation(90));await p.waitForFunction(()=>!window.__concept.state.applying,null,{timeout:90000});assert.deepEqual(await geometry(),before);
 // Real UI last intent wins across a queued room switch.
 await p.evaluate(()=>{window.__concept.openRoom('chambre-parisienne');window.__concept.openRoom('salon-angle');});await p.waitForFunction(()=>{const c=window.__concept;return c.state.roomId==='salon-angle'&&c.adapter.scene==='salon-angle'&&c.state.applied?.source==='live'&&!c.state.applying&&c.state.applied.key===c.appliedKey()},null,{timeout:90000});
 assert.deepEqual(await geometry(),before);assert.equal(analyses,0);assert.deepEqual(errors,[]);
 const matrix=JSON.stringify(before);if(rows.length)assert.equal(matrix,rows[0].geometry);
 await p.screenshot({path:`review/parquet-placement/ui-${width}.png`});rows.push({width,height:width===390?844:900,dpr:2,analysisRequests:analyses,lastIntentWins:true,productAndAngleKeepCamera:true,geometry:matrix,errors});await p.close();
}fs.writeFileSync('review/parquet-placement/mobile-desktop.json',JSON.stringify(rows,null,2));console.log('PASS placement UI: 1440 / 390x844 DPR2 identical camera/plane; product/angle no reanalysis; stale room rejected');}finally{await browser.close();}
