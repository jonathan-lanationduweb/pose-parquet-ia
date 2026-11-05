import fs from 'node:fs';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
const {chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE);
const root='review/projective-v2-integration',base='http://127.0.0.1:8000';fs.mkdirSync(root,{recursive:true});
const browser=await chromium.launch({channel:'chrome',headless:true}),rows=[];
try{
 for(const width of [1440,390]){
 const context=await browser.newContext({viewport:{width,height:960},deviceScaleFactor:width===390?2:1,isMobile:width===390,hasTouch:width===390});const page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',r=>new URL(r.request().url()).origin===base?r.continue():r.abort());
 await page.goto(base+'/tools/product-concept.html?dev=1&prefetch=0',{waitUntil:'domcontentloaded'});await page.waitForFunction(()=>window.__concept?.adapter.connecte,{timeout:30000});
 for(const id of ['bureau-vide','thin-legs','chambre','petite-piece','premibel-entree']){
 const raw=JSON.parse(fs.readFileSync(id==='thin-legs'?'review/parquet-placement/thin-legs/new.json':`web/data/scenes/${id}.json`)),photo=id==='thin-legs'?'review/foreground-mask-v5/thin-legs/01-original.png':`web/assets/images/${raw.image.file}`;
 const approvalPath=`review/placement-assisted-v3/${id}/calibration.json`,approval=fs.existsSync(approvalPath)?JSON.parse(fs.readFileSync(approvalPath)):null;
 await page.evaluate(async({raw,url,approval})=>{const a=window.__concept.adapter;if(!await a.openPhotoScene(raw,url))throw Error(a.refusScene);a.confirmPlacement({guides:approval?.guides,edited:approval?.edited,scale:1,provenance:'projective-v2-integration-test'});await a.refineResolution({maxSide:4096});},{raw,url:id==='thin-legs'?'data:image/png;base64,'+fs.readFileSync(photo).toString('base64'):base+'/'+photo,approval});
 let reference=null,preparations=null;
 for(const product of ['CHENF36014','BTRPF39009','POINF36005','BTRPF39005']){
 const result=await page.evaluate(async product=>{const a=window.__concept.adapter,p=window.__concept.PREMIBEL_DEMO_PRODUCTS.find(p=>p.id===product);const frame=await a.applyProfile(p.renderProfile,0);if(!frame)throw Error('No V2 frame');const s=a.diagnosticSnapshot(),q=a.renderQualityDiagnostics();const rgba=frame.getContext('2d').getImageData(0,0,frame.width,frame.height).data,cv=document.createElement('canvas');cv.width=frame.width;cv.height=frame.height;cv.getContext('2d').drawImage(s.photo,0,0);const original=cv.getContext('2d').getImageData(0,0,cv.width,cv.height).data;let protectedPixels=0,maxProtectedError=0;for(let i=0;i<s.masks.coverage.length;i++)if(s.masks.coverage[i]===0||s.masks.occlusion?.[i]===255){protectedPixels++;for(let k=0;k<3;k++)maxProtectedError=Math.max(maxProtectedError,Math.abs(original[i*4+k]-rgba[i*4+k]));}return {png:frame.toDataURL().split(',')[1],diagnostic:q.presentation,backend:q.gpu?.backend,geometry:JSON.stringify([s.scene.camera,s.scene.floorZones.map(z=>z.plane)]),mask:Array.from(s.masks.coverage).reduce((h,v)=>Math.imul(h^v,16777619)>>>0,2166136261),protectedPixels,maxProtectedError,size:[frame.width,frame.height]};},product);
 assert.equal(result.diagnostic.engine,'projective-v2');assert.equal(result.diagnostic.fallbackReason,null);assert.ok(result.diagnostic.draws>0);assert.ok(result.maxProtectedError<=1,`protected photo error ${id}: ${result.maxProtectedError}`);
 if(reference){assert.equal(result.geometry,reference.geometry);assert.equal(result.mask,reference.mask);assert.equal(result.diagnostic.preparations,preparations,'product re-prepared lighting');}else{reference={geometry:result.geometry,mask:result.mask};preparations=result.diagnostic.preparations;}
 fs.writeFileSync(`${root}/${width}-${id}-${product}.png`,Buffer.from(result.png,'base64'));delete result.png;delete result.geometry;rows.push({width,scene:id,product,...result});
 }
 }
 // Actual main UI demo selection and mobile shell.
 await page.evaluate(()=>window.__concept.openRoom('bureau-vide'));await page.waitForFunction(()=>window.__concept.adapter.diagnosticSnapshot()?.scene.id==='bureau-vide');
 await page.evaluate(()=>window.__concept.select('BTRPF39009'));assert.equal(await page.evaluate(()=>document.getElementById('placementControlPanel').hidden),true);await page.waitForFunction(()=>document.getElementById('placementControlPanel').hidden&&!window.__concept.state.applying&&window.__concept.state.applied?.source==='live');
 const before=await page.evaluate(()=>{const s=window.__concept.adapter.diagnosticSnapshot();return JSON.stringify([s.scene.camera,s.scene.floorZones,s.masks.occlusionSafety?.builds]);});
 await page.evaluate(async()=>{const c=window.__concept,a=c.adapter,p=c.PREMIBEL_DEMO_PRODUCTS.find(p=>p.id==='BTRPF39009');await a.applyProfile({...p.renderProfile,widthM:.12,scale:1.2},37);c.zoomAt(1.5,180,250,false);});
 assert.equal(await page.evaluate(()=>{const s=window.__concept.adapter.diagnosticSnapshot();return JSON.stringify([s.scene.camera,s.scene.floorZones,s.masks.occlusionSafety?.builds]);}),before,'orientation/width/scale/zoom changed geometry or mask');
 await page.screenshot({path:`${root}/${width}-simulator.png`});assert.deepEqual(errors,[]);await context.close();
 }
 fs.writeFileSync(root+'/tests.json',JSON.stringify({status:'PASS',rows},null,2));console.log('PASS',rows.length,'scene/product/viewport renders; stable geometry/masks; protected photo; photo-only light cache');
}finally{await browser.close();}
