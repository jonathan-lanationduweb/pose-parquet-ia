/** Placement Engine V1 — REAL import path in Chrome: upload -> /v1/analyze-room -> FloorPlacement ->
 * SceneData -> renderer, then 5 parquet changes (no re-analysis, no recalibration).
 *   PPAI_PLAYWRIGHT_CORE=... PPAI_BASE=http://127.0.0.1:8011 node tools/placement-import.check.mjs
 * The server under test must run with PPAI_PLACEMENT_ENGINE_V1=1.
 */
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
const require = createRequire(import.meta.url);
const {chromium} = require(path.join(process.env.PPAI_PLAYWRIGHT_CORE, 'index.js'));
const base = process.env.PPAI_BASE || 'http://127.0.0.1:8011';
const out = 'review/placement-engine-v1/import-test';
fs.mkdirSync(out, {recursive: true});
const photos = (process.argv.slice(2).length ? process.argv.slice(2) : ['premibel-chambre', 'premibel-entree', 'bureau-vide']);
const rooms = Object.fromEntries(JSON.parse(fs.readFileSync('web/data/rooms.json', 'utf8')).scenes.map(s => [s.id, s.image]));
const viewports = {desktop: {viewport: {width: 1440, height: 900}}, mobile: {viewport: {width: 390, height: 844}, deviceScaleFactor: 2, isMobile: true, hasTouch: true}};
const PRODUCTS = ['CHENF39031', 'CHENF36014', 'CHENF36015', 'CHEN39225', 'POINF36005'];
const browser = await chromium.launch({channel: 'chrome', headless: true, args: ['--use-angle=d3d11', '--enable-gpu']});
const results = {};
try {
  for (const id of photos) for (const [vpName, vp] of Object.entries(viewports)) {
    const ctx = await browser.newContext(vp), page = await ctx.newPage();
    page.setDefaultTimeout(240000);
    const errors = [], analyses = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errors.push(m.text()); });
    page.on('request', r => { if (/\/v1\/analyze-room/.test(r.url())) analyses.push({url: r.url().replace(base, ''), method: r.method(), t: Date.now()}); });
    await page.goto(`${base}/tools/product-concept.html?dev=1&prefetch=0`, {waitUntil: 'domcontentloaded'});
    await page.waitForFunction(() => window.__concept?.adapter?.connecte);
    const t0 = Date.now();
    await page.setInputFiles('#file', path.resolve('web/assets/images', rooms[id]));
    await page.waitForFunction(() => window.__concept.state.source === 'uploaded' && window.__concept.state.uploaded);
    const photoVisible = Date.now() - t0;
    const done = await page.waitForFunction(() => { const ps = window.__concept.state.photoScene; return ps && (ps.posee || ['invalid', 'no_floor', 'needs_manual_adjustment'].includes(ps.status)) && ps.qualityPassStatus !== 'pending' ? true : null; }, null, {polling: 250}).then(() => true).catch(() => false);
    const scenePosed = Date.now() - t0;
    await page.waitForTimeout(1500);
    const before = await page.evaluate(() => {
      const c = window.__concept, ps = c.state.photoScene || {}, a = c.adapter, fp = ps.raw?.floorPlacement;
      return {status: ps.status, posee: !!ps.posee, firstRenderMs: ps.firstRenderMs, sceneBuildMs: ps.sceneBuildMs,
        validation: ps.geometryValidation ? {status: ps.geometryValidation.status, decision: ps.geometryValidation.decision, reasons: ps.geometryValidation.reasons} : null,
        placement: fp ? {status: fp.status, source: fp.source, perspective: fp.perspectiveConfidence, scale: fp.scaleConfidence, cameraPhysical: fp.cameraPhysicalConfidence, decision: fp.diagnostics?.decision, solveMs: fp.diagnostics?.timingsMs?.total} : null,
        preparations: a.renderQualityDiagnostics?.().presentation?.preparations ?? null,
        timings: ps.provenance?.timingsMs ? Object.fromEntries(Object.entries(ps.provenance.timingsMs).filter(([k]) => /placement|camera|Floor|Layout|foreground|segmentation/i.test(k))) : null};
    });
    await page.screenshot({path: `${out}/${id}-${vpName}-first.png`});
    const analysesBefore = analyses.length, switches = [];
    for (const pid of PRODUCTS) {
      const t = Date.now();
      const ok = await page.evaluate(async pid => { const c = window.__concept; c.state.productId = pid; await c.applyFloor(); return !!c.state.applied?.key; }, pid).catch(e => String(e));
      await page.waitForTimeout(300);
      switches.push({pid, ms: Date.now() - t, ok});
    }
    const after = await page.evaluate(() => ({preparations: window.__concept.adapter.renderQualityDiagnostics?.().presentation?.preparations ?? null}));
    await page.screenshot({path: `${out}/${id}-${vpName}-after-switches.png`});
    results[`${id}/${vpName}`] = {done, photoVisibleMs: photoVisible, scenePosedMs: scenePosed, ...before,
      analyzeRequests: analysesBefore, analyzeRequestsAfterSwitches: analyses.length - analysesBefore,
      preparationsAfterSwitches: after.preparations, switches, errors: errors.slice(0, 5)};
    console.log(id, vpName, JSON.stringify({posee: before.posee, status: before.status, placement: before.placement?.status, src: before.placement?.source,
      photoVisibleMs: photoVisible, scenePosedMs: scenePosed, analyses: analysesBefore, newAnalyses: analyses.length - analysesBefore,
      prep: [before.preparations, after.preparations], errors: errors.length}));
    await ctx.close();
  }
} finally { await browser.close(); }
fs.writeFileSync(`${out}/results.json`, JSON.stringify(results, null, 1));
