/** Run from repository root. Reads existing scenes only; all writes isolated. */
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
const {chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE || 'C:/Users/jonat/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const base='http://127.0.0.1:8896',out='review/visualizer-v2-benchmark',assets='experiments/visualizer-v2/data';
fs.mkdirSync(out,{recursive:true});fs.mkdirSync(assets,{recursive:true});
const cases=[
 {id:'bureau-vide',label:'Pièce vide profonde'},
 {id:'thin-legs',label:'Séjour · table et chaises',raw:'review/parquet-placement/thin-legs/new.json',photo:'review/foreground-mask-v5/thin-legs/01-original.png'},
 {id:'chambre',label:'Chambre'}, {id:'petite-piece',label:'Petite pièce'},
 {id:'premibel-entree',label:'Entrée · tapis, plante et mobilier'}
];
const products=['CHENF36014','BTRPF39009','POINF36005'];
const browser=await chromium.launch({channel:'chrome',headless:true});
const rows=[],mats=[];
try{
 const p=await browser.newPage({viewport:{width:1440,height:960}});p.setDefaultTimeout(120000);
 await p.route('**/*',r=>{const u=new URL(r.request().url());return u.origin!==base||u.pathname.startsWith('/v1/')?r.abort():r.continue()});
 await p.goto(base+'/tools/product-concept.html?dev=1&prefetch=0');
 await p.waitForFunction(()=>window.__concept?.adapter.connecte);
 for(const c of cases){
  const raw=JSON.parse(fs.readFileSync(c.raw||`web/data/scenes/${c.id}.json`));
  const photo=c.photo||`web/assets/images/${raw.image.file}`;
  const approvalPath=`review/placement-assisted-v3/${c.id}/calibration.json`;
  const approval=fs.existsSync(approvalPath)?JSON.parse(fs.readFileSync(approvalPath)):null;
  await p.evaluate(async({raw,url,approval})=>{const a=window.__concept.adapter;if(!await a.openPhotoScene(raw,url))throw Error(a.refusScene);a.confirmPlacement({guides:approval?.guides,edited:approval?.edited,scale:1,provenance:'visualizer-v2-frozen-baseline'});await a.refineResolution({maxSide:4096});},{raw,url:base+'/'+photo,approval});
  const dest=`${out}/${c.id}`;fs.mkdirSync(dest,{recursive:true});
  for(const product of products){
   const result=await p.evaluate(async product=>{
    const a=window.__concept.adapter,pr=window.__concept.PREMIBEL_DEMO_PRODUCTS.find(p=>p.id===product);
    const frame=await a.applyProfile(pr.renderProfile,0);if(!frame)throw Error('Missing current render');
    const s=a.diagnosticSnapshot(),png=c=>c.toDataURL('image/png').split(',')[1];
    const {materialMapsAsync}=await import('/web/scene/material.js');const maps=await materialMapsAsync(s.config.material,s.config);
    const {physicalPattern}=await import('/web/scene/world-pattern.js');
    const mask=key=>{const cv=document.createElement('canvas');cv.width=s.size.width;cv.height=s.size.height;const ctx=cv.getContext('2d'),im=ctx.createImageData(cv.width,cv.height),v=s.masks[key];for(let i=0;i<cv.width*cv.height;i++){im.data[i*4]=im.data[i*4+1]=im.data[i*4+2]=v?.[i]||0;im.data[i*4+3]=255}ctx.putImageData(im,0,0);return png(cv)};
    const cv=document.createElement('canvas');cv.width=cv.height=maps.albedo[0].size;cv.getContext('2d').putImageData(new ImageData(new Uint8ClampedArray(maps.albedo[0].data),cv.width,cv.height),0,0);
    return {frame:png(frame),floor:mask('coverage'),occluder:mask('occlusion'),material:png(cv),metadata:{size:s.size,image:s.scene.image,H:s.scene.floorZones[0].plane.projection.metric,origin:s.scene.floorZones[0].plane.origin,rotation:s.config.angle||0,plane:s.scene.floorZones[0].plane,profile:pr.renderProfile,pattern:physicalPattern(s.config.material,s.config),quality:a.renderQualityDiagnostics(),light:s.scene.light.lightLayer||null,occlusion:s.masks.occlusionSafety}};
   },product);
   fs.writeFileSync(`${dest}/current-${product}.png`,Buffer.from(result.frame,'base64'));
   if(c===cases[0]){fs.writeFileSync(`${assets}/${product}.png`,Buffer.from(result.material,'base64'));mats.push({id:product,...result.metadata.pattern,profile:result.metadata.profile,texture:`${product}.png`})}
   if(product===products[0]){
    for(const k of ['floor','occluder'])fs.writeFileSync(`${assets}/${c.id}-${k}.png`,Buffer.from(result[k],'base64'));
    const metadata={...c,photo:'/'+photo,...result.metadata};
    fs.writeFileSync(`${assets}/${c.id}-capture.json`,JSON.stringify(metadata,null,2));
    rows.push(metadata);
   }
   console.log('CURRENT',c.id,product,result.metadata.size);
  }
 }
 fs.writeFileSync(`${assets}/captures.json`,JSON.stringify({scenes:rows,products:mats},null,2));
}finally{await browser.close()}
