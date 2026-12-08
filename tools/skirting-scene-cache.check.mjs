/** Actual analyzer cache: revalidate only explicit scene selections. */
import fs from 'node:fs';import assert from 'node:assert/strict';
const {analyzeScene,invalidateSceneCache}=await import('../web/scene/analyzer.js');
const raw=JSON.parse(fs.readFileSync('web/data/scenes/sejour.json','utf8'));let revision='a'.repeat(64),calls=0;
globalThis.fetch=async()=>{calls++;return {ok:true,json:async()=>({...structuredClone(raw),skirtingReview:{sourcePhotoHash:revision}})}};
const one=await analyzeScene({sceneId:'sejour',base:'/web/'});
assert.equal(one.skirtingReview.sourcePhotoHash,revision);assert.equal(calls,1);
revision='b'.repeat(64);
assert.equal((await analyzeScene({sceneId:'sejour',base:'/web/'})).skirtingReview.sourcePhotoHash,one.skirtingReview.sourcePhotoHash);assert.equal(calls,1);
invalidateSceneCache('sejour','/web/');const two=await analyzeScene({sceneId:'sejour',base:'/web/'});
assert.equal(two.skirtingReview.sourcePhotoHash,revision);assert.equal(calls,2);
console.log('PASS explicit scene invalidation; ordinary reuse does not fetch/recalculate');
