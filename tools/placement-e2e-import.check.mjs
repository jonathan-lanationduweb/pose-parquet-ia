/** Placement E2E Consistency V1 — REAL import path: upload -> /v1/analyze-room -> SceneData -> schema ->
 * adapter -> renderer, then 5 parquet changes. Checks canonical hash == rendered hash == shader hash,
 * 0 re-analysis, 0 browser re-calibration (/v1/placement-constraints), 0 H change.
 *   PPAI_PLAYWRIGHT_CORE=... PPAI_BASE=http://127.0.0.1:8011 node tools/placement-e2e-import.check.mjs [scene ...]
 * The server must run with PPAI_PLACEMENT_ENGINE_V1=1.
 */
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)(path.join(process.env.PPAI_PLAYWRIGHT_CORE, 'index.js'));
const base = process.env.PPAI_BASE || 'http://127.0.0.1:8011';
const out = `${process.env.PPAI_PLACEMENT_REVIEW_DIR || 'review/placement-e2e-consistency-v1'}/import-test`;
fs.mkdirSync(out, { recursive: true });
const ids = process.argv.slice(2).length ? process.argv.slice(2) : ['premibel-chambre', 'salle-a-manger-meublee', 'appartement-ancien', 'piece-arcades', 'bureau-vide'];
const rooms = Object.fromEntries(JSON.parse(fs.readFileSync('web/data/rooms.json', 'utf8')).scenes.map((s) => [s.id, s.image]));
const viewports = { desktop: { viewport: { width: 1440, height: 900 } }, mobile: { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true } };
const PRODUCTS = ['CHENF39031', 'CHENF36014', 'CHENF36015', 'CHEN39225', 'POINF36005'];
const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--use-angle=d3d11', '--enable-gpu'] });
const results = {};
try {
  for (const id of ids) for (const [vpName, vp] of Object.entries(viewports)) {
    const ctx = await browser.newContext(vp), page = await ctx.newPage();
    page.setDefaultTimeout(240000);
    const errors = [], analyses = [], constraints = [];
    page.on('pageerror', (e) => errors.push(e.message));
    page.on('request', (r) => { if (/\/v1\/analyze-room/.test(r.url())) analyses.push(r.url()); if (/placement-constraints/.test(r.url())) constraints.push(r.url()); });
    await page.goto(`${base}/tools/product-concept.html?dev=1&prefetch=0`, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => window.__concept?.adapter?.connecte);
    const t0 = Date.now();
    await page.setInputFiles('#file', path.resolve('web/assets/images', rooms[id]));
    await page.waitForFunction(() => { const ps = window.__concept.state.photoScene; return ps && (ps.posee || ['invalid', 'no_floor', 'needs_manual_adjustment'].includes(ps.status)) && ps.qualityPassStatus !== 'pending' ? true : null; }, null, { polling: 250 }).catch(() => null);
    const posedMs = Date.now() - t0;
    await page.waitForTimeout(1500);
    const probe = () => page.evaluate(async () => {
      const C = await import('/web/scene/placement-canonical.js'), a = window.__concept.adapter, snap = a.diagnosticSnapshot();
      if (!snap) return null;
      const s = snap.scene, z = s.floorZones[0], W = s.image.width, H = s.image.height;
      return { canonical: C.placementHash(C.canonicalFloorPlacement(s)), rendered: C.placementHash(C.renderedFloorPlacement(z, W, H)),
        shader: a.renderQualityDiagnostics?.()?.presentation?.rendererPlacementHash ?? null, gate: s.placementGate || null,
        decision: s.geometryValidation?.decision, fp: s.floorPlacement ? { status: s.floorPlacement.status, source: s.floorPlacement.source, selectedPath: s.floorPlacement.selectedPath } : null,
        preparations: a.renderQualityDiagnostics?.()?.presentation?.preparations ?? null };
    });
    const before = await probe();
    const nAnalyses = analyses.length, switches = [];
    for (const pid of PRODUCTS) {
      const t = Date.now();
      const ok = await page.evaluate(async (pid) => { const c = window.__concept; c.state.productId = pid; await c.applyFloor(); return !!c.state.applied?.key; }, pid).catch((e) => String(e));
      await page.waitForTimeout(300);
      switches.push({ pid, ms: Date.now() - t, ok });
    }
    const after = await probe();
    await page.screenshot({ path: `${out}/${id}-${vpName}.png` });
    results[`${id}/${vpName}`] = { posedMs, before, after, analyses: nAnalyses, analysesAfterSwitches: analyses.length - nAnalyses, placementConstraintRequests: constraints.length, switches, errors: errors.slice(0, 5) };
    console.log(id, vpName, JSON.stringify({ path: before?.fp?.selectedPath, hashes: [before?.canonical, before?.rendered, before?.shader, after?.rendered, after?.shader], e2e: before?.gate?.e2e, decision: before?.decision, newAnalyses: analyses.length - nAnalyses, constraints: constraints.length, posedMs, errors: errors.length }));
    await ctx.close();
  }
} finally { await browser.close(); }
fs.writeFileSync(`${out}/results.json`, JSON.stringify(results, null, 1));
