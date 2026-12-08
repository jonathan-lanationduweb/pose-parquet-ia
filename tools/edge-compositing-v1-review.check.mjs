import fs from 'node:fs';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
const {chromium}=createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE);
const root='review/edge-compositing-v1',browser=await chromium.launch({channel:'chrome',headless:true});
const watchdog=setTimeout(()=>browser.close(),180000),rows=[];
try{
 const page=await browser.newPage();page.setDefaultTimeout(90000);
 await page.route('**/__edge-artifact/**',route=>{const rel=new URL(route.request().url()).pathname.split('/__edge-artifact/')[1];if(!rel||rel.includes('..'))return route.abort();route.fulfill({contentType:'image/png',body:fs.readFileSync(root+'/'+rel)});});
 await page.goto('http://127.0.0.1:8000/tools/product-concept.html?dev=1&prefetch=0');
 for(const scene of ['thin-legs','sofa','plant','petite-piece'])for(const method of ['analytic','pymatting']){
  const out=await page.evaluate(async({scene,method})=>{
   const {createEdgeCompositor,compositeEdgePixels}=await import('/web/scene/edge-compositor.js');
   const {blurMask25}=await import('/web/scene/contact-compositor.js');
   const load=async file=>{const im=new Image();im.src='/__edge-artifact/'+scene+'/'+file;await im.decode();const cv=document.createElement('canvas');cv.width=im.naturalWidth;cv.height=im.naturalHeight;const ctx=cv.getContext('2d',{willReadFrequently:true});ctx.drawImage(im,0,0);return {data:ctx.getImageData(0,0,cv.width,cv.height).data,width:cv.width,height:cv.height}};
   const [baseline,wood,foreground,alpha,active]=await Promise.all(['current.png','floorOnly.png',method+'/foreground.png',method+'/alpha.png',method+'/active.png'].map(load));
   const {width,height}=baseline,n=width*height,fg=new Uint8Array(foreground.data),a=new Uint8Array(n),on=new Uint8Array(n);
   for(let i=0;i<n;i++){a[i]=alpha.data[4*i];fg[4*i+3]=a[i];on[i]=active.data[4*i]}
   const contactStart=performance.now(),wide=blurMask25(a,width,height,12,{width,height}),contact=new Uint8Array(n);
   for(let i=0;i<n;i++)contact[i]=Math.round(255*Math.max(0,wide[i]-a[i]/255));
   const contactMs=performance.now()-contactStart,edge={foreground:fg,active:on,contact};
   const compositor=createEdgeCompositor(width,height);if(!compositor)throw Error('No WebGL2');compositor.setPhotoEdges(edge);
   const start=performance.now(),cv=compositor.draw(baseline.data,wood.data),png=cv.toDataURL().split(',')[1],drawAndReadMs=performance.now()-start;
   const copy=document.createElement('canvas');copy.width=width;copy.height=height;copy.getContext('2d').drawImage(cv,0,0);const actual=copy.getContext('2d').getImageData(0,0,width,height).data;
   const cpuStart=performance.now(),expected=compositeEdgePixels({current:baseline.data,floor:wood.data,foreground:fg,active:on,contact}),cpuMs=performance.now()-cpuStart;
   let max=0,unchangedOutside=0,changedPixels=0;for(let i=0;i<n;i++){let changed=false;for(let k=0;k<3;k++){max=Math.max(max,Math.abs(actual[4*i+k]-expected[4*i+k]));if(!on[i])unchangedOutside=Math.max(unchangedOutside,Math.abs(actual[4*i+k]-baseline.data[4*i+k]));changed ||= actual[4*i+k]!==baseline.data[4*i+k]}if(changed)changedPixels++}
   const canvas=document.createElement('canvas');canvas.width=width;canvas.height=height;canvas.getContext('2d').putImageData(new ImageData(expected,width,height),0,0);const cpu=canvas.toDataURL().split(',')[1];
   const gamma=compositor.draw(baseline.data,wood.data,{linear:false}).toDataURL().split(',')[1];
   for(let i=0;i<3;i++){if(compositor.setPhotoEdges(edge))throw Error('Photo edge cache missed');compositor.draw(baseline.data,wood.data)}
   const products={};
   const foreHash=async()=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',fg))).map(x=>x.toString(16).padStart(2,'0')).join('');
   const hashBefore=await foreHash();
   if(scene==='thin-legs'&&method==='analytic')for(const productId of ['CHENF36014','POINF36005']){
    const [other,otherFloor]=await Promise.all([load('current-'+productId+'.png'),load('floor-'+productId+'.png')]);
    if(compositor.setPhotoEdges(edge))throw Error('Product change reuploaded photo edge');
    products[productId]=compositor.draw(other.data,otherFloor.data).toDataURL().split(',')[1];
    if(await foreHash()!==hashBefore)throw Error('Product contaminated foreground RGB');
   }
   const stats=compositor.stats;compositor.destroy();return {png,cpu,gamma,products,foregroundHash:hashBefore,width,height,maxCpuGpuDifference:max,outsideEdgeDifference:unchangedOutside,changedPixels,contactMs,cpuMs,drawAndReadMs,...stats};
  },{scene,method});
  assert.ok(out.maxCpuGpuDifference<=2,JSON.stringify(out));assert.equal(out.outsideEdgeDifference,0);assert.equal(out.photoUploads,1);assert.equal(out.maxGlError,0);
  for(const key of ['png','cpu','gamma']){fs.writeFileSync(`${root}/${scene}/${method}/${key==='png'?'final':key}.png`,Buffer.from(out[key],'base64'));delete out[key]}
  for(const [id,png] of Object.entries(out.products))fs.writeFileSync(`${root}/${scene}/${method}/product-${id}.png`,Buffer.from(png,'base64'));out.products=Object.keys(out.products);rows.push({scene,method,...out});console.log('COMPOSITE',scene,method,out.changedPixels,out.maxCpuGpuDifference);
 }
 fs.writeFileSync(root+'/compositor-tests.json',JSON.stringify(rows,null,2));
}finally{clearTimeout(watchdog);await browser.close()}
