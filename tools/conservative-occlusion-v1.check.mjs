import assert from 'node:assert/strict';import{buildConservativeOcclusion}from'../web/scene/conservative-occlusion.js';
const w=200,h=120,n=w*h,coarse=new Uint8Array(n),refined=new Uint8Array(n),floor=new Uint8Array(n).fill(255),rug=new Uint8Array(n),rgb=new Uint8Array(4*n);
for(let y=30;y<90;y++)for(let x=50;x<150;x++){coarse[y*w+x]=255;refined[y*w+x]=255;rug[y*w+x]=255;}
// Deliberate foreground erosion by the old refiner must be recovered.
for(let y=30;y<35;y++)for(let x=50;x<150;x++)refined[y*w+x]=0;
let r=buildConservativeOcclusion({coarse,refined,rug,coverage:floor,rgba:rgb,width:w,height:h});
for(let y=30;y<90;y++)for(let x=50;x<150;x++)assert.equal(r.merged[y*w+x],255);
assert.equal(r.merged[15*w+25],0,'no remote floor blobs');assert.equal(r.merged[60*w+47],0,'bounded by 2 source pixels + AA');assert.ok(r.merged[60*w+49]>0);assert.ok(r.stats.additionalPreservedRatio<.05);assert.equal(r.stats.occlusionSafety,'UNRESOLVED','large deliberate recovery must be reported');
// Thin single-pixel structures retain original RGB support, no erosion.
coarse.fill(0);refined.fill(0);rug.fill(0);for(let y=30;y<90;y++)coarse[y*w+100]=refined[y*w+100]=255;
r=buildConservativeOcclusion({coarse,refined,rug,coverage:floor,rgba:rgb,width:w,height:h});assert.equal(r.merged[60*w+100],255);assert.ok(r.contact.some(v=>v));assert.ok(r.stats.thinCount>0);
// Radius expressed in SOURCE coordinates, independent of raster density.
const r2=buildConservativeOcclusion({coarse,refined,rug,coverage:floor,rgba:rgb,width:w,height:h,sourceWidth:w*2,sourceHeight:h*2});assert.equal(r2.merged[60*w+98],0);assert.ok(r2.stats.sourceEquivalentAdditionalArea>=r2.stats.additionalPreservedArea);
assert.equal(r.merged[0],0);assert.throws(()=>buildConservativeOcclusion({coarse:new Uint8Array(1),refined,coverage:floor,width:w,height:h}));
console.log('PASS conservative occlusion: prior recovery, bounded rug fringe, thin structures, source-pixel radius, honest budget gate');
