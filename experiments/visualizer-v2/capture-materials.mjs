import fs from 'node:fs';
import {createRequire} from 'node:module';
const {chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE||'C:/Users/jonat/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const root='experiments/visualizer-v2/data',base='http://127.0.0.1:8896',browser=await chromium.launch({channel:'chrome',headless:true}),variants={};
try{const p=await browser.newPage();p.setDefaultTimeout(120000);await p.route('**/*',r=>{const u=new URL(r.request().url());return u.origin!==base||u.pathname.startsWith('/v1/')?r.abort():r.continue()});await p.goto(base+'/tools/product-concept.html?dev=1&prefetch=0');await p.waitForFunction(()=>window.__concept?.adapter.connecte);
 const raw=JSON.parse(fs.readFileSync('web/data/scenes/bureau-vide.json'));
 await p.evaluate(async raw=>{const a=window.__concept.adapter;await a.openPhotoScene(raw,'/web/assets/images/'+raw.image.file);a.confirmPlacement({scale:1});},raw);
 for(const id of ['CHENF36014','BTRPF39009','POINF36005']){
  variants[id]={};for(const pattern of ['lames','baton-rompu','point-de-hongrie']){
   const value=await p.evaluate(async({id,pattern})=>{const c=window.__concept,a=c.adapter,profile={...c.PREMIBEL_DEMO_PRODUCTS.find(p=>p.id===id).renderProfile,pattern};if(pattern==='lames'){profile.widthM=.15;profile.lengthM=1.9}else{profile.widthM=.09;profile.lengthM=pattern==='baton-rompu'?.6:.52;}
    await a.applyProfile(profile,0);const s=a.diagnosticSnapshot();const {materialMapsAsync}=await import('/web/scene/material.js'),{physicalPattern}=await import('/web/scene/world-pattern.js');const maps=await materialMapsAsync(s.config.material,s.config);const cv=document.createElement('canvas');cv.width=cv.height=maps.albedo[0].size;cv.getContext('2d').putImageData(new ImageData(new Uint8ClampedArray(maps.albedo[0].data),cv.width,cv.height),0,0);return{png:cv.toDataURL().split(',')[1],...physicalPattern(s.config.material,s.config),widthM:profile.widthM,lengthM:profile.lengthM};},{id,pattern});
   fs.writeFileSync(`${root}/${id}-${value.type}.png`,Buffer.from(value.png,'base64'));delete value.png;variants[id][value.type]={...value,texture:`${id}-${value.type}.png`};console.log('MATERIAL',id,pattern);
  }
 }
 fs.writeFileSync(`${root}/variants.json`,JSON.stringify(variants,null,2));
}finally{await browser.close()}
