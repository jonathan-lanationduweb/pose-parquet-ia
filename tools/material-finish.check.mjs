import assert from 'node:assert/strict';
import fs from 'node:fs';
import {createMaterial} from '../web/scene/material.js';
const base=JSON.parse(fs.readFileSync('web/data/parquets.json','utf8')).parquets[0];
const varnish=createMaterial({...base,finish:'verni'}),plural=createMaterial({...base,finish:'vernis'}),matte=createMaterial({...base,finish:'verni mat'});
assert.equal(varnish.surface.finishKind,'vernis');assert.equal(varnish.surface.clearcoat,plural.surface.clearcoat);assert.equal(matte.surface.finishKind,'mat');assert.ok(varnish.surface.clearcoat>matte.surface.clearcoat);
console.log('PASS French varnish labels and matte distinction');
