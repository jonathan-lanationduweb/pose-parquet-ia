/** Synthetic approvals only. Real-photo checks are read-only. */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {spawn} from 'node:child_process';
import {createRequire} from 'node:module';
const {chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE);
const root='review/sam2-annotation-eval',fixture=root+'/ui-synthetic-'+Date.now();fs.mkdirSync(root,{recursive:true});
const code=`from pathlib import Path
from time import sleep
import numpy as np
from PIL import Image
from scripts.foreground_annotation_v6 import AnnotationServer
from scripts.sam2_annotation_v6 import publish
root=Path('${fixture}')
for ident in ['sofa','thin-legs']:
 p=root/'sources'/ident/'01-original.png';p.parent.mkdir(parents=True,exist_ok=True);Image.new('RGB',(640,480),(190,180,160)).save(p)
s=AnnotationServer(('127.0.0.1',0),root/'sources',root/'SYNTHETIC-NOT-HUMAN')
s.sam.status=lambda:{'available':True,'model':'SYNTHETIC-STUB','device':'cpu'}
def predict(scene,request,previous=None):
 sleep(.4)
 mask=np.zeros((480,640),bool);mask[130:290,150:190]=True;mask[290:350,165:166]=True
 if request.get('box'):mask[100:350,110:250]=True
 return {'proposal':publish(root/'sources',scene,mask,'SYNTHETIC-STUB'),'sourceSha256':scene['sha256'],'width':640,'height':480,'timing':{'embeddingMs':1,'clickMs':1}}
s.sam.predict=predict
print(s.server_port,flush=True);s.serve_forever()`;
const child=spawn('.venv/Scripts/python.exe',['-u','-c',code],{stdio:['ignore','pipe','pipe']});let stderr='';child.stderr.on('data',b=>stderr+=b);
const port=await new Promise((resolve,reject)=>{child.stdout.on('data',d=>{const p=Number(String(d).trim());if(p)resolve(p)});child.once('exit',()=>reject(Error(stderr)));setTimeout(()=>reject(Error('fixture timeout '+stderr)),20000).unref();});
const url='http://127.0.0.1:'+port,browser=await chromium.launch({channel:'chrome',headless:true}),results=[];
try{
 const page=await browser.newPage({viewport:{width:1440,height:960},deviceScaleFactor:2}),errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(url);await page.waitForFunction(()=>document.querySelector('#samStatus').textContent.includes('SYNTHETIC-STUB'));
 await page.locator('#workflow').selectOption('sam-assisted-review');await page.locator('#author').fill('SYNTHETIC AUTOMATION — NOT REAL HUMAN GT');
 const clickSource=async(x,y)=>{const r=await page.locator('#board').boundingBox();await page.mouse.click(r.x+x/640*r.width,r.y+y/480*r.height);};
 let calls=[];page.on('request',r=>{if(r.url().includes('/api/sam/sofa')&&r.method()==='POST')calls.push(r.postDataJSON());});
 await clickSource(165,180);await page.waitForFunction(()=>document.querySelector('#samStatus').textContent.includes('AUTOMATIC_PROPOSAL'));
 assert.ok(Math.abs(calls[0].points[0][0]-165)<1);assert.ok(Math.abs(calls[0].points[0][1]-180)<1);
 assert.equal(await page.locator('#objects option').count(),1);assert.match(await page.locator('#origin').textContent(),/NON VALIDÉ/);
 assert.equal(await (await page.request.get(url+'/api/annotation/sofa')).json(),null);
 await page.locator('#draft').click();await page.waitForFunction(()=>document.querySelector('#status').textContent.includes('Brouillon enregistré'));
 let record=await (await page.request.get(url+'/api/annotation/sofa')).json();assert.equal(record.objects[0].annotationMode,'sam-assisted-review');assert.equal(record.maskRevision,null);
 // Undo restores the pre-SAM manual object, redo restores the immutable SAM base.
 await page.locator('#undo').click();await page.locator('#draft').click();await page.waitForFunction(()=>document.querySelector('#status').textContent.includes('Brouillon enregistré'));
 record=await (await page.request.get(url+'/api/annotation/sofa')).json();assert.equal(record.objects[0].annotationMode,'manual');assert.equal(record.objects[0].useProposal,false);
 await page.locator('#redo').click();await page.locator('#reviewed').check();await page.locator('#validateObject').click();await page.waitForFunction(()=>document.querySelector('#status').textContent.includes('Validation humaine enregistrée'));
 record=await (await page.request.get(url+'/api/annotation/sofa')).json();assert.equal(record.objects[0].humanReviewed,true);assert.equal(record.objects[0].humanConfirmed,true);assert.equal(record.objects[0].proposalSource,'sam2');
 assert.equal(record.objects[0].humanDrawnFromScratch,false);
 await page.reload();await page.waitForFunction(()=>document.querySelector('#status').textContent.includes('Relevé local chargé'));assert.match(await page.locator('#origin').textContent(),/VALIDÉ HUMAINEMENT/);
 await page.locator('#workflow').selectOption('sam-assisted-review');await page.locator('[data-mode=sam-box]').click();const board=await page.locator('#board').boundingBox();await page.mouse.move(board.x+90/640*board.width,board.y+50/480*board.height);await page.mouse.down();await page.mouse.move(board.x+260/640*board.width,board.y+360/480*board.height);await page.mouse.up();await page.waitForFunction(()=>document.querySelector('#samStatus').textContent.includes('AUTOMATIC_PROPOSAL'));await page.locator('#draft').click();await page.waitForFunction(()=>document.querySelector('#status').textContent.includes('Brouillon enregistré'));record=await (await page.request.get(url+'/api/annotation/sofa')).json();assert.ok(record.objects[0].region[0]<=80&&record.objects[0].region[2]>=280);assert.equal(record.objects[0].humanConfirmed,false);
 for(const factor of [1,2,4,8]){await page.locator('#zoomPreset').selectOption(String(factor));const width=await page.locator('#board').evaluate(e=>e.getBoundingClientRect().width);assert.equal(width,640*factor);}
 await page.locator('#overlayMode').selectOption('contour');assert.ok(await page.locator('#overlay [filter]').count());await page.locator('#overlayMode').selectOption('original');assert.equal(await page.locator('#overlay').locator('*').count(),0);await page.locator('#overlayMode').selectOption('overlay');
 await page.locator('#fit').click();await page.locator('#workflow').selectOption('sam-assisted-review');await page.locator('#samSeed').check();await page.locator('[data-mode=sam-negative]').click();await clickSource(210,310);await page.waitForFunction(()=>document.querySelector('#samStatus').textContent.includes('AUTOMATIC_PROPOSAL'));
 assert.equal(calls.at(-1).points.at(-1)[2],0);assert.ok(calls.at(-1).seedObject);
 // A pending proposal must not reappear after switching photo.
 page.on('dialog',d=>d.accept());await page.locator('[data-mode=sam-positive]').click();await clickSource(166,330);await page.locator('#scene').selectOption('thin-legs');await page.waitForFunction(()=>document.querySelector('#dimensions').textContent.includes('0 objets validés'));await page.waitForTimeout(700);
 assert.equal(await page.locator('#objects option').count(),0);assert.equal(await (await page.request.get(url+'/api/annotation/thin-legs')).json(),null);
 assert.deepEqual(errors,[]);results.push({synthetic:true,positiveNegative:true,previousMask:true,sourceCoordinates:true,boundingBox:true,autoRegionExpands:true,zoom1248:true,overlayContourOriginal:true,explicitApproval:true,undoRedo:true,reload:true,staleDiscard:true});await page.close();
 for(const width of [1440,390]){
  const p=await browser.newPage({viewport:{width,height:width===390?844:960},deviceScaleFactor:2,isMobile:width===390,hasTouch:width===390}),faults=[];let posts=0;p.on('pageerror',e=>faults.push(e.message));p.on('request',r=>{if(r.method()==='POST')posts++});
  await p.goto(process.env.PPAI_ANNOTATION_URL||'http://127.0.0.1:8768');await p.waitForFunction(()=>document.querySelector('#dimensions').textContent.includes('px'));await p.locator('#workflow').selectOption('sam-assisted-review');
  assert.ok(await p.locator('#samPanel').isVisible());assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));await p.screenshot({path:root+'/annotation-'+width+'.png',fullPage:true});assert.equal(posts,0);assert.deepEqual(faults,[]);results.push({width,dpr:2,realPhotosReadOnly:true,posts,faults});await p.close();
 }
 fs.writeFileSync(root+'/ui-results.json',JSON.stringify(results,null,2));console.log('PASS SAM2 annotation UI',results);
}finally{await browser.close();child.kill();}
