import assert from 'node:assert/strict';import{rasterSize}from'../web/scene/render-resolution.js';
const native=rasterSize(1600,1067);assert.equal(native.width,1600);assert.equal(native.height,1067);
const small=rasterSize(6000,4000,{pixelWidth:1000,pixelHeight:667});assert.ok(small.width<=1001);assert.ok(small.height<=667);
const cap=rasterSize(6000,4000);assert.ok(cap.width*cap.height<=8_000_000);assert.ok(cap.width<=4096);
const gpu=rasterSize(6000,4000,{maxSide:2048});assert.equal(gpu.width,2048);
assert.equal(rasterSize(900,600,{pixelWidth:5000,pixelHeight:4000}).width,900);assert.throws(()=>rasterSize(0,100));
console.log('PASS source-only sampling, no upscale, GPU/pixel caps and dynamic viewport density');
