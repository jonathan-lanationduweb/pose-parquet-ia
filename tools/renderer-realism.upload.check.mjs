/** End-to-end: real photo upload -> analysis (flag PPAI_RENDERER_REALISM_V1 on the server) -> render.
 *   PPAI_BASE=http://127.0.0.1:8010 PPAI_PLAYWRIGHT_CORE=<playwright-core> node tools/renderer-realism.upload.check.mjs
 * Checks: photo shown before the analysis ends, maps present in the scene, computed in the analysis
 * once, renderer realism active, maps uploaded once, product change without re-analysis.
 */
import fs from 'node:fs';import {createRequire} from 'node:module';
const {chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE);
const base=process.env.PPAI_BASE||'http://127.0.0.1:8010',out='review/renderer-realism-v1-product-integration/upload';
const photo='review/test-salon-roomvo-comparison/source/source.png';
fs.mkdirSync(out,{recursive:true});
const browser=await chromium.launch({channel:'chrome',headless:true,args:['--use-angle=d3d11','--enable-gpu']});
try{
 const p=await browser.newPage({viewport:{width:1440,height:960}});p.setDefaultTimeout(240000);
 const requests=[],errors=[];p.on('pageerror',e=>errors.push(e.message));
 await p.route('**/*',r=>{const u=new URL(r.request().url());if(!['127.0.0.1','localhost'].includes(u.hostname)&&!['blob:','data:'].includes(u.protocol))return r.abort();if(u.pathname.startsWith('/v1/')&&!u.pathname.startsWith('/v1/photo-transfers'))requests.push(u.pathname.replace(/refinements\/.*/,'refinements/<token>'));return r.continue();});
 await p.goto(base+'/tools/product-concept.html?dev=1&prefetch=0',{waitUntil:'domcontentloaded'});
 await p.waitForFunction(()=>window.__concept?.adapter.connecte);
 const t0=Date.now();
 await p.locator('#file').setInputFiles(photo);
 await p.waitForFunction(()=>Boolean(window.__concept.state.uploaded?.url));
 const photoShownMs=Date.now()-t0;
 const analysisPendingWhenPhotoShown=await p.evaluate(()=>!window.__concept.state.photoScene?.posee);
 await p.waitForFunction(()=>{const ps=window.__concept.state.photoScene;return ps&&ps.posee&&ps.qualityPassStatus!=='pending';});
 // Let the quality pass (the scene that carries the maps) replace the fast scene.
 await p.waitForFunction(()=>window.__concept.state.photoScene?.qualityPassStatus==='complete'||window.__concept.state.photoScene?.qualityPassStatus==='not-requested');
 const posedMs=Date.now()-t0;
 const res=await p.evaluate(async()=>{
  const c=window.__concept,a=c.adapter,ps=c.state.photoScene,raw=ps.raw;
  const pr=id=>c.PREMIBEL_DEMO_PRODUCTS.find(x=>x.id===id);
  const t=performance.now();const frame=await a.applyProfile({...pr('CHENF39031').renderProfile,scale:1},0);const renderMs=performance.now()-t;
  const pres1=JSON.parse(JSON.stringify(a.renderQualityDiagnostics().presentation));
  for(const id of ['CHENF36014','BTRPF39009','CHENF36015'])await a.applyProfile({...pr(id).renderProfile,scale:1},0);
  const pres2=a.renderQualityDiagnostics().presentation;
  const rz=raw?.light?.realismV1;
  return {frame:frame?frame.toDataURL('image/png').split(',')[1]:null,renderMs,pres1,pres2,
   sceneHasMaps:Boolean(rz),mapsKB:rz?Object.fromEntries(['illumination','tint','contact'].map(k=>[k,Math.round(rz[k].data.length/1024)])):null,
   mapStats:rz?.stats||null,status:ps.status,qualityPassStatus:ps.qualityPassStatus,firstRenderMs:ps.firstRenderMs,qualityUpdateMs:ps.qualityUpdateMs,
   provenanceRealism:ps.provenance?.rendererRealismV1?.status||null};
 });
 if(res.frame)fs.writeFileSync(`${out}/new-render.png`,Buffer.from(res.frame,'base64'));delete res.frame;
 const analyses=requests.filter(x=>x==='/v1/analyze-room').length;
 const report={base,photoShownMs,analysisPendingWhenPhotoShown,posedMs,analysisRequests:analyses,requests:[...new Set(requests)],pageErrors:errors,...res};
 fs.writeFileSync(`${out}/upload-check.json`,JSON.stringify(report,null,2));
 console.log(JSON.stringify({photoShownMs,analysisPendingWhenPhotoShown,posedMs,analyses,sceneHasMaps:res.sceneHasMaps,realism1:res.pres1.realism,realism2:{uploads:res.pres2.realism?.uploads,cached:res.pres2.realism?.materialStatsCached},preparations:[res.pres1.preparations,res.pres2.preparations],mapsKB:res.mapsKB,timings:res.mapStats?.timingsMs,errors}));
}finally{await browser.close();}
