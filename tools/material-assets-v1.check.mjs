/** Material Assets V1 front checks (Node, no browser):  node tools/material-assets-v1.check.mjs */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {parseMaterialAssetsIndex, resolveMaterialAsset, materialAssetKey, albedoInUse, screenPixelsPerMeter,
  loadMaterialAssetsIndex, LOW_QUALITY_FLAG} from '../web/scene/material-assets.js';

const raw = JSON.parse(fs.readFileSync('web/data/material-assets-v1/runtime.json', 'utf8'));
const idx = parseMaterialAssetsIndex(raw);
assert.equal(Object.keys(idx.assets).length, 428);
// manifest parsing: bad version / bad entries never trusted
assert.deepEqual(parseMaterialAssetsIndex({version: 'x', assets: {}}).assets, {});
assert.equal(parseMaterialAssetsIndex({version: raw.version, assets: {Z: {k: 'HD', a: 'LOW', d: 'LOW', h: 'x'}}}).assets.Z, undefined);
// own atlas vs fallback
const own = resolveMaterialAsset(idx, 'CHENF36014');
assert.equal(own.sourceKind, 'DERIVED_COLOR_ATLAS'); assert.equal(own.fallback, false); assert.equal(own.microNormalScale, .5);
assert.ok(own.albedo.trueDetailWidth < own.albedo.fileWidth, 'true detail is not file resolution');
const fb = resolveMaterialAsset(idx, 'CHENF39031');
assert.equal(fb.fallback, true); assert.ok(fb.flags.includes(LOW_QUALITY_FLAG)); assert.equal(fb.microNormalScale, 1);
const none = resolveMaterialAsset(idx, 'NOPE'); assert.equal(none.sourceKind, 'NO_USABLE_ASSET'); assert.equal(none.fallback, true);
assert.equal(resolveMaterialAsset(null, 'CHENF36014').fallback, true, 'index not loaded -> fallback, no crash');
// cache key: same product same hash -> same key; changed hash -> invalidated
assert.equal(materialAssetKey(own), materialAssetKey(resolveMaterialAsset(idx, 'CHENF36014')));
assert.notEqual(materialAssetKey(own), materialAssetKey({...own, hash: 'other'}));
// albedo actually drawn: attenuation only when the own atlas is really in use
assert.deepEqual(albedoInUse(own, {atlas: {url: 'http://h/web/assets/products/premibel/materials/CHENF36014.atlas.webp?v=1'}}), {albedo: 'own-atlas', microNormalScale: .5});
assert.equal(albedoInUse(own, {id: 'chene-caramel'}).warning, 'OWN_ATLAS_NOT_LOADED');
assert.equal(albedoInUse(own, {id: 'chene-caramel'}).microNormalScale, 1, 'procedural fallback keeps its micro');
assert.equal(albedoInUse(fb, {id: 'chene-naturel'}).microNormalScale, 1);
assert.equal(albedoInUse(null, {}).microNormalScale, 1, 'flag off -> unchanged');
// screen px per metre from a homography (identity scaled: 100 px = 1 m)
assert.ok(Math.abs(screenPixelsPerMeter([.01, 0, 0, 0, .01, 0, 0, 0, 1], 10, 10) - 100) < 1e-6);
// one fetch per URL; failure = empty index
let calls = 0; const f = () => { calls++; return Promise.reject(new Error('offline')); };
const a = await loadMaterialAssetsIndex('mem://x', f), b = await loadMaterialAssetsIndex('mem://x', f);
assert.equal(calls, 1); assert.deepEqual(a.assets, {}); assert.equal(a, b);
console.log('material-assets-v1 checks: ok');
