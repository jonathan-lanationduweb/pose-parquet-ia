/** Real production WebGL placement pairs. Foreground and photo stay unchanged. */
import fs from 'node:fs';import assert from 'node:assert/strict';import{createRequire}from'node:module';
const{chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE);
const oldRoot='review/parquet-placement',root='review/auto-calibration-v2',base=process.env.PPAI_BASE||'http://127.0.0.1:8000';
const cases=[...['thin-legs','sofa','plant','dark'].map(id=>({id,photo:`review/foreground-mask-v5/${id}/01-original.png`,previous:`${oldRoot}/${id}/new.json`,next:`${oldRoot}/${id}/new.json`})),...['chambre','petite-piece','chambre-parisienne','salon-angle'].map(id=>({id,photo:'web/assets/images/'+JSON.parse(fs.readFileSync(`web/data/scenes/${id}.json`)).image.file,previous:`web/data/scenes/${id}.json`,next:`web/data/scenes/${id}.json`}))];
cases.push({id:'tilted-control',photo:oldRoot+'/tilted-control/source.png',previous:oldRoot+'/tilted-control/scene.json',next:oldRoot+'/tilted-control/scene.json'});
const browser=await chromium.launch({channel:'chrome',headless:true}),rows=[];
try{
 for(const variant of['previous','new']){
  const p=await browser.newPage({viewport:{width:1440,height:900},deviceScaleFactor:1});p.setDefaultTimeout(90000);const errors=[];p.on('pageerror',e=>errors.push(e.message));
  for(const c of cases)await p.route('**/placement-source/'+c.id,r=>r.fulfill({contentType:c.photo.endsWith('.png')?'image/png':'image/jpeg',body:fs.readFileSync(c.photo)}));
  await p.goto(base+`/tools/product-concept.html?dev=1&prefetch=0&calibration=${variant==='previous'?'v1':'v2'}`);await p.waitForFunction(()=>window.__concept?.adapter.connecte);
  for(const c of cases){
   const raw=JSON.parse(fs.readFileSync(variant==='previous'?c.previous:c.next,'utf8'));
   const result=await p.evaluate(async({raw,url,variant})=>{
    const a=window.__concept.adapter;if(!await a.openPhotoScene(raw,url))throw Error(a.refusScene);
    const product=window.__concept.PREMIBEL_DEMO_PRODUCTS.find(p=>p.id==='CHENF39031');const profile={...product.renderProfile,pattern:'lames'};
    const final=await a.applyProfile(profile,0);
    if(!final)return {blocked:true,validation:a.geometryValidation};
    const snap=a.diagnosticSnapshot(),{buildDiagnosticLayers,composeDiagnostic,rawMaskCanvas}=await import('../web/product/diagnostic-layers.js');
    const diagnostics=buildDiagnosticLayers(snap,['debugGrid','debugCamera','debugFloorPlane','debugScale']);
    const png=c=>c.toDataURL('image/png').split(',')[1],image=snap.photo;
    const flat=await a.diagnosticFlatFrame();if(!flat)throw Error('FLAT_PARQUET_DEBUG unavailable');
    const boundary=document.createElement('canvas');boundary.width=final.width;boundary.height=final.height;const ctx=boundary.getContext('2d');ctx.drawImage(image,0,0,boundary.width,boundary.height);ctx.strokeStyle='#ff2020';ctx.lineWidth=1;
    for(const z of snap.scene.floorZones){ctx.beginPath();z.mask.polygon.forEach((q,i)=>ctx[i?'lineTo':'moveTo'](q.x*boundary.width,q.y*boundary.height));ctx.closePath();ctx.stroke();}
    const horizon=document.createElement('canvas'),vpOnly=document.createElement('canvas');
    for(const layer of[horizon,vpOnly]){layer.width=final.width;layer.height=final.height;layer.getContext('2d').drawImage(image,0,0,layer.width,layer.height);}
    for(const item of diagnostics.metadata.cameras){
     const [a,b,d]=item.horizonLine,hc=horizon.getContext('2d');hc.strokeStyle='#ffe100';hc.lineWidth=2;hc.beginPath();hc.moveTo(0,-d/b);hc.lineTo(horizon.width,-(a*horizon.width+d)/b);hc.stroke();
     const vc=vpOnly.getContext('2d');vc.font='16px monospace';item.vanishingPoints.forEach((v,i)=>{if(Math.abs(v[2])<1e-9)return;const x=v[0]/v[2],y=v[1]/v[2],px=Math.max(10,Math.min(vpOnly.width-10,x)),py=Math.max(20,Math.min(vpOnly.height-10,y));vc.strokeStyle='#ffcc00';vc.beginPath();vc.arc(px,py,7,0,Math.PI*2);vc.stroke();vc.fillStyle='#222';vc.fillText('VP'+(i+1)+' '+Math.round(x)+','+Math.round(y)+(x!==px||y!==py?' (hors cadre)':''),Math.max(8,Math.min(vpOnly.width-340,px)),py-9);});
    }
    const signature=JSON.stringify(snap.scene.floorZones.map(z=>z.plane.projection));
    const timings=[];for(const angle of[0,90]){const t=performance.now();await a.applyProfile(profile,angle);timings.push(performance.now()-t);if(JSON.stringify(a.visitSnapshot().scene.floorZones.map(z=>z.plane.projection))!==signature)throw Error('orientation recomputed placement');}
    return {horizon:png(horizon),vpOnly:png(vpOnly),original:png(image),mask:png(rawMaskCanvas(snap,'floor')),boundary:png(boundary),grid:png(composeDiagnostic(image,diagnostics.layers.debugGrid)),camera:png(composeDiagnostic(image,diagnostics.layers.debugCamera)),axes:png(composeDiagnostic(image,diagnostics.layers.debugFloorPlane)),scale:png(composeDiagnostic(image,diagnostics.layers.debugScale)),flat:png(flat),final:png(final),placement:snap.scene.placementQuality,validation:a.geometryValidation,cameras:diagnostics.metadata.cameras,signature,productMs:timings};
   },{raw,url:base+'/placement-source/'+c.id,variant});
   const dest=`${root}/${c.id}`;fs.mkdirSync(dest,{recursive:true});
   if(result.blocked){rows.push({id:c.id,variant,...result});console.log('BLOCKED',c.id,variant,JSON.stringify(result.validation));continue;}
   const names={original:'01-original',mask:'02-current-floor-mask',boundary:'09-floor-boundary',grid:variant==='previous'?'02-current-grid':'03-v2-grid',flat:variant==='previous'?'04-current-flat':'05-v2-flat',final:variant==='previous'?'06-current-final':'07-v2-final',camera:variant==='new'?'08-horizon-vp':'08-current-horizon-vp',axes:`11-${variant}-axes`,scale:`12-${variant}-scale`,horizon:`13-${variant}-horizon`,vpOnly:`14-${variant}-vp`};
   for(const[k,n]of Object.entries(names))fs.writeFileSync(`${dest}/${n}.png`,Buffer.from(result[k],'base64'));
   if(variant==='new')fs.writeFileSync(`${dest}/10-quality.json`,JSON.stringify(result.placement,null,2));
   const meta=Object.fromEntries(Object.entries(result).filter(([k])=>!Object.hasOwn(names,k)));rows.push({id:c.id,variant,...meta});console.log('PASS',c.id,variant,result.placement?.value,result.validation.status);
  }
  assert.deepEqual(errors,[]);await p.close();
 }
 fs.writeFileSync(root+'/matrix.json',JSON.stringify(rows,null,2));
 const imgs=[['Grille actuelle','02-current-grid'],['Grille V2','03-v2-grid'],['Flat actuel','04-current-flat'],['Flat V2','05-v2-flat'],['Parquet actuel','06-current-final'],['Parquet V2','07-v2-final']];
 const sections=cases.map(c=>`<section id="${c.id}"><h2>${c.id}</h2><div>${imgs.map(([title,file])=>`<figure><figcaption>${title}</figcaption><img src="${c.id}/${file}.png"></figure>`).join('')}</div><p><a href="${c.id}/09-floor-boundary.png">Contour</a> · <a href="${c.id}/08-horizon-vp.png">Horizon / VP</a> · <a href="${c.id}/11-new-axes.png">Axes U/V</a> · <a href="${c.id}/12-new-scale.png">Échelle</a></p></section>`).join('');
 fs.writeFileSync(root+'/index.html',`<!doctype html><meta charset="utf-8"><title>Parquet placement before/after</title><style>body{font:16px system-ui;margin:24px;background:#eeeae3}section{background:white;margin:24px 0;padding:20px}section>div{display:grid;grid-template-columns:1fr 1fr;gap:12px}figure{margin:0}img{width:100%}figcaption{font-weight:bold;padding:8px}a{color:#64452c}</style><h1>Pose géométrique · avant / après</h1><p>Mêmes photos, masques, produit et éclairage ; seule la géométrie change. Grille 50 cm ; flat sans texture ni lumière. Échelle absolue supposée.</p>${sections}`);
}finally{await browser.close();}
