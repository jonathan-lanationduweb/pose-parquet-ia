/** Exact current production alpha refiner on native source-crop pixels. */
import fs from 'node:fs';
import {refineOcclusion} from '../web/scene/occlusion-refiner.js';
const root='review/dependency-audit',rows=[];
for(const meta of JSON.parse(fs.readFileSync(root+'/cases.json','utf8'))){
 const dir=root+'/'+meta.name,coarse=new Uint8ClampedArray(fs.readFileSync(dir+'/coarse.bin')),
 image=new Uint8ClampedArray(fs.readFileSync(dir+'/image.rgba')),times=[];let result;
 for(let i=0;i<6;i++){const t=performance.now();result=refineOcclusion(coarse,image,meta.width,meta.height);times.push(performance.now()-t);}
 fs.writeFileSync(dir+'/current-alpha.bin',result.alpha);
 rows.push({case:meta.name,timesMs:times,changed:result.changed,boundaryPixels:result.boundaryPixels});
}
fs.writeFileSync(root+'/current-alpha-timings.json',JSON.stringify(rows,null,2));console.log('PASS current production alpha, native pixels, '+rows.length+' cases');
