/** Agent-operated visual adjustments for review; never human ground truth. */
import fs from 'node:fs';import assert from 'node:assert/strict';import{createRequire}from'node:module';
const{chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE),root='review/placement-assisted-v3',base='http://127.0.0.1:8000';
const cases=[...['thin-legs','sofa','plant','dark'].map(id=>({id,photo:`review/foreground-mask-v5/${id}/01-original.png`,raw:`review/parquet-placement/${id}/new.json`})),...['chambre','petite-piece','chambre-parisienne','salon-angle'].map(id=>({id,photo:'web/assets/images/'+JSON.parse(fs.readFileSync(`web/data/scenes/${id}.json`)).image.file,raw:`web/data/scenes/${id}.json`}))];cases.push({id:'tilted-control',photo:'review/parquet-placement/tilted-control/source.png',raw:'review/parquet-placement/tilted-control/scene.json'});
// Review-only visual guide choices. No scene IDs occur in production calibration code.
const edits={
 'thin-legs':{horizon:.30,note:'Slightly raised convergence of room edges; retain two room directions; absolute scale unmeasured.'},
 'dark':{horizon:.497,vanishingX:[49.5,.49],note:'Depth direction adjusted to the corridor mouldings; back-wall direction almost horizontal.'},
 'petite-piece':{horizon:.445,note:'Small horizon adjustment against the visible baseboards around the desk.'},
 'chambre-parisienne':{horizon:.49,note:'Small depth adjustment against the two visible floor/wall junctions; cropped principal point retained.'},
 'salon-angle':{horizon:.475,note:'Adjust depth convergence against right-hand baseboard; retain horizontal rear wall and cropped principal point.'}
};
const models=JSON.parse(fs.readFileSync(root+'/experiments/geocalib-results.json','utf8'));const browser=await chromium.launch({channel:'chrome',headless:true}),rows=[];
try{const p=await browser.newPage({viewport:{width:1440,height:900}});p.setDefaultTimeout(90000);const errors=[];p.on('pageerror',e=>errors.push(e.message));
 for(const c of cases)await p.route('**/assisted-source/'+c.id,r=>r.fulfill({contentType:c.photo.endsWith('.png')?'image/png':'image/jpeg',body:fs.readFileSync(c.photo)}));
 await p.goto(base+'/tools/product-concept.html?dev=1&prefetch=0');await p.waitForFunction(()=>window.__concept?.adapter.connecte);
 for(const c of cases){const raw=JSON.parse(fs.readFileSync(c.raw,'utf8')),dest=root+'/'+c.id;fs.mkdirSync(dest,{recursive:true});
  const result=await p.evaluate(async({raw,url,edit,model})=>{
   const c=window.__concept,a=c.adapter;if(!await a.openPhotoScene(raw,url))throw Error(a.refusScene);
   const profile={...c.PREMIBEL_DEMO_PRODUCTS.find(p=>p.id==='CHENF39031').renderProfile,pattern:'lames'};
   if(await a.applyProfile(profile,0)!==null)throw Error('Unresolved production render was revealed');
   const before=a.placementSnapshot(),{placementGuides}=await import('../web/scene/placement-state.js'),{buildDiagnosticLayers,composeDiagnostic}=await import('../web/product/diagnostic-layers.js');
   const png=c=>c.toDataURL('image/png').split(',')[1];
   const grid=s=>composeDiagnostic(s.photo,buildDiagnosticLayers(s,['debugGrid']).layers.debugGrid);
   const autoGrid=grid(before),autoFlat=await a.diagnosticFlatFrame(profile,0),autoFinal=await a.diagnosticPlacementFrame(profile,0);if(!autoFlat||!autoFinal)throw Error('Missing DEV-only baseline diagnostics');
   const guides=placementGuides(before.scene);let edited=false;
   if(edit){edited=true;const change=edit.horizon-guides.horizon;guides.horizon=edit.horizon;
    const w=before.scene.image.width,h=before.scene.image.height,vps=before.scene.floorZones[0].plane.projection.cameraModel.vanishingPoints;
    guides.directions=vps.map((v,i)=>{
      const anchor={x:.5,y:.78};let vx,vy,vw=v[2];if(Math.abs(vw)<1e-8){vx=v[0]/w;vy=v[1]/h;}else{vx=edit.vanishingX?edit.vanishingX[i]:v[0]/vw/w;vy=v[1]/vw/h+change;vw=1;}
      let dx=vx-anchor.x*vw,dy=vy-anchor.y*vw,len=Math.hypot(dx,dy);dx/=len;dy/=len;if(dy>0){dx=-dx;dy=-dy;}let t=.22;for(const[a,d]of[[anchor.x,dx],[anchor.y,dy]]){if(d>0)t=Math.min(t,(.94-a)/d);if(d<0)t=Math.min(t,(.06-a)/d);}
      return {anchor,tip:{x:anchor.x+dx*t,y:anchor.y+dy*t}};
    });
   }
   a.confirmPlacement({guides,edited,scale:1,provenance:'agent-visual-review-not-human-ground-truth'});
   const after=a.placementSnapshot(),correctedGrid=grid(after),correctedFlat=await a.diagnosticFlatFrame(profile,0),correctedFinal=await a.applyProfile(profile,0);if(!correctedFinal)throw Error('Confirmed render missing');
   let modelGrid=null,modelStatus='not-available';
   if(model&&!model.error){
    const pp=before.scene.camera.principalPoint;
    if(pp&&(Math.abs(pp.x-.5)>.005||Math.abs(pp.y-.5)>.005))modelStatus='rejected: model assumes centered principal point; scene declares crop';
    else{try{const {placementFromAxes,placementSnapshot}=await import('../web/scene/placement-solver.js'),{normalized,cross,dot}=await import('../web/scene/camera-model.js');
      const scene=structuredClone(before.scene),f=model.focal[0][0],n=normalized(model.gravity[0].map(x=>-x));
      for(const z of scene.floorZones){const old=z.plane.projection,u0=old.floorPlane.axisU,u=normalized(u0.map((x,i)=>x-dot(n,u0)*n[i])),v=cross(n,u),candidate=placementFromAxes(z.plane,{...scene.camera,principalPoint:{x:.5,y:.5}},scene.image,old,u,v,f,'geocalib-experiment');if(!candidate)throw Error('non-visible plane');z.plane.projection=placementSnapshot(candidate);}
      modelGrid=png(grid({...before,scene}));modelStatus='research-only grid, not accepted for production';
    }catch(error){modelStatus='rejected: '+error.message;}}
   }
   return {original:png(before.photo),autoGrid:png(autoGrid),correctedGrid:png(correctedGrid),autoFlat:png(autoFlat),correctedFlat:png(correctedFlat),autoFinal:png(autoFinal),correctedFinal:png(correctedFinal),modelGrid,modelStatus,before:before.scene.placementQuality,after:after.scene.placementQuality,guides,edited,manualAdjustment:after.scene.manualAdjustment,baselineMatrices:before.scene.floorZones.map(z=>z.plane.projection.metric),correctedMatrices:after.scene.floorZones.map(z=>z.plane.projection.metric)};
  },{raw,url:base+'/assisted-source/'+c.id,edit:edits[c.id]||null,model:models.find(m=>m.scene===c.id)});
  const files={original:'01-original',autoGrid:'02-auto-grid',correctedGrid:'03-corrected-grid',autoFlat:'04-auto-flat',correctedFlat:'05-corrected-flat',autoFinal:'06-auto-final',correctedFinal:'07-corrected-final',modelGrid:'08-geocalib-grid'};
  for(const[k,n]of Object.entries(files))if(result[k])fs.writeFileSync(`${dest}/${n}.png`,Buffer.from(result[k],'base64'));
  const row={scene:c.id,note:edits[c.id]?.note||'Stable control: visually retain Auto V2 geometry; no artificial change for the comparison.',...Object.fromEntries(Object.entries(result).filter(([k])=>!Object.hasOwn(files,k)))};rows.push(row);fs.writeFileSync(dest+'/calibration.json',JSON.stringify(row,null,2));console.log('REVIEW',c.id,'edited',result.edited,result.modelStatus);
 }
 const first=cases[0],beforeRequests=[];await p.evaluate(async({raw,url})=>window.__concept.adapter.openPhotoScene(raw,url),{raw:JSON.parse(fs.readFileSync(first.raw,'utf8')),url:base+'/assisted-source/'+first.id});const cached=await p.evaluate(()=>window.__concept.adapter.placementSnapshot().scene);assert.equal(cached.placementResolved,true);assert.deepEqual(cached.floorZones.map(z=>z.plane.projection.metric),rows[0].correctedMatrices);fs.writeFileSync(root+'/reopened-photo.json',JSON.stringify({approved:true,sameCamera:true,manualAdjustment:cached.manualAdjustment},null,2));
 assert.deepEqual(errors,[]);fs.writeFileSync(root+'/matrix.json',JSON.stringify(rows,null,2));
 const pairs=[['Grille Auto V2','02-auto-grid'],['Grille après étape assistée','03-corrected-grid'],['Flat avant','04-auto-flat'],['Flat après','05-corrected-flat'],['Parquet avant (diagnostic uniquement)','06-auto-final'],['Parquet validé pour revue','07-corrected-final']];
 fs.writeFileSync(root+'/index.html',`<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Placement assisté V3</title><style>body{font:16px system-ui;background:#eeeae3;margin:20px}section{background:white;padding:16px;margin:24px 0;border-radius:12px}.pairs{display:grid;grid-template-columns:1fr 1fr;gap:12px}figure{margin:0}img{width:100%}figcaption{padding:6px;font-weight:bold}@media(max-width:600px){body{margin:8px}.pairs{gap:6px}figcaption{font-size:12px}}</style><h1>Placement assisté V3 · revue visuelle</h1><p>Réglages effectués par l’agent sur les photos, à confirmer par une personne. Échelle supposée. Le parquet « avant » est un diagnostic DEV et reste caché dans le parcours produit.</p>${rows.map(r=>`<section><h2>${r.scene}</h2><p>${r.note}</p><p>${r.edited?'Guides ajustés':'Géométrie conservée après inspection'} · <a href="${r.scene}/calibration.json">Calibration et provenance</a></p><div class="pairs">${pairs.map(([title,file])=>`<figure><figcaption>${title}</figcaption><a href="${r.scene}/${file}.png"><img loading="lazy" src="${r.scene}/${file}.png"></a></figure>`).join('')}</div><details><summary>Expérience GeoCalib indépendante</summary><p>${r.modelStatus}</p>${fs.existsSync(root+'/'+r.scene+'/08-geocalib-grid.png')?`<img loading="lazy" src="${r.scene}/08-geocalib-grid.png">`:''}</details></section>`).join('')}`);
}finally{await browser.close();}
