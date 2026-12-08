/** Occlusion Halo V1 — real browser renders of the edge policies on ONE frozen scene per photo.
 * Variants (same seed, same scene JSON): A=s0f0 (Conservative), B=s0f1 (Fine), C=s0f0h1 (Conservative + halo),
 * D=s0f1h1 (Fine + halo). --flag-off-check: 'baseline' = JS saved before this lot vs current code, flag OFF.
 *   PPAI_PLAYWRIGHT_CORE=<playwright-core> PPAI_BASE=http://127.0.0.1:8011 node tools/occlusion-halo-v1.capture.mjs [--mobile] [--flag-off-check] [--others] [scene ...]
 * Derived from tools/seed-recovery-v1.capture.mjs. Writes review/occlusion-halo-v1/captures[-mobile|-flagoff]/.
 */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {createRequire} from 'node:module';
const {chromium} = createRequire(import.meta.url)(path.join(process.env.PPAI_PLAYWRIGHT_CORE, 'index.js'));
const base = process.env.PPAI_BASE || 'http://127.0.0.1:8011';
const args = process.argv.slice(2), mobile = args.includes('--mobile'), baselineCheck = args.includes('--flag-off-check');
const OUT = (process.env.PPAI_CAPTURE_OUT || 'review/occlusion-halo-v1/captures') + (mobile ? '-mobile' : '') + (baselineCheck ? '-flagoff' : '');
const IMPORT_DIR = process.env.PPAI_IMPORT_SCENES || 'review/foreground-evidence-v1/scenes/on';
const others = args.includes('--others'), OTHERS_DIR = 'review/occlusion-halo-v1/scenes';
const allScenes = args.includes('--all-demo');
const rooms = Object.fromEntries(JSON.parse(fs.readFileSync('web/data/rooms.json', 'utf8')).scenes.map(s => [s.id, s.image]));
const SCENES = ['petite-piece', 'salle-a-manger-meublee', 'premibel-chambre'];
const DEMO_ALL = Object.keys(rooms);
let cases = [];
const allImport = args.includes('--all-import');
if (allImport) for (const id of DEMO_ALL) { if (fs.existsSync(`${IMPORT_DIR}/${id}.json`) && !SCENES.includes(id)) cases.push({set: 'user-import', id}); }
else if (allScenes) for (const id of DEMO_ALL) cases.push({set: 'demo', id});
else if (others) for (const f of fs.readdirSync(OTHERS_DIR)) cases.push({set: 'others', id: f.replace(/\.json$/, '')});
else for (const id of SCENES) cases.push({set: 'user-import', id});
const only = args.filter(a => !a.startsWith('--'));
if (only.length) cases = cases.filter(c => only.includes(`${c.set}/${c.id}`) || only.includes(c.id));
const PRODUCTS = ['BTRPF39009', 'CHENF39031', 'CHENF36014', 'CHENF36015', 'CHEN39225', 'POINF36005'];
const vp = mobile ? {viewport: {width: 390, height: 844}, deviceScaleFactor: 2, isMobile: true, hasTouch: true} : {viewport: {width: 1440, height: 900}};
const browser = await chromium.launch({channel: 'chrome', headless: true, args: ['--use-angle=d3d11', '--enable-gpu']});
const rows = [];
try {
  // --flag-off-check: 'baseline' = JS files saved before this lot (review/fine-occlusion-v1/baseline-js), 'current' = new code, flag off.
  for (const c of cases) for (const variant of (baselineCheck ? ['baseline-f0', 's0f0', 'baseline-f1', 's0f1'] : others ? ['s0f1', 's0f1h1'] : ['s0f0', 's0f1', 's0f0h1', 's0f1h1'])) {
    const raw = JSON.parse(fs.readFileSync(c.set === 'others' ? `${OTHERS_DIR}/${c.id}.json` : `${IMPORT_DIR}/${c.id}.json`, 'utf8'));
    const photo = c.set === 'others' ? path.join('web/assets/images', `${c.id}.jpg`) : path.join('web/assets/images', rooms[c.id]);
    const ctx = await browser.newContext(vp), page = await ctx.newPage();
    page.setDefaultTimeout(240000);
    const errors = [], analyses = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('request', r => { if (/\/v1\/analyze-room/.test(r.url())) analyses.push(r.url()); });
    if (variant.startsWith('baseline')) for (const f of ['mask.js', 'conservative-occlusion.js', 'fine-occlusion.js', 'schema.js']) await page.route(`**/web/scene/${f}*`, r => r.fulfill({contentType: 'text/javascript', body: fs.readFileSync(`review/occlusion-halo-v1/baseline-js/${f}`)}));
    await page.route('**/fine-occlusion-source/**', r => r.fulfill({contentType: 'image/jpeg', body: fs.readFileSync(photo)}));
    const bl = variant.startsWith('baseline'), sr = 0, fo = bl ? (variant.endsWith('f1') ? 1 : 0) : (variant[3] === '1' ? 1 : 0), ha = variant[5] === '1' ? 1 : 0;
    await page.goto(`${base}/tools/product-concept.html?dev=1&prefetch=0&seedrecovery=${sr}&fineocclusion=${fo}${bl ? '' : `&occlusionhalo=${ha}`}`, {waitUntil: 'domcontentloaded'});
    await page.waitForFunction(() => window.__concept?.adapter?.connecte);
    const result = await page.evaluate(async ({raw, url, products}) => {
      const c = window.__concept, a = c.adapter, t0 = performance.now();
      if (!await a.openPhotoScene(raw, url)) throw Error('refused: ' + a.refusScene);
      if (!a.placementResolved) a.confirmPlacement({});
      const profile = id => c.PREMIBEL_DEMO_PRODUCTS.find(p => p.id === id).renderProfile;
      const canvas = await a.applyProfile(profile(products[0]), 0);
      if (!canvas) throw Error('no render');
      const firstMs = performance.now() - t0;
      const snap = a.diagnosticSnapshot(), m = snap.masks, w = canvas.width, h = canvas.height;
      const png = cv => cv.toDataURL('image/png').split(',')[1];
      const gray = (arr) => { const cv = document.createElement('canvas'); cv.width = w; cv.height = h; const g = cv.getContext('2d'), im = g.createImageData(w, h); for (let i = 0; i < w * h; i++) { const v = arr ? arr[i] : 0; im.data[4 * i] = im.data[4 * i + 1] = im.data[4 * i + 2] = v; im.data[4 * i + 3] = 255; } g.putImageData(im, 0, 0); return png(cv); };
      const hash = async (arr) => { if (!arr) return null; const d = await crypto.subtle.digest('SHA-256', arr instanceof Uint8ClampedArray || arr instanceof Uint8Array ? arr : new Uint8Array(arr.buffer)); return [...new Uint8Array(d)].slice(0, 8).map(b => b.toString(16).padStart(2, '0')).join(''); };
      const geometry = JSON.stringify({camera: snap.scene.camera, zones: snap.scene.floorZones.map(z => z.plane.projection?.metric || z.plane.projection)});
      const comp = m.compositeSource;
      const fine = m.fineOcclusion, rec = m.seedRecovery, haloInfo = m.occlusionHalo || null;
      const images = {final: png(canvas), photo: png(snap.photo), occlusion: gray(m.occlusion), coverage: gray(m.coverage), confirmed: gray(m.confirmedOccluderMask), lightingOcclusion: gray(m.lightingOcclusion)};
      if (fine) Object.assign(images, {seed: gray(fine.seed), trimap: gray(fine.trimap), thickness: gray(fine.thickness.map(v => Math.min(255, v * 10))), fgAffinity: gray(fine.fgAffinity), floorAffinity: gray(fine.floorAffinity)});
      if (rec) Object.assign(images, {baseSeed: gray(rec.baseSeed), added: gray(rec.added), rejected: gray(rec.rejected)});
      if (comp && comp.data) { const cv = document.createElement('canvas'); cv.width = w; cv.height = h; cv.getContext('2d').putImageData(comp, 0, 0); images.plate = png(cv); }
      const before = {occ: await hash(m.occlusion), light: await hash(m.lightingOcclusion), eff: await hash(m.effectiveCoverage), builds: m.occlusionSafety?.builds};
      const switches = [];
      for (const id of products.slice(1)) { const s = performance.now(); const cv = await a.applyProfile(profile(id), 0); switches.push({id, ms: Math.round(performance.now() - s), ok: Boolean(cv)}); }
      const after = {occ: await hash(m.occlusion), builds: a.diagnosticSnapshot().masks.occlusionSafety?.builds, geometry: JSON.stringify({camera: a.diagnosticSnapshot().scene.camera, zones: a.diagnosticSnapshot().scene.floorZones.map(z => z.plane.projection?.metric || z.plane.projection)}) === geometry};
      return {images, halo: haloInfo ? {policy: haloInfo.policy, mode: haloInfo.mode, stats: {...haloInfo.stats, policy: undefined}} : null, recovery: rec ? {endpoints: rec.endpoints, stats: rec.stats} : null, seedHash: await hash(m.confirmedOccluderMask), size: {w, h}, source: {w: snap.scene.image.width, h: snap.scene.image.height}, geometryHash: await hash(new TextEncoder().encode(geometry)), before, after, switches, firstMs: Math.round(firstMs), mode: m.occlusionMode, stats: m.occlusionSafety, components: fine?.components || null, quality: a.renderQualityDiagnostics?.()?.presentation || null};
    }, {raw, url: `${base}/fine-occlusion-source/${c.id}.jpg`, products: PRODUCTS});
    const dest = path.join(OUT, c.set, c.id);
    fs.mkdirSync(dest, {recursive: true});
    for (const [k, v] of Object.entries(result.images)) fs.writeFileSync(path.join(dest, `${variant}-${k}.png`), Buffer.from(v, 'base64'));
    delete result.images;
    if (result.recovery) fs.writeFileSync(path.join(dest, `${variant}-recovery.json`), JSON.stringify(result.recovery));
    if (result.recovery) result.recoveryStats = result.recovery.stats;
    delete result.recovery;
    if (result.components) { fs.writeFileSync(path.join(dest, `${variant}-components.json`), JSON.stringify(result.components)); result.componentCount = result.components.length; delete result.components; }
    const row = {set: c.set, scene: c.id, variant, ...result, errors, analyzeRequests: analyses.length, sceneSha: crypto.createHash('sha256').update(JSON.stringify(raw)).digest('hex').slice(0, 16)};
    rows.push(row);
    console.log(c.set, c.id, variant, row.mode, `${row.size.w}x${row.size.h}`, 'geom', row.geometryHash, 'occ', row.before.occ, '->', row.after.occ, 'builds', row.before.builds, row.after.builds, 'first', row.firstMs, 'ms', JSON.stringify(row.switches.map(s => s.ms)), 'err', errors.length);
    await ctx.close();
  }
} finally { await browser.close(); }
fs.mkdirSync(OUT, {recursive: true});
const prevFile = path.join(OUT, 'captures.json');
const prev = fs.existsSync(prevFile) ? JSON.parse(fs.readFileSync(prevFile, 'utf8')) : [];
const key = r => `${r.set}/${r.scene}/${r.variant}`, done = new Set(rows.map(key));
fs.writeFileSync(prevFile, JSON.stringify([...prev.filter(r => !done.has(key(r))), ...rows], null, 1));
