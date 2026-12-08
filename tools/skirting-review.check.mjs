// Test navigateur RÉEL de review/skirting-separation-v3/compare.html.
//   PPAI_PLAYWRIGHT_CORE=<playwright-core> PPAI_OUT=<dossier> node tools/skirting-review.check.mjs
// Profil navigateur vierge : les décisions saisies ici sont des décisions de TEST,
// écrites dans PPAI_OUT, jamais dans la revue humaine.
import fs from 'node:fs';import path from 'node:path';import assert from 'node:assert/strict';
import {createRequire} from 'node:module';import {pathToFileURL} from 'node:url';
const {chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE);
const out=process.env.PPAI_OUT||'review/skirting-separation-v3/browser-check';fs.mkdirSync(out,{recursive:true});
const page_url=pathToFileURL(path.resolve('review/skirting-separation-v3/compare.html')).href+'?testOnly=1';
const browser=await chromium.launch({channel:'chrome',headless:true});
const results={};

async function charge(p){await p.goto(page_url);await p.waitForFunction(()=>{const i=document.getElementById('bas');return i.complete&&i.naturalWidth>0;});}
const statut=p=>p.locator('#statut').textContent();
const tab=(p,id)=>p.locator(`#onglets button[data-scene="${id}"]`);
async function clic(p,sel,mobile){const l=p.locator(sel);if(mobile)await l.tap();else await l.click();}

async function scenario(nom,options,mobile){
 const ctx=await browser.newContext({...options,acceptDownloads:true});const p=await ctx.newPage();const erreurs=[];
 p.on('pageerror',e=>erreurs.push(e.message));
 await charge(p);
 // 1. vues source / V2 / V3, curseur, bascule
 await p.selectOption('#gauche','source');await p.selectOption('#droite','candidate');
 assert.match(await p.locator('#bas').getAttribute('src'),/chambre\/source\.jpg$/);
 assert.match(await p.locator('#haut').getAttribute('src'),/chambre\/candidate\.jpg$/);
 await p.selectOption('#gauche','current');
 assert.match(await p.locator('#bas').getAttribute('src'),/chambre\/current\.jpg$/);
 await p.locator('#curseur').fill('20');
 assert.equal(await p.locator('#haut').evaluate(e=>e.style.clipPath),'inset(0px 0px 0px 20%)');
 await clic(p,'#bascule',mobile);
 assert.equal(await p.locator('#curseur').inputValue(),'100');
 await clic(p,'#bascule',mobile);
 assert.equal(await p.locator('#curseur').inputValue(),'0');
 assert.equal(await p.locator('#haut').evaluate(e=>e.style.clipPath),'inset(0px 0px 0px 0%)');
 // 2. scène A accepte, scène B refuse, retour A : décision toujours là
 await clic(p,'#accepter',mobile);
 assert.match(await statut(p),/accepted → human-reviewed-positive \(human-review,/);
 await clic(p,'#onglets button[data-scene="sejour"]',mobile);
 await clic(p,'#refuser',mobile);
 assert.match(await statut(p),/rejected → human-reviewed-rejected/);
 await clic(p,'#onglets button[data-scene="chambre"]',mobile);
 assert.match(await statut(p),/accepted → human-reviewed-positive/);
 assert.equal(await tab(p,'chambre').locator('.badge').textContent(),'accepted');
 // 3. corriger : points en coordonnées SOURCE (pas CSS)
 await clic(p,'#onglets button[data-scene="petite-piece"]',mobile);
 await clic(p,'#corriger',mobile);
 const box=await p.locator('#dessin').boundingBox();
 const res=await p.evaluate(()=>window.__revue.scenes.find(s=>s.sceneId==='petite-piece').sourceResolution);
 const fr=[[.10,.80],[.30,.74],[.30,.78],[.10,.84]],attendu=[];
 for(const [fx,fy] of fr){const x=box.x+fx*box.width,y=box.y+fy*box.height;
  if(mobile)await p.touchscreen.tap(x,y);else await p.mouse.click(x,y);
  attendu.push([fx*res.width,fy*res.height]);}
 await clic(p,'#validerCorrection',mobile);
 assert.match(await statut(p),/corrected → human-corrected/);
 const edge=await p.evaluate(()=>{const b=document.getElementById('dessin').getBoundingClientRect();return window.__revue.versSource({clientX:b.right+2,clientY:b.bottom+2});});
 assert.deepEqual(edge,[res.width,res.height],'pixel-edge coordinates must reach the image border');
 const stocke=await p.evaluate(()=>window.__revue.lire()['petite-piece']);
 assert.equal(stocke.optionalCorrectionGeometry.length,1);
 stocke.optionalCorrectionGeometry[0].forEach(([x,y],i)=>{assert.ok(Math.abs(x-attendu[i][0])<=1.5&&Math.abs(y-attendu[i][1])<=1.5,`point ${i} ${x},${y} vs ${attendu[i]}`);});
 assert.deepEqual(stocke.sourceResolution,res);
 // 4. salon accepte ; champs obligatoires de l'export
 await clic(p,'#onglets button[data-scene="salon"]',mobile);
 await clic(p,'#accepter',mobile);
 const d=await p.evaluate(()=>window.__revue.lire());
 assert.deepEqual(Object.keys(d).sort(),['chambre','petite-piece','salon','sejour']);
 for(const v of Object.values(d))for(const k of ['sceneId','candidateVersion','decision','timestamp','reviewer','sourceResolution','algorithmVersion','automaticState','automaticRisk','automaticRemovedRatio','candidateGeometry','optionalCorrectionGeometry','notes','photoHash','baselineMaskHash','candidateHash','skirtingConfigHash','manualGeometryHash'])assert.ok(k in v,k);
 assert.equal(d['petite-piece'].automaticState,'SKIRTING_REVIEW_RECOMMENDED');
 assert.equal(d.chambre.reviewer,'human-review');
 // 5. export → reload → stockage vidé → import → mêmes décisions, export identique
 const [dl1]=await Promise.all([p.waitForEvent('download'),clic(p,'#exporter',mobile)]);
 const f1=path.join(out,`${nom}-export-1.json`);await dl1.saveAs(f1);
 await p.reload();await charge(p);
 assert.equal(await tab(p,'chambre').locator('.badge').textContent(),'accepted');  // persistance
 await p.evaluate(()=>localStorage.clear());await p.reload();await charge(p);
 assert.equal(await tab(p,'chambre').locator('.badge').count(),0);
 await p.locator('#importer').setInputFiles(f1);
 await p.waitForFunction(()=>/Importé : 4/.test(document.getElementById('infoFichier').textContent));
 assert.deepEqual(await p.evaluate(()=>window.__revue.lire()),d);
 const [dl2]=await Promise.all([p.waitForEvent('download'),clic(p,'#exporter',mobile)]);
 const f2=path.join(out,`${nom}-export-2.json`);await dl2.saveAs(f2);
 assert.equal(fs.readFileSync(f2,'utf8'),fs.readFileSync(f1,'utf8'));
 // 6. import refusé si la résolution ne correspond pas
 const faux=JSON.parse(fs.readFileSync(f1,'utf8'));faux.decisions.chambre.sourceResolution.width=800;
 const ff=path.join(out,`${nom}-bad.json`);fs.writeFileSync(ff,JSON.stringify(faux));
 await p.locator('#importer').setInputFiles(ff);
 await p.waitForFunction(()=>/Import refusé/.test(document.getElementById('infoFichier').textContent));
 assert.deepEqual(await p.evaluate(()=>window.__revue.lire()),d);
 // Strict identity checks in the browser importer, not just the Python loader.
 for(const field of ['candidateVersion','skirtingConfigHash','photoHash','baselineMaskHash']) {
  const altered=JSON.parse(fs.readFileSync(f1,'utf8'));altered.decisions.chambre[field]='different';
  const invalid=path.join(out,`${nom}-bad-${field}.json`);fs.writeFileSync(invalid,JSON.stringify(altered));
  await p.evaluate(()=>document.getElementById('infoFichier').textContent='');
  await p.locator('#importer').setInputFiles(invalid);
  await p.waitForFunction(()=>/Import refusé/.test(document.getElementById('infoFichier').textContent));
  assert.deepEqual(await p.evaluate(()=>window.__revue.lire()),d);
 }
 // mise en page
 const largeur=await p.evaluate(()=>document.scrollingElement.scrollWidth);
 assert.ok(largeur<=options.viewport.width,`débordement horizontal ${largeur}`);
 await p.locator('#onglets button[data-scene="petite-piece"]').click();
 await p.screenshot({path:path.join(out,`${nom}.png`),fullPage:true});
 assert.deepEqual(erreurs,[]);
 results[nom]={ok:true,export:f1,decisions:Object.fromEntries(Object.entries(d).map(([k,v])=>[k,v.decision])),scrollWidth:largeur};
 await ctx.close();
}
try{
 await scenario('desktop-1440',{viewport:{width:1440,height:900}},false);
 await scenario('mobile-390',{viewport:{width:390,height:844},deviceScaleFactor:2,isMobile:true,hasTouch:true},true);
}finally{await browser.close();}
fs.writeFileSync(path.join(out,'result.json'),JSON.stringify(results,null,2));
console.log('skirting-review browser check: ok',JSON.stringify(results));
