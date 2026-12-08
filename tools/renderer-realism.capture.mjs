/** Product capture for renderer-realism-v1 integration (CURRENT / OFF / NEW).
 *   PPAI_PLAYWRIGHT_CORE=<playwright-core> node tools/renderer-realism.capture.mjs <label> [--enriched] [--query=&realism=off] [--mobile]
 * Opens frozen SceneData (geometry never recomputed) in the real product page, renders CHENF39031,
 * and saves the frame + the engine's coverage/occlusion masks + projection, for invariance checks.
 * --enriched uses the same SceneData with SceneData.light.realismV1 attached (scripts/add_realism_maps.py).
 */
import fs from 'node:fs';import crypto from 'node:crypto';import {createRequire} from 'node:module';
const {chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE);
const args=process.argv.slice(2),label=args[0],enriched=args.includes('--enriched'),mobile=args.includes('--mobile');
const extra=(args.find(a=>a.startsWith('--query='))||'--query=').slice(8);
const scenesDir=(args.find(a=>a.startsWith('--scenes='))||'--scenes=review/renderer-realism-v1-product-integration/scenes').slice(9);
const maxSide=Number((args.find(a=>a.startsWith('--maxside='))||'--maxside=4096').slice(10));
const outRoot=(args.find(a=>a.startsWith('--out='))||'--out=review/renderer-realism-v1-product-integration').slice(6);
const base=process.env.PPAI_BASE||'http://127.0.0.1:8000',out=`${outRoot}/${label}`;
const O='review/oracle-roomvo-benchmark-v1-claude';
const SCENE_SET=(args.find(a=>a.startsWith('--sceneset='))||'').slice(11);
const BUILTIN_SCENES=[
 {id:'test-salon',raw:'review/test-salon-roomvo-comparison/automatic/automatic-scene.json',photoFile:'review/test-salon-roomvo-comparison/source/source.png',calib:'',scale:1},
 {id:'bureau-vide',raw:`${O}/bureau-vide/stages/auto.json`,photoUrl:'/web/assets/images/room-bureau-vide.jpg',calib:'',scale:1},
 {id:'salle-a-manger',raw:`${O}/salle-a-manger/stages/auto.json`,photoUrl:'/web/assets/images/room-salle-a-manger-meublee.jpg',calib:'',scale:1},
 {id:'premibel-chambre',raw:`${O}/premibel-chambre/stages/full-oracle.json`,photoUrl:'/web/assets/images/room-premibel-chambre.jpg',calib:'&calibration=v1',scale:.72},
];
// --sceneset=<json>: [{id, raw, photoUrl, scale?, calib?}] replaces the built-in list (Placement Engine V1 review).
const SCENES=SCENE_SET?JSON.parse(fs.readFileSync(SCENE_SET,'utf8')):BUILTIN_SCENES;
const mainProduct=(args.find(a=>a.startsWith('--product='))||'--product=CHENF39031').slice(10);
const only=(args.find(a=>a.startsWith('--only='))||'--only=').slice(7).split(',').filter(Boolean);
const PRODUCTS=[mainProduct,...['CHENF39031','CHENF36014','CHENF36015','BTRPF39009','POINF36005'].filter(x=>x!==mainProduct)].slice(0,5);
const sha=b=>crypto.createHash('sha256').update(b).digest('hex').slice(0,16);
const browser=await chromium.launch({channel:'chrome',headless:true,args:['--use-angle=d3d11','--enable-gpu']});
const summary={label,enriched,extra,mobile,scenes:{}};
try{
 for(const s of SCENES.filter(x=>!only.length||only.includes(x.id))){
  const ctx=await browser.newContext(mobile?{viewport:{width:390,height:844},deviceScaleFactor:2,isMobile:true,hasTouch:true}:{viewport:{width:1440,height:960}});
  const p=await ctx.newPage();p.setDefaultTimeout(180000);const errors=[],consoleErr=[];
  p.on('pageerror',e=>errors.push(e.message));p.on('console',m=>{if(m.type()==='error'&&!/Failed to load resource/.test(m.text()))consoleErr.push(m.text());});
  await p.route('**/*',r=>{const u=new URL(r.request().url());return ['127.0.0.1','localhost'].includes(u.hostname)||u.protocol==='blob:'||u.protocol==='data:'?r.continue():r.abort();});
  await p.goto(base+'/tools/product-concept.html?dev=1&prefetch=0'+s.calib+extra,{waitUntil:'domcontentloaded'});
  await p.waitForFunction(()=>window.__concept?.adapter.connecte);
  const rawPath=enriched?`${scenesDir}/${s.id}.json`:s.raw;
  const raw=JSON.parse(fs.readFileSync(rawPath,'utf8'));
  const photoB64=s.photoFile?fs.readFileSync(s.photoFile).toString('base64'):null;
  const res=await p.evaluate(async({raw,photoB64,photoUrl,scale,PRODUCTS,maxSide})=>{
   const core=await import('/web/scene/projective-v2-core.js'),RP=core.Renderer.prototype,gpu=[];
   if(!RP.__timed){const d0=RP.draw;RP.draw=function(...a){const t=performance.now();const r=d0.apply(this,a);this.gl.finish();(window.__gpuDraws||(window.__gpuDraws=[])).push(performance.now()-t);return r;};RP.__timed=true;}
   let url=photoUrl;if(photoB64){const b=await (await fetch('data:image/png;base64,'+photoB64)).blob();url=URL.createObjectURL(b);}
   const a=window.__concept.adapter,t0=performance.now();if(!await a.openPhotoScene(raw,url))return {refused:String(a.refusScene||'refused')};const openMs=performance.now()-t0;
   await a.refineResolution({maxSide});
   const all=window.__concept.PREMIBEL_DEMO_PRODUCTS,prod=id=>all.find(x=>x.id===id);
   const t1=performance.now();const frame=await a.applyProfile({...prod(PRODUCTS[0]).renderProfile,scale},0);const renderMs=performance.now()-t1;
   if(!frame)return {refused:'no-frame: '+JSON.stringify(a.renderQualityDiagnostics?.().presentation?.fallbackReason||window.__concept?.state?.photoScene?.geometryValidation?.decision||'gate')};
   const s=a.diagnosticSnapshot(),W=s.size.width,H=s.size.height;
   const png=c=>c.toDataURL('image/png').split(',')[1];
   const mask=v=>{const c=document.createElement('canvas');c.width=W;c.height=H;const x=c.getContext('2d'),im=x.createImageData(W,H);for(let i=0;i<W*H;i++){const q=v?.[i]||0;im.data[i*4]=im.data[i*4+1]=im.data[i*4+2]=q;im.data[i*4+3]=255;}x.putImageData(im,0,0);return png(c);};
   const z=s.scene.floorZones[0].plane.projection;
   const pres0=JSON.parse(JSON.stringify(a.renderQualityDiagnostics().presentation));
   const main={frame:png(frame),coverage:mask(s.masks.coverage),occlusion:mask(s.masks.occlusion),
     projection:JSON.stringify({metric:z.metric,camera:z.cameraModel,floorPlane:z.floorPlane}),size:[W,H],openMs,renderMs,presentation:pres0};
   // Product changes: map preparations must not increase.
   const switches=[];for(const id of PRODUCTS.slice(1)){const t=performance.now();const f=await a.applyProfile({...prod(id).renderProfile,scale},0);switches.push({id,ms:performance.now()-t,ok:!!f,realism:a.renderQualityDiagnostics().presentation.realism,pattern:prod(id).renderProfile.pattern});}
   const t2=performance.now();const back=await a.applyProfile({...prod(PRODUCTS[0]).renderProfile,scale:scale+1e-9},0);switches.push({id:PRODUCTS[0]+'(redraw)',ms:performance.now()-t2,ok:!!back});
   main.redraw=back?png(back):null;main.switches=switches;main.presentationAfter=a.renderQualityDiagnostics().presentation;
   window.__gpuDraws=[];for(let i=2;i<9;i++)await a.applyProfile({...prod(PRODUCTS[0]).renderProfile,scale:scale+i*1e-9},0);const gd=[...window.__gpuDraws].sort((x,y)=>x-y);main.gpuDrawMs=gd.length?gd[gd.length>>1]:null;
   return main;
  },{raw,photoB64,photoUrl:s.photoUrl?base+s.photoUrl:null,scale:s.scale,PRODUCTS,maxSide});
  const d=`${out}/${s.id}`;fs.mkdirSync(d,{recursive:true});
  if(res.refused){fs.writeFileSync(`${d}/info.json`,JSON.stringify({scene:s.id,sceneFile:rawPath,refused:res.refused,pageErrors:errors,consoleErrors:consoleErr},null,2));console.log(s.id,'REFUSED',res.refused);summary.scenes[s.id]={refused:res.refused};await ctx.close();continue;}
  for(const k of ['frame','coverage','occlusion','redraw'])if(res[k])fs.writeFileSync(`${d}/${k}.png`,Buffer.from(res[k],'base64'));
  const info={scene:s.id,sceneFile:rawPath,size:res.size,openMs:res.openMs,renderMs:res.renderMs,gpuDrawMs:res.gpuDrawMs,query:extra,presentation:res.presentation,presentationAfter:res.presentationAfter,switches:res.switches,
   hashes:{coverage:sha(Buffer.from(res.coverage,'base64')),occlusion:sha(Buffer.from(res.occlusion,'base64')),projection:sha(res.projection),frame:sha(Buffer.from(res.frame,'base64'))},pageErrors:errors,consoleErrors:consoleErr};
  fs.writeFileSync(`${d}/info.json`,JSON.stringify(info,null,2));fs.writeFileSync(`${d}/projection.json`,res.projection);
  summary.scenes[s.id]=info.hashes;console.log(s.id,JSON.stringify({...info.hashes,render:Math.round(res.renderMs),errors,consoleErr,engine:res.presentation.engine,fallback:res.presentation.fallbackReason,realism:res.presentation.realism||null}));
  await ctx.close();
 }
 fs.writeFileSync(`${out}/summary.json`,JSON.stringify(summary,null,2));
}finally{await browser.close();}
