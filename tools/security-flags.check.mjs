/** Security 02 — diagnostic URL parameters: node tools/security-flags.check.mjs
 *
 * Rule (web/scene/dev-flags.js): a diagnostic query parameter changes behaviour ONLY with `?dev=1` on a
 * loopback host. On any other host it reads as absent, in BOTH directions (a `=0`/`=off` kill switch is
 * ignored too): the server flags stamped into SceneData stay the only source of truth.
 * Must FAIL on the Security 01 tree and PASS once Security 02 is applied.
 */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { LOOPBACK_HOSTS, devDiagnosticsAllowed } from '../web/scene/dev-flags.js';
import { fineOcclusionEnabled, occlusionHaloEnabled, seedDecontaminationEnabled } from '../web/scene/fine-occlusion.js';
import { seedRecoveryEnabled } from '../web/scene/seed-recovery.js';
import { realismDisabled, materialResponseConfig } from '../web/scene/projective-v2-adapter.js';
import { acquiredIndexPath } from '../web/scene/material-assets.js';
import { textureResolution } from '../web/scene/material.js';
import { calibratePhoto } from '../web/scene/auto-calibration.js';
import { normalizeScene } from '../web/scene/schema.js';

let checks = 0;
const ok = (cond, msg) => { assert.ok(cond, msg); checks++; };
const eq = (a, b, msg) => { assert.deepEqual(a, b, msg); checks++; };
const at = (hostname, search) => { globalThis.location = { hostname, search, origin: `http://${hostname}`, href: `http://${hostname}/tools/product-concept.html${search}` }; };
const REMOTE = ['pose-parquet.com', 'abc-def.trycloudflare.com', '192.168.1.20', 'localhost.evil.example', '127.0.0.1.nip.io', '127.0.0.2', 'evil.localhost'];
const LOCAL = ['localhost', '127.0.0.1', '[::1]'];
const OFF = {}, ON = { occlusionPolicy: 'fine-v1', occlusionHaloPolicy: 'v1', seedDecontaminationPolicy: 'v1', seedRecoveryPolicy: 'v1' };
const FORCE_ON = 'fineocclusion=1&occlusionhalo=1&seeddecon=1&seedrecovery=1&realism=off&material=v1&materialassets=1&acquisitionindex=x/y.json&textureSize=512&calibration=v1&renderer=legacy&placement=previous&canonicalplacement=0&presentation=legacy&perf=1';
const FORCE_OFF = 'fineocclusion=0&occlusionhalo=0&seeddecon=0&seedrecovery=0&material=off&materialassets=off&productfinish=off&separation=off';
const MR_MARKER = { light: { materialResponseV1: { bricks: ['spec', 'micro'], finish: 'satin', productFinish: true, materialAssets: true } } };
const withWindow = (fn) => { globalThis.window = globalThis; try { return fn(); } finally { delete globalThis.window; } };
const canonicalScene = () => ({ floorZones: [{ plane: { canonicalH: [1, 0, 0, 0, 1, 0, 0, 0, 1], projection: 'P' } }], placementQuality: { q: 1 }, camera: {} });
const demoScene = JSON.parse(fs.readFileSync(new URL('../web/data/scenes/bureau-vide.json', import.meta.url)));
const projections = () => JSON.stringify(normalizeScene(structuredClone(demoScene)).floorZones.map((z) => z.plane.projection));
delete globalThis.location;
const baselineProjection = projections();
const baselineMR = (() => { at('pose-parquet.com', ''); return materialResponseConfig(MR_MARKER); })();

// 1. Public / LAN / tunnel / look-alike hosts: every diagnostic parameter is absent, with or without dev=1.
for (const h of REMOTE) for (const dev of ['', 'dev=1&']) {
  const tag = `${h} ?${dev}`;
  at(h, `?${dev}${FORCE_ON}`);
  eq(devDiagnosticsAllowed(), false, `${tag} gate`);
  eq([fineOcclusionEnabled(OFF), occlusionHaloEnabled(OFF), seedDecontaminationEnabled(OFF), seedRecoveryEnabled(OFF)], [false, false, false, false], `${tag}: =1 overrides ignored`);
  eq(realismDisabled(), false, `${tag}: realism=off ignored`);
  eq(materialResponseConfig({ light: {} }), null, `${tag}: material=v1 ignored`);
  eq(acquiredIndexPath(), null, `${tag}: materialassets=1 ignored`);
  eq(withWindow(() => textureResolution({})), 1280, `${tag}: textureSize ignored`);
  ok((await calibratePhoto(canonicalScene(), null)) !== null, `${tag}: calibration=v1 ignored`);
  eq(projections(), baselineProjection, `${tag}: renderer=legacy / placement=previous ignored`);
  at(h, `?${dev}${FORCE_OFF}`);
  eq([fineOcclusionEnabled(ON), occlusionHaloEnabled(ON), seedDecontaminationEnabled(ON), seedRecoveryEnabled(ON)], [true, true, true, true], `${tag}: =0 kill switches ignored`);
  eq(materialResponseConfig(MR_MARKER), baselineMR, `${tag}: material/productfinish/materialassets/separation=off ignored`);
}

// 2. Loopback + dev=1: every diagnostic still works, both directions (DEV non-regression).
for (const h of LOCAL) {
  at(h, `?dev=1&${FORCE_ON}`);
  eq(devDiagnosticsAllowed(), true, `${h} gate`);
  eq([fineOcclusionEnabled(OFF), occlusionHaloEnabled(OFF), seedDecontaminationEnabled(OFF), seedRecoveryEnabled(OFF)], [true, true, true, true], `${h}: =1 overrides`);
  eq(realismDisabled(), true, `${h}: realism=off`);
  ok(materialResponseConfig({ light: {} }) !== null, `${h}: material=v1`);
  eq(acquiredIndexPath(), 'x/y.json', `${h}: materialassets=1 + acquisitionindex`);
  eq(withWindow(() => textureResolution({})), 512, `${h}: textureSize`);
  eq(await calibratePhoto(canonicalScene(), null), null, `${h}: calibration=v1`);
  ok(projections() !== baselineProjection, `${h}: renderer=legacy`);
  at(h, `?dev=1&${FORCE_OFF}`);
  eq([fineOcclusionEnabled(ON), occlusionHaloEnabled(ON), seedDecontaminationEnabled(ON), seedRecoveryEnabled(ON)], [false, false, false, false], `${h}: =0 kill switches`);
  eq(materialResponseConfig(MR_MARKER), null, `${h}: material=off`);
  // Loopback WITHOUT dev=1: same as public.
  at(h, `?${FORCE_ON}`);
  eq([fineOcclusionEnabled(OFF), realismDisabled(), acquiredIndexPath()], [false, false, null], `${h} without dev=1`);
}
at('127.0.0.1', '?dev=1&materialassets=1&acquisitionindex=../../secret.json');
eq(acquiredIndexPath(), 'data/material-acquisition-v1/index.json', 'acquisitionindex path filter kept');
delete globalThis.location;
eq([fineOcclusionEnabled(ON), fineOcclusionEnabled(OFF), realismDisabled(), acquiredIndexPath()], [true, false, false, null], 'no location (Node): server flags only');

// 3. perf.js is evaluated at import: one fresh module instance per host.
globalThis.window = globalThis;
for (const [h, search, expected] of [['pose-parquet.com', '?dev=1&perf=1', false], ['pose-parquet.com', '?perf=1', false], ['127.0.0.1', '?perf=1', false], ['127.0.0.1', '?dev=1&perf=1', true]]) {
  at(h, search);
  const { perfActif } = await import(`../web/utils/perf.js?${encodeURIComponent(h + search)}`);
  eq(perfActif, expected, `perf.js on ${h}${search}`);
}
delete globalThis.window;
delete globalThis.location;

// 4. Static scan: no page-query read outside the gate, except the product parameters listed here.
const root = new URL('../', import.meta.url);
const walk = (dir) => fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => e.isDirectory() ? walk(new URL(`${e.name}/`, dir)) : e.name.endsWith('.js') ? [new URL(e.name, dir)] : []);
const PAGE_QUERY = /location\.search|location\.hash|document\.URL|\.get\(\s*['"]dev['"]\s*\)/;
const ALLOWED = {
  'web/scene/dev-flags.js': /./,                                   // the gate itself
  'web/integration/embed.js': /new URLSearchParams\(location\.search\),config=retailerConfig\(location\.search,location\.origin\)/, // retailer / share deep links (product)
  'web/product/phone-upload.js': /^const token=location\.hash\.slice\(1\);/, // phone-transfer capability token (product)
  'web/scene/texture-worker.js': /^\s*\* `perf\.js` s'active sur `window\.location\.search`/, // comment
};
const offenders = [];
for (const file of walk(new URL('web/', root))) {
  const rel = file.pathname.slice(root.pathname.length);
  fs.readFileSync(file, 'utf8').split('\n').forEach((line, i) => {
    if (PAGE_QUERY.test(line) && !(ALLOWED[rel] && ALLOWED[rel].test(line))) offenders.push(`${rel}:${i + 1}: ${line.trim().slice(0, 140)}`);
  });
}
const html = fs.readFileSync(new URL('tools/product-concept.html', root), 'utf8');
const lines = html.split(/\r?\n/);
lines.forEach((line, i) => {
  if (!PAGE_QUERY.test(line)) return;
  const gated = /\bDEV\b/.test(line)                                  // DEV-gated (Security 01)
    || /^\s*&& new URLSearchParams\(window\.location\.search\)\.get\('dev'\) === '1';$/.test(line) // the DEV expression itself
    || /get\('engine'\)/.test(line);                                 // ENGINE_PARAM: read but unused (ENGINE_URL = null)
  if (!gated) offenders.push(`tools/product-concept.html:${i + 1}: ${line.trim().slice(0, 140)}`);
});
eq(offenders, [], `ungated page-query reads:\n  ${offenders.join('\n  ')}`);

// 5. The classic-script copies of the loopback rule are proven equal to dev-flags.js (no second logic).
const devIife = html.match(/const DEV = (\(\(\) => \{[\s\S]*?\}\)\(\));/)[1];
const listIn = (src) => JSON.parse(src.match(/\[('localhost'|'127\.0\.0\.1'|'\[::1\]')(, ?('localhost'|'127\.0\.0\.1'|'\[::1\]'))*\]/)[0].replace(/'/g, '"'));
eq([...listIn(devIife)].sort(), [...LOOPBACK_HOSTS].sort(), 'product-concept DEV list == LOOPBACK_HOSTS');
const widget = fs.readFileSync(new URL('web/integration/widget.js', root), 'utf8');
eq([...listIn(widget)].sort(), [...LOOPBACK_HOSTS].sort(), 'widget.js http-on-loopback list == LOOPBACK_HOSTS');
const HOSTS = [...REMOTE, ...LOCAL, 'LOCALHOST', 'LocalHost', '[0:0:0:0:0:0:0:1]', '::1', '', 'localhost.'];
for (const hostname of HOSTS) for (const search of ['', '?dev=1', '?dev=0&dev=1', '?dev=1&dev=0', '?DEV=1', '?dev=true', '?x=1&dev=1']) {
  const page = { hostname, search };
  eq(new Function('window', 'URLSearchParams', `return ${devIife};`)({ location: page }, URLSearchParams), devDiagnosticsAllowed(page), `DEV ${hostname}${search}`);
}
const prefetch = html.match(/const PRECHARGEMENT = (\(\(\) => \{[\s\S]*?\}\)\(\));/)[1];
const runPrefetch = (DEV, search) => new Function('DEV', 'window', 'URLSearchParams', `return ${prefetch};`)(DEV, { location: { search } }, URLSearchParams);
eq([runPrefetch(false, '?perf=1&prefetch=0'), runPrefetch(true, '?dev=1&prefetch=0'), runPrefetch(false, '')], [true, false, true], 'prefetch=0 only with DEV');

// 6. Photo / derived-image uploads never follow a redirect.
const src = (p) => fs.readFileSync(new URL(p, root), 'utf8');
assert.match(src('web/scene/auto-calibration.js'), /fetch\('\/v1\/placement-constraints',\{[^\n]*?redirect:'error'\}\)/, 'placement-constraints POST must not follow redirects'); checks++;
assert.match(src('web/product/phone-upload.js'), /fetch\(`\/v1\/photo-transfers\/\$\{token\}\/photo`,\{[^\n]*?redirect:'error'\}\)/, 'phone photo PUT must not follow redirects'); checks++;
assert.match(src('web/product/room-analysis-client.js'), /\/v1\/analyze-room`, \{[\s\S]*?redirect: 'error'/, 'analyze-room POST (Security 01) kept'); checks++;
assert.match(src('web/scene/floor-projection.js'), /^(?![\s\S]*'127\.0\.0\.1')/, 'floor-projection.js has no own loopback list'); checks++;

console.log(`security-flags checks: ok (${checks} assertions)`);
