/** Material Finish V1 normalization checks (Node, no browser):  node tools/material-finish-v1.check.mjs */
import assert from 'node:assert/strict';
import {normalizeFinish,FINISH_CATEGORIES,ROUGHNESS_BOUNDS} from '../web/scene/material-finish.js';
const c=(finish,aspect)=>normalizeFinish({finish,aspect});
// real catalogue strings
assert.equal(c('verni','Brossé, Mat').category,'VARNISH_MATTE');
assert.equal(c('verni','Brossé, Satiné').category,'VARNISH_SATIN');
assert.equal(c('verni','Satiné, Vieilli').category,'VARNISH_SATIN');
assert.equal(c('verni','Brillant').category,'VARNISH_GLOSS');
assert.equal(c('huile','Brossé, Mat, Fumé').category,'OIL_MATTE');
assert.equal(c('huile','Satiné').category,'OIL_SATIN');
assert.equal(c('huile','').category,'OIL_MATTE');
assert.equal(c('brut','Brossé, Tramé').category,'RAW');
// explicit sheen = high confidence; coating only = medium; no data = low + fallback SATIN
assert.equal(c('verni','Mat').confidence,'high');
assert.equal(c('huile','Brossé').confidence,'medium');
const u=c('verni','Brossé');assert.equal(u.category,'UNKNOWN');assert.ok(u.fallback);assert.equal(u.roughness,FINISH_CATEGORIES.VARNISH_SATIN.roughness);
const none=normalizeFinish(null);assert.ok(none.fallback);assert.equal(none.confidence,'low');
// accents / case robust; non-sheen tokens recorded, not used
assert.equal(c('VERNI','satine').category,'VARNISH_SATIN');
assert.deepEqual(c('verni','Brossé, Mat, Vieilli').surfaceTokens,['brosse','vieilli']);
// bounds and ordering (gloss < satin < matte), dielectric F0
for(const [k,v] of Object.entries(FINISH_CATEGORIES)){assert.ok(v.roughness>=ROUGHNESS_BOUNDS[0]&&v.roughness<=ROUGHNESS_BOUNDS[1],k);assert.ok(v.specF0>=.03&&v.specF0<=.05,k);}
assert.ok(FINISH_CATEGORIES.VARNISH_GLOSS.roughness<FINISH_CATEGORIES.VARNISH_SATIN.roughness&&FINISH_CATEGORIES.VARNISH_SATIN.roughness<FINISH_CATEGORIES.VARNISH_MATTE.roughness);
console.log('material-finish checks: ok');
