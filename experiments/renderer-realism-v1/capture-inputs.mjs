/** Freeze the EXACT inputs of the current photo renderer (web/scene/projective-v2-core.js).
 *   PPAI_PLAYWRIGHT_CORE=<playwright-core> node experiments/renderer-realism-v1/capture-inputs.mjs
 * The engine is not modified: Renderer.prototype.texture/draw are wrapped IN THE PAGE to record
 * what the product uploads and draws. Geometry comes from already-frozen scene JSON files.
 */
import fs from 'node:fs';import {createRequire} from 'node:module';
const {chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE);
const base='http://127.0.0.1:8000',out='review/renderer-realism-v1';
const O='review/oracle-roomvo-benchmark-v1-claude';
const SCENES=[
 {id:'test-salon',raw:'review/test-salon-roomvo-comparison/automatic/automatic-scene.json',photoFile:'review/test-salon-roomvo-comparison/source/source.png',calib:'',scale:1},
 {id:'bureau-vide',raw:`${O}/bureau-vide/stages/auto.json`,photoUrl:'/web/assets/images/room-bureau-vide.jpg',calib:'',scale:1},
 {id:'salle-a-manger',raw:`${O}/salle-a-manger/stages/auto.json`,photoUrl:'/web/assets/images/room-salle-a-manger-meublee.jpg',calib:'',scale:1},
 // AUTO geometry is refused by the engine on this photo: frozen ORACLE geometry is used instead.
 {id:'premibel-chambre',raw:`${O}/premibel-chambre/stages/full-oracle.json`,photoUrl:'/web/assets/images/room-premibel-chambre.jpg',calib:'&calibration=v1',scale:.72},
];
const PRODUCT='CHENF39031';
const browser=await chromium.launch({channel:'chrome',headless:true,args:['--use-angle=d3d11','--enable-gpu']});
const summary=[];
try{
 for(const s of SCENES){
  const p=await browser.newPage({viewport:{width:1440,height:960}});p.setDefaultTimeout(180000);
  const errors=[];p.on('pageerror',e=>errors.push(e.message));
  await p.route('**/*',r=>{const u=new URL(r.request().url());return ['127.0.0.1','localhost'].includes(u.hostname)||u.protocol==='blob:'||u.protocol==='data:'?r.continue():r.abort();});
  await p.goto(base+'/tools/product-concept.html?dev=1&prefetch=0'+s.calib,{waitUntil:'domcontentloaded'});
  await p.waitForFunction(()=>window.__concept?.adapter.connecte);
  const raw=JSON.parse(fs.readFileSync(s.raw,'utf8'));
  const photoB64=s.photoFile?fs.readFileSync(s.photoFile).toString('base64'):null;
  const res=await p.evaluate(async({raw,photoB64,photoUrl,scale,PRODUCT})=>{
   const core=await import('/web/scene/projective-v2-core.js'),R=core.Renderer.prototype;
   const rec={tex:{},draw:null,drawMs:[]};
   if(!R.__wrapped){const t=R.texture,d=R.draw;R.texture=function(k,img,rep){rec.tex[k]=img;return t.call(this,k,img,rep);};
    R.draw=function(sc,pr,v,st,w,h){rec.draw={scene:JSON.parse(JSON.stringify(sc)),product:{...pr},state:{...st},w,h};const t0=performance.now();const r=d.apply(this,arguments);this.gl.finish();rec.drawMs.push(performance.now()-t0);return r;};R.__wrapped=true;}
   let url=photoUrl;if(photoB64){const b=await (await fetch('data:image/png;base64,'+photoB64)).blob();url=URL.createObjectURL(b);}
   const a=window.__concept.adapter;if(!await a.openPhotoScene(raw,url))throw Error('refused '+a.refusScene);
   await a.refineResolution({maxSide:4096});
   const products=window.__concept.PREMIBEL_DEMO_PRODUCTS.filter(x=>['POINF36005','BTRPF39009','CHENF39031','CHENF36014','CHENF36015'].includes(x.id)),pr=products.find(x=>x.id===PRODUCT);
   const frame=await a.applyProfile({...pr.renderProfile,scale},0);if(!frame)throw Error('no frame');
   const png=c=>c.toDataURL('image/png').split(',')[1];
   const main={draw:rec.draw,frame:png(frame),photo:png(rec.tex.photo),floor:png(rec.tex.floorMask),occ:png(rec.tex.occluderMask),lighting:png(rec.tex.lighting),reflection:png(rec.tex.reflection),albedo:png(rec.tex[rec.draw.product.textureKey]),diag:a.renderQualityDiagnostics().presentation};
   // Product-change cache test in the PRODUCT engine: 5 switches, count light preparations.
   const before=a.renderQualityDiagnostics().presentation.preparations,switches=[],albedos={};
   for(const q of products){const t0=performance.now();await a.applyProfile({...q.renderProfile,scale},0);switches.push({id:q.id,pattern:q.renderProfile.pattern,ms:performance.now()-t0,draw:rec.draw.product,state:{pattern:rec.draw.state.pattern,widthM:rec.draw.state.widthM,lengthM:rec.draw.state.lengthM,chevronAngle:rec.draw.state.chevronAngle,finishGloss:rec.draw.state.finishGloss}});albedos[q.id]=png(rec.tex[rec.draw.product.textureKey]);}
   main.productSwitch={preparationsBefore:before,preparationsAfter:a.renderQualityDiagnostics().presentation.preparations,switches};main.albedos=albedos;main.drawMs=rec.drawMs;
   return main;
  },{raw,photoB64,photoUrl:s.photoUrl?base+s.photoUrl:null,scale:s.scale,PRODUCT});
  const d=`${out}/${s.id}/inputs`;fs.mkdirSync(d,{recursive:true});fs.mkdirSync(`${out}/${s.id}/albedos`,{recursive:true});
  for(const k of ['frame','photo','floor','occ','lighting','reflection','albedo'])fs.writeFileSync(`${d}/${k==='frame'?'product-current-render':k}.png`,Buffer.from(res[k],'base64'));
  for(const [k,v] of Object.entries(res.albedos))fs.writeFileSync(`${out}/${s.id}/albedos/${k}.png`,Buffer.from(v,'base64'));
  fs.writeFileSync(`${d}/draw.json`,JSON.stringify({scene:s.id,product:PRODUCT,geometrySource:s.raw,draw:res.draw,presentation:res.diag,productSwitch:res.productSwitch,drawMs:res.drawMs,pageErrors:errors},null,2));
  summary.push({id:s.id,size:[res.draw.w,res.draw.h],lightTint:res.draw.state.lightTint,gloss:res.draw.state.finishGloss,prep:[res.productSwitch.preparationsBefore,res.productSwitch.preparationsAfter],errors});
  console.log(JSON.stringify(summary.at(-1)));await p.close();
 }
}finally{await browser.close();}
