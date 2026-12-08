import assert from 'node:assert/strict';
import {buildConservativeOcclusion} from '../web/scene/conservative-occlusion.js';
import {mergeSourceTracedOcclusion} from '../web/scene/source-traced-occlusion.js';
const width=80,height=60,n=width*height,coverage=new Uint8Array(n).fill(255),coarse=new Uint8Array(n),refined=new Uint8Array(n),traced=new Uint8Array(n);
const auto=()=>buildConservativeOcclusion({coarse,refined,coverage,width,height});
// A one-pixel authored structure remains complete; no floor is added beside it.
for(let y=10;y<50;y++)traced[y*width+40]=255;
traced[9*width+40]=128;
let base=auto(),r=mergeSourceTracedOcclusion(base,{traced,coverage,refined});
for(let y=10;y<50;y++){assert.equal(r.merged[y*width+40],255);assert.equal(r.merged[y*width+39],0);assert.equal(r.merged[y*width+41],0)}
assert.equal(r.merged[9*width+40],128,'keep source pixel coverage, not opaque threshold');
assert.ok(base.merged.every(v=>v===0),'no mutation of baseline');
assert.equal(r.stats.sourceTracedArea,40+128/255);assert.equal(r.stats.additionalPreservedArea,0);
// Existing uncertain objects retain their expansion; explicit traces do not erase overlaps.
for(let y=20;y<35;y++)for(let x=10;x<20;x++)coarse[y*width+x]=refined[y*width+x]=255;
base=auto();const original=new Uint8ClampedArray(base.merged);r=mergeSourceTracedOcclusion(base,{traced,coverage,refined});
assert.ok(base.merged[25*width+9]>0);
for(let i=0;i<n;i++)if(!traced[i])assert.equal(r.merged[i],original[i]);
traced[25*width+9]=128;r=mergeSourceTracedOcclusion(base,{traced,coverage,refined});assert.ok(r.merged[25*width+9]>=original[25*width+9]);
assert.throws(()=>mergeSourceTracedOcclusion(base,{traced:new Uint8Array(1),coverage,refined}));
console.log('PASS source-traced contours: thin structure, exact AA, no extra floor, automatic overlap retained, stats, dimensions');
