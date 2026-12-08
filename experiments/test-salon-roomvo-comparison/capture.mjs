/** Controlled render test: one source image through the CURRENT product as a normal user upload.
 *   PPAI_PLAYWRIGHT_CORE=<playwright-core> node experiments/test-salon-roomvo-comparison/capture.mjs
 * No engine change, no manual correction, no scene-specific setting. Writes to review/test-salon-roomvo-comparison/.
 */
import fs from 'node:fs';import {createRequire} from 'node:module';
const {chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE);
const base='http://127.0.0.1:8000',root='review/test-salon-roomvo-comparison',PRODUCT='CHENF39031';
const browser=await chromium.launch({channel:'chrome',headless:true,args:['--use-angle=d3d11','--enable-gpu']});
try{
  const ctx=await browser.newContext({viewport:{width:1440,height:960},deviceScaleFactor:1});const p=await ctx.newPage();p.setDefaultTimeout(240000);
  const requests=[],errors=[];p.on('pageerror',e=>errors.push(e.message));
  await p.route('**/*',r=>{const u=new URL(r.request().url());if(!['127.0.0.1','localhost'].includes(u.hostname)&&!u.protocol.startsWith('blob')&&!u.protocol.startsWith('data'))return r.abort();if(u.pathname.startsWith('/v1/')&&!u.pathname.startsWith('/v1/photo-transfers'))requests.push({path:u.pathname,t:Date.now()});return r.continue();});
  await p.goto(base+'/tools/product-concept.html?dev=1&prefetch=0',{waitUntil:'domcontentloaded'});
  await p.waitForFunction(()=>window.__concept?.adapter.connecte);
  const t0=Date.now();
  await p.locator('#file').setInputFiles(root+'/source/source.png');
  // Wait for the product's own automatic outcome: posed scene, or a final non-posed status.
  await p.waitForFunction(()=>{const s=window.__concept.state,ps=s.photoScene;if(ps&&ps.posee)return true;return ps&&['no_floor','invalid','manual','needs_manual_adjustment'].includes(ps.status)&&ps.qualityPassStatus!=='pending';},null,{timeout:240000}).catch(()=>{});
  const tPosed=Date.now()-t0;
  const out=await p.evaluate(async PRODUCT=>{
    const c=window.__concept,a=c.adapter,st=c.state,ps=st.photoScene;
    const pr=c.PREMIBEL_DEMO_PRODUCTS.find(x=>x.id===PRODUCT);
    await a.refineResolution({maxSide:4096});
    const profile={...pr.renderProfile,scale:st.floorScale||1},angle=st.orientationDeg||0;
    const t=performance.now();const frame=await a.applyProfile(profile,angle);const renderMs=performance.now()-t;
    const s=a.diagnosticSnapshot();const W=s.size.width,H=s.size.height;
    const png=cv=>cv?cv.toDataURL('image/png').split(',')[1]:null;
    const mask=v=>{const cv=document.createElement('canvas');cv.width=W;cv.height=H;const x=cv.getContext('2d'),im=x.createImageData(W,H);for(let i=0;i<W*H;i++){const q=v?.[i]||0;im.data[i*4]=im.data[i*4+1]=im.data[i*4+2]=q;im.data[i*4+3]=255;}x.putImageData(im,0,0);return png(cv);};
    const grid=await a.diagnosticPlacementFrame(profile,angle);
    const z=s.scene.floorZones[0],proj=z?.plane?.projection;
    return {frame:png(frame),grid:png(grid),coverage:mask(s.masks.coverage),occlusion:mask(s.masks.occlusion),raw:ps?.raw||null,
      info:{renderResolution:frame?[frame.width,frame.height]:null,engineSize:s.size,devicePixelRatio:devicePixelRatio,renderMs,
        product:{id:pr.id,name:pr.name,renderProfile:pr.renderProfile},pattern:profile.pattern,materialScale:profile.scale,placementScale:s.scene.placementScale??1,orientationDeg:angle,
        planeRotationDeg:z?.plane?.rotationDeg,
        camera:{model:proj?.cameraModel||null,source:proj?.source,status:proj?.status,selectedCandidate:proj?.placementQuality?.selectedCandidate,H_floor_to_image_metric:proj?.metric||null,H_image_to_floor_metric:proj?.inverse||null},
        placement:{resolved:s.scene.placementResolved,quality:s.scene.placementQuality?{version:s.scene.placementQuality.version,state:s.scene.placementQuality.state,value:s.scene.placementQuality.value,resolvedBy:s.scene.placementQuality.resolvedBy}:null},
        geometryValidation:s.scene.geometryValidation?{status:s.scene.geometryValidation.status,decision:s.scene.geometryValidation.decision,reasons:s.scene.geometryValidation.reasons}:null,
        photoScene:ps?{status:ps.status,confidence:ps.confidence,posee:ps.posee,qualityPassStatus:ps.qualityPassStatus,firstRenderMs:ps.firstRenderMs,qualityUpdateMs:ps.qualityUpdateMs,sceneBuildMs:ps.sceneBuildMs,provenance:ps.provenance}:null,
        analysis:st.analyse||st.analysis?{status:(st.analyse||st.analysis).status,texte:(st.analyse||st.analysis).texte,totalMs:(st.analyse||st.analysis).totalMs,networkMs:(st.analyse||st.analysis).networkMs}:null,
        quality:a.renderQualityDiagnostics(),occlusionSafety:s.masks.occlusionSafety?.stats||null}};
  },PRODUCT);
  const w=(f,b64)=>{if(b64)fs.writeFileSync(`${root}/automatic/${f}`,Buffer.from(b64,'base64'));};
  w('render.png',out.frame);w('perspective-grid.png',out.grid);w('floor-mask.png',out.coverage);w('occluder-mask.png',out.occlusion);
  if(out.raw)fs.writeFileSync(`${root}/automatic/automatic-scene.json`,JSON.stringify(out.raw));
  const sourceSize=JSON.parse(JSON.stringify(out.info.engineSize));
  fs.writeFileSync(`${root}/automatic/info.json`,JSON.stringify({sourceFile:'source/source.png',originalPath:'C:/Users/jonat/Downloads/test salon parquet.png',
    uploadToPosedMs:tPosed,analysisRequests:requests.map(r=>r.path),pageErrors:errors,...out.info},null,2));
  console.log(JSON.stringify({tPosed,requests:requests.map(r=>r.path),status:out.info.photoScene,geometry:out.info.geometryValidation,render:out.info.renderResolution,renderMs:out.info.renderMs,errors}));
}finally{await browser.close();}
