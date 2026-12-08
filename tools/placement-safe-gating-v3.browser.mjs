/** Real renderer/shader check for a user edit restored into a fresh scene. */
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
const {chromium}=createRequire(import.meta.url)(path.join(process.env.PPAI_PLAYWRIGHT_CORE,'index.js'));
const base=process.env.PPAI_BASE||'http://127.0.0.1:8013';
const out='review/placement-safe-gating-v3';
const raw=JSON.parse(fs.readFileSync(`${out}/scenes/new/bureau-vide.json`));
const browser=await chromium.launch({channel:'chrome',headless:true,args:['--use-angle=d3d11','--enable-gpu']});
const results={};
try {
 for(const mobile of [false,true]){
  const context=await browser.newContext({viewport:mobile?{width:390,height:844}:{width:1440,height:900},...(mobile?{deviceScaleFactor:2,isMobile:true,hasTouch:true}:{})});
  const page=await context.newPage();page.setDefaultTimeout(240000);
  await page.route('**/v3-source/**',r=>r.fulfill({contentType:'image/jpeg',body:fs.readFileSync('web/assets/images/room-bureau-vide.jpg')}));
  await page.goto(`${base}/tools/product-concept.html?dev=1&prefetch=0`);
  await page.waitForFunction(()=>window.__concept?.adapter?.connecte);
  const result=await page.evaluate(async({raw,base})=>{
   const C=await import('/web/scene/placement-canonical.js'),P=await import('/web/scene/placement-state.js'),S=await import('/web/scene/schema.js');
   const c=window.__concept,a=c.adapter,url=`${base}/v3-source/room.jpg`;
   const profile=id=>c.PREMIBEL_DEMO_PRODUCTS.find(p=>p.id===id).renderProfile;
   await a.openPhotoScene(raw,url);const initial=a.diagnosticSnapshot().scene;
   const guides=P.placementGuides(initial);guides.horizon-=.01;
   a.confirmPlacement({guides,edited:true,scale:1.1});
   await a.applyProfile(profile('CHENF39031'),0);
   const edited=a.diagnosticSnapshot().scene,saved=JSON.parse(JSON.stringify(P.capturePlacement(edited)));
   const expected=C.placementHash(C.renderedFloorPlacement(edited.floorZones[0],edited.image.width,edited.image.height));
   const fresh=S.normalizeScene(structuredClone(raw));P.restorePlacement(fresh,saved);
   await a.openPhotoScene(fresh,url+'?restored=1');
   const hashes=[];
   for(const id of ['CHENF39031','CHENF36014','CHENF36015','CHEN39225','POINF36005']){
    await a.applyProfile(profile(id),0);const s=a.diagnosticSnapshot().scene;
    hashes.push({id,canonical:C.placementHash(C.canonicalFloorPlacement(s)),rendered:C.placementHash(C.renderedFloorPlacement(s.floorZones[0],s.image.width,s.image.height)),shader:a.renderQualityDiagnostics()?.presentation?.rendererPlacementHash});
   }
   await a.applyProfile(profile('POINF36005'),37);
   const s=a.diagnosticSnapshot().scene;
   return {expected,hashes,rotationShader:a.renderQualityDiagnostics()?.presentation?.rendererPlacementHash,selectedPlacementSource:s.placementGate.selectedPlacementSource,manual:s.manualAdjustment?.edited};
  },{raw,base});
  for(const h of result.hashes)for(const k of ['canonical','rendered','shader'])assert.equal(h[k],result.expected,`${k} restored`);
  assert.equal(result.rotationShader,result.expected);assert.equal(result.selectedPlacementSource,'MANUAL');assert.equal(result.manual,true);
  results[mobile?'mobile':'desktop']=result;console.log(mobile?'mobile':'desktop','manual restore/shader/product/rotation OK',result.expected);
  await page.screenshot({path:`${out}/manual-restore-${mobile?'mobile':'desktop'}.png`});await context.close();
 }
} finally {await browser.close();}
fs.writeFileSync(`${out}/manual-restore.json`,JSON.stringify(results,null,2));
