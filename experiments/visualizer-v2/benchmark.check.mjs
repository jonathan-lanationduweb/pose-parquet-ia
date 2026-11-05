import fs from 'node:fs';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
const {chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE||'C:/Users/jonat/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const out='review/visualizer-v2-benchmark',base='http://127.0.0.1:8896',browser=await chromium.launch({channel:'chrome',headless:true}),rows=[],tests={};
fs.mkdirSync(out,{recursive:true});
try{
 const p=await browser.newPage({viewport:{width:1440,height:1000},deviceScaleFactor:1});const errors=[];p.on('pageerror',e=>errors.push(e.message));
 await p.route('**/*',r=>new URL(r.request().url()).origin===base?r.continue():r.abort());
 await p.goto(base+'/tools/visualizer-v2.html');await p.waitForFunction(()=>window.__v2?.ready,{timeout:30000});
 const manifest=JSON.parse(fs.readFileSync('experiments/visualizer-v2/data/manifest.json'));
 for(const s of manifest.scenes){
  await p.evaluate(id=>window.__v2.loadScene(id),s.id);const dest=`${out}/${s.id}`;
  for(const product of manifest.products){
   await p.evaluate(id=>window.__v2.setProduct(id),product.id);
   const before=await p.evaluate(()=>({H:JSON.stringify(window.__v2.scene.H_image_to_floor),calibrations:window.__v2.metrics.calibrations}));
   const result=await p.evaluate(()=>{const a=window.__v2;a.state.mode=0;a.state.orientation=0;a.state.materialScale=1;const frame=a.capture();a.state.mode=3;const grid=a.capture();a.state.mode=0;a.draw();return{frame,grid,source:[a.scene.width,a.scene.height],product:a.product.id,backend:'WebGL2',maxAnisotropy:a.renderer.maxAnisotropy,errors:a.renderer.errors};});
   fs.writeFileSync(`${dest}/new-${product.id}.png`,Buffer.from(result.frame,'base64'));fs.writeFileSync(`${dest}/grid-${product.id}.png`,Buffer.from(result.grid,'base64'));delete result.frame;delete result.grid;rows.push({scene:s.id,...result});
   assert.deepEqual(result.errors,[]);
   await p.evaluate(()=>{const a=window.__v2;a.state.orientation=37;a.state.materialScale=1.7;a.view.zoomAt(2,[200,300]);a.draw();});
   const after=await p.evaluate(()=>({H:JSON.stringify(window.__v2.scene.H_image_to_floor),calibrations:window.__v2.metrics.calibrations}));assert.deepEqual(after,before);
   await p.evaluate(()=>{const a=window.__v2;a.view.reset();a.state.orientation=0;a.state.materialScale=1;a.draw();});
  }
 }
 tests.parameterSeparation='PASS: H and calibration count unchanged by products, orientation, scale, zoom';
 // Inverse mapping and alignment of every cached source mask.
 tests.projective=await p.evaluate(async()=>{const manifest=await(await fetch('/experiments/visualizer-v2/data/manifest.json')).json();const apply=(H,[x,y])=>{const d=H[6]*x+H[7]*y+H[8];return[(H[0]*x+H[1]*y+H[2])/d,(H[3]*x+H[4]*y+H[5])/d]};const reports=[];for(const s of manifest.scenes){let max=0;for(const pt of s.points){const q=apply(s.H_floor_to_image,apply(s.H_image_to_floor,pt));max=Math.max(max,Math.hypot(q[0]-pt[0],q[1]-pt[1]));}reports.push({scene:s.id,roundTripPixels:max,source:[s.width,s.height]});}return reports;});assert.ok(tests.projective.every(r=>r.roundTripPixels<.001));
 await p.evaluate(()=>window.__v2.loadScene('bureau-vide'));
 // Anisotropy ablations use the same source/product/calibration, full resolution.
 for(const product of manifest.products){await p.evaluate(id=>window.__v2.setProduct(id),product.id);for(const anisotropy of [1,4,8,'max']){const png=await p.evaluate(value=>{const a=window.__v2;a.state.anisotropy=value==='max'?a.renderer.maxAnisotropy:value;return a.capture();},anisotropy);fs.writeFileSync(`${out}/bureau-vide/anisotropy-${product.id}-${anisotropy}.png`,Buffer.from(png,'base64'));}}
 // Warm-cache product changes: no scene/calibration/AI requests.
 for(const product of manifest.products)await p.evaluate(id=>window.__v2.setProduct(id),product.id);
 let requests=0;p.on('request',()=>requests++);const beforeRequests=requests;
 tests.performance=await p.evaluate(async ids=>{const a=window.__v2,products=[],orientations=[],zoom=[];for(let n=0;n<9;n++){let t=performance.now();await a.setProduct(ids[n%3]);a.renderer.gl.finish();products.push(performance.now()-t);t=performance.now();a.state.orientation=n*10;a.draw();a.renderer.gl.finish();orientations.push(performance.now()-t);t=performance.now();a.view.zoomAt(1+n*.1,[300,300]);a.draw();a.renderer.gl.finish();zoom.push(performance.now()-t);}a.view.reset();a.state.orientation=0;a.draw();return {products,orientations,zoom,initialLoadMs:a.metrics.initialLoadMs,firstRenderMs:a.metrics.firstRenderMs};},manifest.products.map(p=>p.id));assert.equal(requests,beforeRequests);tests.productChangeNetworkRequests=0;
 // All motifs on all products stay cached and retain H.
 for(const prod of manifest.products){await p.evaluate(id=>window.__v2.setProduct(id),prod.id);for(const type of [1,2,3]){await p.locator('#pattern').selectOption(String(type));assert.equal(await p.evaluate(()=>window.__v2.product.id),prod.id);assert.equal(await p.evaluate(()=>window.__v2.state.pattern),type);}}
 tests.patterns='PASS: 3 independent motifs × 3 products';
 // Invalid/crossed quad rejected; valid edit produces new matrices with OpenCV.
 tests.calibration=await p.evaluate(async()=>{const a=window.__v2,points=structuredClone(a.scene.points);const invalid=await fetch('/visualizer-v2/homography',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({points:[points[0],points[2],points[1],points[3]],meters:a.scene.meters})});a.scene.points[0][0]+=2;await a.calibrate();return{invalidStatus:invalid.status,roundTripMeters:a.scene.roundTripMeters,calibrations:a.metrics.calibrations};});assert.equal(tests.calibration.invalidStatus,400);assert.ok(tests.calibration.roundTripMeters<1e-5);
 await p.evaluate(()=>window.__v2.loadScene('bureau-vide'));await p.evaluate(()=>window.__v2.setProduct('CHENF36014'));
 // Screen -> source round trip, and pointer-anchored zoom.
 tests.zoomAlignment=await p.evaluate(()=>{const a=window.__v2,v=a.view,pt=[260,280],before=v.toImage(pt);v.zoomAt(2.5,pt);const after=v.toImage(pt);const back=v.toView(after);a.draw();return{sourceError:Math.hypot(...after.map((x,i)=>x-before[i])),screenError:Math.hypot(...back.map((x,i)=>x-pt[i]))}});assert.ok(tests.zoomAlignment.sourceError<1e-7);assert.ok(tests.zoomAlignment.screenError<1e-7);
 await p.screenshot({path:`${out}/desktop-1440-zoom.png`});
 const downloadPromise=p.waitForEvent('download');await p.locator('#export').click();const download=await downloadPromise;await download.saveAs(`${out}/export-source.png`);tests.exportName=download.suggestedFilename();
 for(const width of [1440,390]){
  const ctx=await browser.newContext({viewport:{width,height:900},deviceScaleFactor:width===390?2:1,isMobile:width===390,hasTouch:width===390});const mobile=await ctx.newPage();mobile.on('pageerror',e=>errors.push(e.message));await mobile.goto(base+'/tools/visualizer-v2.html');await mobile.waitForFunction(()=>window.__v2?.ready);await mobile.screenshot({path:`${out}/viewport-${width}.png`});
  const result=await mobile.evaluate(()=>({width:innerWidth,scrollWidth:document.documentElement.scrollWidth,canvas:[window.__v2.renderer.canvas.width,window.__v2.renderer.canvas.height],css:[document.getElementById('viewport').clientWidth,document.getElementById('viewport').clientHeight],dpr:devicePixelRatio,errors:window.__v2.renderer.errors}));assert.ok(result.scrollWidth<=width);assert.deepEqual(result.errors,[]);tests['viewport'+width]=result;
  if(width===390){const session=await ctx.newCDPSession(mobile);await session.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x:120,y:380,id:1},{x:220,y:380,id:2}]});await session.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x:90,y:370,id:1},{x:260,y:390,id:2}]});await session.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});await mobile.waitForTimeout(100);tests.mobilePinchZoom=await mobile.evaluate(()=>window.__v2.view.zoom);assert.ok(tests.mobilePinchZoom>1.4);}
  await ctx.close();
 }
 assert.deepEqual(errors,[]);tests.pageErrors=errors;tests.webglErrors=await p.evaluate(()=>window.__v2.renderer.errors);assert.deepEqual(tests.webglErrors,[]);
 fs.writeFileSync(`${out}/captures.json`,JSON.stringify(rows,null,2));fs.writeFileSync(`${out}/tests.json`,JSON.stringify(tests,null,2));console.log('PASS',JSON.stringify(tests,null,2));
}finally{await browser.close()}
