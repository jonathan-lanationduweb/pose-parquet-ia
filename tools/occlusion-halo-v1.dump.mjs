/** Occlusion Halo V1 — dump the exact inputs of the edge policies (DEV only).
 *   PPAI_PLAYWRIGHT_CORE=<playwright-core> PPAI_BASE=http://127.0.0.1:8011 node tools/occlusion-halo-v1.dump.mjs [scene ...]
 * Opens each frozen Foreground Evidence V1 scene (flags from PPAI_DUMP_PARAMS; default recovery/fine OFF) in the
 * real page and writes review/occlusion-halo-v1/inputs/<scene>/{coarse,refined,rug,lowConfidence,coverage}.u8,
 * rgba.u8 and meta.json. The offline harness (tools/occlusion-halo-v1.offline.mjs) replays the
 * Conservative / Fine policies on exactly these arrays.
 */
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
const {chromium} = createRequire(import.meta.url)(path.join(process.env.PPAI_PLAYWRIGHT_CORE, 'index.js'));
const base = process.env.PPAI_BASE || 'http://127.0.0.1:8011';
const SCENES_DIR = process.env.PPAI_IMPORT_SCENES || 'review/foreground-evidence-v1/scenes/on';
const OUT = process.env.PPAI_DUMP_OUT || 'review/occlusion-halo-v1/inputs';
const rooms = Object.fromEntries(JSON.parse(fs.readFileSync('web/data/rooms.json', 'utf8')).scenes.map(s => [s.id, s.image]));
const ids = process.argv.slice(2).length ? process.argv.slice(2) : ['petite-piece', 'premibel-chambre', 'salle-a-manger-meublee'];
const browser = await chromium.launch({channel: 'chrome', headless: true, args: ['--use-angle=d3d11', '--enable-gpu']});
try {
  for (const id of ids) {
    const file = path.join(SCENES_DIR, `${id}.json`);
    if (!fs.existsSync(file)) { console.log('skip', id); continue; }
    const raw = JSON.parse(fs.readFileSync(file, 'utf8'));
    const photo = process.env.PPAI_PHOTO_DIR ? path.join(process.env.PPAI_PHOTO_DIR, `${id}.jpg`) : path.join('web/assets/images', rooms[id]);
    const ctx = await browser.newContext({viewport: {width: 1440, height: 900}}), page = await ctx.newPage();
    page.setDefaultTimeout(240000);
    await page.route('**/fine-occlusion-source/**', r => r.fulfill({contentType: 'image/jpeg', body: fs.readFileSync(photo)}));
    await page.goto(`${base}/tools/product-concept.html?dev=1&prefetch=0&${process.env.PPAI_DUMP_PARAMS || 'seedrecovery=0&fineocclusion=0&occlusionhalo=0'}`, {waitUntil: 'domcontentloaded'});
    await page.waitForFunction(() => window.__concept?.adapter?.connecte);
    const res = await page.evaluate(async ({raw, url}) => {
      const c = window.__concept, a = c.adapter;
      if (!await a.openPhotoScene(raw, url)) throw Error('refused: ' + a.refusScene);
      if (!a.placementResolved) a.confirmPlacement({});
      const canvas = await a.applyProfile(c.PREMIBEL_DEMO_PRODUCTS[0].renderProfile, 0);
      if (!canvas) throw Error('no render');
      const snap = a.diagnosticSnapshot(), m = snap.masks, inp = m.occlusionInputs;
      const b64 = (arr) => { if (!arr) return null; const u = arr instanceof Uint8Array ? arr : new Uint8Array(arr.buffer, arr.byteOffset, arr.byteLength); let s = ''; for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000)); return btoa(s); };
      return {w: canvas.width, h: canvas.height, sw: snap.scene.image.width, sh: snap.scene.image.height,
        arrays: {coarse: b64(inp.coarse), refined: b64(inp.refined), rug: b64(inp.rug), lowConfidence: b64(inp.lowConfidence), coverage: b64(m.coverage), rgba: b64(snap.photo.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data), occlusion: b64(m.occlusion), confirmed: b64(m.confirmedOccluderMask), recovered: b64(inp.recovered), seedProvenance: b64(inp.seedProvenance)}};
    }, {raw, url: `${base}/fine-occlusion-source/${id}.jpg`});
    const dest = path.join(OUT, id);
    fs.mkdirSync(dest, {recursive: true});
    for (const [k, v] of Object.entries(res.arrays)) if (v) fs.writeFileSync(path.join(dest, `${k}.u8`), Buffer.from(v, 'base64'));
    fs.writeFileSync(path.join(dest, 'meta.json'), JSON.stringify({width: res.w, height: res.h, sourceWidth: res.sw, sourceHeight: res.sh}));
    console.log(id, res.w, res.h, res.sw, res.sh);
    await ctx.close();
  }
} finally { await browser.close(); }
