/** Material Data Acquisition V1 front checks (Node):  node tools/material-acquisition-v1.check.mjs */
import assert from 'node:assert/strict';
import {acquiredIndexPath, acquiredEntries, parseMaterialAssetsIndex, resolveMaterialAsset, albedoInUse} from '../web/scene/material-assets.js';

// feature flag: acquired materials are loaded ONLY with ?materialassets=1, and (Security 02) only with ?dev=1 on a loopback host
const L = (search, hostname = '127.0.0.1') => ({hostname, search});
assert.equal(acquiredIndexPath(L('')), null);
assert.equal(acquiredIndexPath(L('?dev=1')), null);
assert.equal(acquiredIndexPath(L('?dev=1&materialassets=off')), null);
assert.equal(acquiredIndexPath(L('?dev=1&materialassets=1')), 'data/material-acquisition-v1/index.json');
assert.equal(acquiredIndexPath(L('?materialassets=1')), null, 'diagnostic: needs dev=1');
assert.equal(acquiredIndexPath(L('?dev=1&materialassets=1', 'pose-parquet.com')), null, 'diagnostic: ignored on a public host');
assert.equal(acquiredIndexPath(), null, 'no location (Node): off');
assert.equal(acquiredIndexPath(L('?materialassets=1&dev=1&acquisitionindex=assets/products/premibel/controlled-dryrun/data/index.json')),
  'assets/products/premibel/controlled-dryrun/data/index.json');
assert.equal(acquiredIndexPath(L('?materialassets=1&dev=1&acquisitionindex=../../secret.json')), 'data/material-acquisition-v1/index.json');
// only VALIDATED entries of the right contract become materials
const index = {contract: 'material-data-acquisition/1', products: {
  A: {status: 'VALIDATED', definition: 'data/material-acquisition-v1/A.json', sourceType: 'CONTROLLED_PHOTO', widthMm: 190, lengthMm: 1900},
  B: {status: 'DRAFT', definition: 'data/material-acquisition-v1/B.json'},
  C: {status: 'VALIDATED', definition: 'x.json', sourceType: 'LEGACY_PRODUCT_PHOTO'}}};
const e = acquiredEntries(index);
assert.deepEqual(e.map(([id]) => id), ['A', 'C']);
assert.equal(e[0][1].materialFidelity, 'controlled');
assert.equal(e[1][1].materialFidelity, 'legacy-acquired');
assert.deepEqual(acquiredEntries({contract: 'other', products: index.products}), []);
assert.deepEqual(acquiredEntries(null), [], 'no index -> previous materials only');
// the manifest accepts the new kind and the renderer knows when the acquired atlas is really drawn
const idx = parseMaterialAssetsIndex({version: 'material-assets-v1', assets: {A: {h: 'h1', k: 'CONTROLLED_PRODUCT_TEXTURE', a: 'HIGH', d: 'HIGH', m: 1, f: false,
  u: 'assets/products/premibel/controlled/A/atlas.webp', fw: 1900, fh: 1140, tw: 1900, th: 1140, p: 1, bw: 190, s: 'abc'}}});
const a = resolveMaterialAsset(idx, 'A');
assert.equal(a.sourceKind, 'CONTROLLED_PRODUCT_TEXTURE'); assert.equal(a.fallback, false); assert.deepEqual(a.flags, []);
assert.deepEqual(albedoInUse(a, {atlas: {url: 'http://h/web/assets/products/premibel/controlled/A/atlas.webp?v=1'}}), {albedo: 'own-atlas', microNormalScale: 1});
assert.equal(albedoInUse(a, {atlas: {url: 'http://h/web/assets/products/premibel/materials/A.atlas.webp'}}).warning, 'OWN_ATLAS_NOT_LOADED');
console.log('material-acquisition-v1 checks: ok');
