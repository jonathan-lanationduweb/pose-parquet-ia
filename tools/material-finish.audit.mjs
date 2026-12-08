/** READ-ONLY catalogue finish audit: PRODUCT / RAW FINISH DATA / NORMALIZED FINISH / CONFIDENCE.
 *   node tools/material-finish.audit.mjs  -> review/material-finish-v1/finish-matrix.{json,csv}
 */
import fs from 'node:fs';import {createRequire} from 'node:module';
import {normalizeFinish} from '../web/scene/material-finish.js';
const require=createRequire(import.meta.url);globalThis.window={};
for(const f of ['./product-catalog.js','./premibel-catalog-data.js','./parquet-inspirations.js'])require(f);
const commercial=new Set(window.PP_PREMIBEL_PRODUCTS.map(p=>p.id));
const all=[...window.PP_PREMIBEL_PRODUCTS,...window.PP_PREMIBEL_CATALOG.filter(p=>!commercial.has(p.id)),...window.PP_PARQUET_INSPIRATIONS];
const rows=all.map(p=>{const n=normalizeFinish(p);return {id:p.id,name:p.name,source:commercial.has(p.id)?'commercial':p.source||'catalogue',pattern:p.renderProfile?.pattern||p.pattern||null,renderable:p.renderable!==false&&Boolean(p.renderProfile),rawFinish:p.finish??null,rawAspect:p.aspect??null,category:n.category,roughness:n.roughness,specF0:n.specF0,confidence:n.confidence,fallback:n.fallback,surfaceTokens:n.surfaceTokens.join(' ')};});
const count=(f)=>rows.reduce((m,r)=>(m[f(r)]=(m[f(r)]||0)+1,m),{});
const summary={products:rows.length,byCategory:count(r=>r.category),byConfidence:count(r=>r.confidence),renderableByCategory:count(r=>r.renderable?r.category:'not-renderable'),renderableStraightByCategory:count(r=>r.renderable&&r.pattern==='lames'?r.category:'-')};
fs.writeFileSync('review/material-finish-v1/finish-matrix.json',JSON.stringify({summary,rows},null,2));
fs.writeFileSync('review/material-finish-v1/finish-matrix.csv',['id;name;source;pattern;renderable;rawFinish;rawAspect;category;roughness;specF0;confidence;fallback'].concat(rows.map(r=>[r.id,JSON.stringify(r.name),r.source,r.pattern,r.renderable,r.rawFinish,r.rawAspect,r.category,r.roughness,r.specF0,r.confidence,r.fallback].join(';'))).join('\n'));
console.log(JSON.stringify(summary,null,1));
for(const r of rows.filter(r=>r.source==='commercial'||r.id==='CHEN39225'))console.log(r.id,r.pattern,'|',r.rawFinish,'|',r.rawAspect,'->',r.category,r.roughness,r.confidence,r.fallback?'FALLBACK':'');
