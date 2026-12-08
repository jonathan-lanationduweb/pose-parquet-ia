/** Placement E2E Consistency V1 — real renderer path in Chrome: canonical H vs H actually rendered.
 *   PPAI_PLAYWRIGHT_CORE=... PPAI_BASE=http://127.0.0.1:8011 node tools/placement-e2e.capture.mjs [--mobile] [--query=&x=1] [--label=L] <scene.json> ...
 * Stages recorded per scene: canonical (SceneData.floorPlacement), static (normalizeScene ->
 * installMetricProjection -> zoneTransform, no network), rendered (after the real renderer preparation,
 * including browser auto-calibration), after 5 product switches. Grid overlays are drawn from the
 * RENDERED transform (zoneTransform of the installed scene), never from the Python solver.
 */
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)(path.join(process.env.PPAI_PLAYWRIGHT_CORE, 'index.js'));
const base = process.env.PPAI_BASE || 'http://127.0.0.1:8011';
const args = process.argv.slice(2), mobile = args.includes('--mobile'), baseline = args.includes('--baseline');
const query = (args.find((a) => a.startsWith('--query=')) || '--query=').slice(8);
const label = (args.find((a) => a.startsWith('--label=')) || `--label=${mobile ? 'mobile' : 'desktop'}`).slice(8);
const files = args.filter((a) => !a.startsWith('--'));
const rooms = Object.fromEntries(JSON.parse(fs.readFileSync('web/data/rooms.json', 'utf8')).scenes.map((s) => [s.id, s.image]));
const OUT = `${process.env.PPAI_PLACEMENT_REVIEW_DIR || 'review/placement-e2e-consistency-v1'}/captures/${label}`;
const PRODUCTS = ['BTRPF39009', 'CHENF39031', 'CHENF36014', 'CHENF36015', 'CHEN39225', 'POINF36005'];
const vp = mobile ? { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } };
const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--use-angle=d3d11', '--enable-gpu'] });
const rows = [];
try {
  for (const file of files) {
    const raw = JSON.parse(fs.readFileSync(file, 'utf8'));
    const sid = path.basename(file, '.json'), set = path.basename(path.dirname(file));
    const photo = path.join('web/assets/images', rooms[sid]);
    const ctx = await browser.newContext(vp), page = await ctx.newPage();
    page.setDefaultTimeout(240000);
    const errors = [], requests = [];
    page.on('pageerror', (e) => errors.push(e.message));
    page.on('request', (r) => { if (/\/v1\/(analyze-room|placement-constraints)/.test(r.url())) requests.push(new URL(r.url()).pathname); });
    // --baseline: JS files saved before this lot (flag-off pixel identity)
    if (baseline) for (const f of ['floor-projection.js', 'geometry.js', 'auto-calibration.js', 'placement-state.js', 'projective-v2-adapter.js', 'schema.js']) await page.route(`**/web/scene/${f}*`, (r) => r.fulfill({ contentType: 'text/javascript', body: fs.readFileSync(`review/placement-e2e-consistency-v1/baseline-js/${f}`) }));
    await page.route('**/e2e-source/**', (r) => r.fulfill({ contentType: 'image/jpeg', body: fs.readFileSync(photo) }));
    await page.goto(`${base}/tools/product-concept.html?dev=1&prefetch=0${query}`, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => window.__concept?.adapter?.connecte);
    const result = await page.evaluate(async ({ raw, url, products }) => {
      const C = await import('/web/scene/placement-canonical.js'), S = await import('/web/scene/schema.js');
      const adapterHash = () => a.renderQualityDiagnostics?.()?.presentation?.rendererPlacementHash ?? null;
      const c = window.__concept, a = c.adapter, t0 = performance.now();
      const W = raw.image.width, Hh = raw.image.height;
      const canonical = C.canonicalFloorPlacement(raw);
      const staticScene = S.normalizeScene(structuredClone(raw));
      const stat = C.renderedFloorPlacement(staticScene.floorZones[0], W, Hh);
      if (!await a.openPhotoScene(raw, url)) return { refused: a.refusScene };
      let confirmError = null;
      // Product evidence must never manufacture user confirmation.
      if (!a.placementResolved) confirmError = 'placement not automatically resolved';
      const profile = (id) => c.PREMIBEL_DEMO_PRODUCTS.find((p) => p.id === id).renderProfile;
      const canvas = await a.applyProfile(profile(products[0]), 0).catch(() => null);
      const ms = performance.now() - t0;
      const snap = a.diagnosticSnapshot();
      if (!snap) return { refused: 'no renderer snapshot', confirmError };
      const zone = snap.scene.floorZones[0];
      const rendered = C.renderedFloorPlacement(zone, W, Hh);
      const pq = zone.plane.projection?.placementQuality || {};
      const cmp = (x, y) => (x && y ? C.compareH(x.H_floor_to_image, y.H_floor_to_image, W) : null);
      // grid from the RENDERED transform, at render raster size
      const w = canvas?.width || W, h = canvas?.height || Hh, cv = document.createElement('canvas'); cv.width = w; cv.height = h;
      const g = cv.getContext('2d'); g.drawImage(snap.photo, 0, 0, w, h);
      const drawGrid = (P, color) => { if (!P) return; const Hs = P.H_floor_to_image, sx = w / W, sy = h / Hh; g.strokeStyle = color; g.lineWidth = Math.max(1, w / 900);
        for (let k = -40; k <= 40; k++) for (const axis of [0, 1]) { g.beginPath(); let started = false;
          for (let t = -40; t <= 40; t += .25) { const [u, v] = axis ? [k * .5, t] : [t, k * .5]; const den = Hs[6] * u + Hs[7] * v + Hs[8]; if (den <= 1e-6) { started = false; continue; }
            const [x, y] = C.applyH(Hs, u, v); if (!Number.isFinite(x) || Math.abs(x) > 4 * W || Math.abs(y) > 4 * Hh) { started = false; continue; }
            if (!started) { g.moveTo(x * sx, y * sy); started = true; } else g.lineTo(x * sx, y * sy); }
          g.stroke(); } };
      const cov = snap.masks.coverage; const im = g.getImageData(0, 0, w, h); const base = new Uint8ClampedArray(im.data);
      drawGrid(rendered, 'rgba(255,40,40,0.9)');
      const grid = g.getImageData(0, 0, w, h); for (let i = 0; i < w * h; i++) if (!cov[i]) for (let k = 0; k < 3; k++) grid.data[4 * i + k] = base[4 * i + k]; g.putImageData(grid, 0, 0);
      const renderGrid = cv.toDataURL('image/png').split(',')[1];
      g.putImageData(new ImageData(base, w, h), 0, 0); drawGrid(canonical, 'rgba(40,220,255,0.9)');
      const cg = g.getImageData(0, 0, w, h); for (let i = 0; i < w * h; i++) if (!cov[i]) for (let k = 0; k < 3; k++) cg.data[4 * i + k] = base[4 * i + k]; g.putImageData(cg, 0, 0);
      const canonicalGrid = cv.toDataURL('image/png').split(',')[1];
      const final = canvas ? canvas.toDataURL('image/png').split(',')[1] : null;
      const before = C.placementHash(rendered), shaderBefore = adapterHash(), switches = [];
      for (const id of products.slice(1)) { const s = performance.now(); await a.applyProfile(profile(id), 0); switches.push(Math.round(performance.now() - s)); }
      const after = C.placementHash(C.renderedFloorPlacement(a.diagnosticSnapshot().scene.floorZones[0], W, Hh));
      // orientation changes act in floor UV: the H must not change
      await a.applyProfile(profile(products[0]), 37);
      const rotated = C.placementHash(C.renderedFloorPlacement(a.diagnosticSnapshot().scene.floorZones[0], W, Hh));
      return { ms: Math.round(ms), size: { w, h }, hashes: { canonical: C.placementHash(canonical), static: C.placementHash(stat), rendered: before, shader: shaderBefore, shaderAfterSwitches: adapterHash(), afterSwitches: after, afterUserRotation37: rotated },
        staticVsCanonical: cmp(canonical, stat), renderedVsCanonical: cmp(canonical, rendered), renderedVsStatic: cmp(stat, rendered),
        projection: { version: pq.version, selectedCandidate: pq.selectedCandidate, state: pq.state, reason: pq.reason, focal: zone.plane.projection?.cameraModel?.focalLength, direct: Boolean(zone.plane.canonicalH) },
        decision: snap.scene.geometryValidation?.decision, confirmError, rendered: Boolean(canvas), gate: snap.scene.placementGate || null, switches, images: { renderGrid, canonicalGrid, final } };
    }, { raw, url: `${base}/e2e-source/${sid}.jpg`, products: PRODUCTS });
    const dest = path.join(OUT, set, sid); fs.mkdirSync(dest, { recursive: true });
    for (const [k, v] of Object.entries(result.images || {})) if (v) fs.writeFileSync(path.join(dest, `${k}.png`), Buffer.from(v, 'base64'));
    delete result.images;
    const row = { set, scene: sid, ...result, errors, requests };
    rows.push(row);
    fs.mkdirSync(OUT, { recursive: true });
    const r = result.renderedVsCanonical;
    console.log(set, sid, 'hash', JSON.stringify(result.hashes), 'rendered-vs-canonical maxPx', r && r.maxReprojPx.toFixed(3), 'family', r && r.axisFamilyDiffDeg.toFixed(2), 'proj', JSON.stringify(result.projection), 'req', requests.join(','), 'err', errors.length);
    await ctx.close();
  }
} finally { await browser.close(); }
fs.mkdirSync(OUT, { recursive: true });
const prevFile = path.join(OUT, 'captures.json'), prev = fs.existsSync(prevFile) ? JSON.parse(fs.readFileSync(prevFile, 'utf8')) : [];
const key = (r) => `${r.set}/${r.scene}`, done = new Set(rows.map(key));
fs.writeFileSync(prevFile, JSON.stringify([...prev.filter((r) => !done.has(key(r))), ...rows], null, 1));
