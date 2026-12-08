/** A11 — residual shadows must be anchored: isolated dark inlays of the old floor are albedo, not shadows.
    node tools/shadow-anchor-v1.check.mjs */
import assert from 'node:assert/strict';
import {buildShadingMap,buildResidualMaps} from '../web/scene/shading.js';
const W=640,H=400;
function scene(paint){
  const data=new Uint8ClampedArray(W*H*4),coverage=new Uint8Array(W*H).fill(255);
  for(let i=0;i<W*H;i++)data.set([200,200,200,255],i*4);
  paint(data,coverage);
  const source={width:W,height:H,data};
  const sh=buildShadingMap(source,coverage,{blurRadius:.045,contact:.4});
  return buildResidualMaps(source,coverage,sh).fullRes().shadow;
}
const box=(data,x0,y0,s,v)=>{for(let y=y0;y<y0+s;y++)for(let x=x0;x<x0+s;x++)data.set([v,v,v,255],(y*W+x)*4);};
const sum=(m,x0,y0,s)=>{let t=0;for(let y=y0;y<y0+s;y++)for(let x=x0;x<x0+s;x++)t+=m[y*W+x];return t;};
// 1. Isolated black inlay (cabochon) in the middle of the floor: no shadow.
const iso=scene((d)=>box(d,300,250,16,30));
assert.equal(sum(iso,296,246,24),0,'isolated dark inlay must not become a shadow');
// 2. Same dark patch touching an occluder (chair leg hole in the coverage): shadow kept.
const anchored=scene((d,c)=>{box(d,300,250,16,30);for(let y=230;y<266;y++)for(let x=316;x<324;x++)c[y*W+x]=0;});
assert.ok(sum(anchored,300,250,16)>20,'contact shadow next to an occluder must be kept');
// 3. Large free-standing cast shadow (> SHADOW_FREE_MIN_AREA): kept.
const large=scene((d)=>{for(let y=200;y<300;y++)for(let x=200;x<360;x++)d.set([90,90,90,255],(y*W+x)*4);});
assert.ok(sum(large,0,0,W>H?H:W)+sum(large,H,0,H>W-H?W-H:H)>1000,'large cast shadow must be kept');
console.log('PASS shadow-anchor-v1: isolated inlay removed, anchored contact shadow kept, large cast shadow kept');
