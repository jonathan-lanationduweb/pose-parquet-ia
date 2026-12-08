// Fine Occlusion V1 — synthetic fixtures for the pure trimap/edge module (no browser needed).
//   node tools/fine-occlusion-v1.check.mjs
import assert from 'node:assert/strict';
import { buildFineOcclusion, TRIMAP, FINE_POLICY } from '../web/scene/fine-occlusion.js';

const FLOOR = [200, 170, 130], JOINT = [175, 145, 105], LEG = [40, 35, 30];
function fixture({ w = 120, h = 100, legX = 58, legW = 5, legTop = 10, legBottom = 80, aa = true, seedPad = 0, seedLeg = true, extra = null } = {}) {
  const rgba = new Uint8ClampedArray(w * h * 4), coverage = new Uint8ClampedArray(w * h), seed = new Uint8ClampedArray(w * h);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const i = y * w + x; let c = (y % 12 === 0) ? JOINT : FLOOR; // parquet joints along the floor plane
    if (y >= legTop && y < legBottom) {
      if (x >= legX && x < legX + legW) c = LEG;
      else if (aa && (x === legX - 1 || x === legX + legW)) c = FLOOR.map((v, k) => Math.round(.5 * v + .5 * LEG[k])); // mixed pixel
    }
    if (extra) c = extra(x, y, c);
    rgba.set([...c, 255], 4 * i);
    coverage[i] = y >= 30 ? 255 : 0; // floor domain: lower part of the image
    if (seedLeg && y >= legTop && y < legBottom && x >= legX - seedPad && x < legX + legW + seedPad) seed[i] = 255;
  }
  return { rgba, coverage, seed, w, h };
}
const run = (f, extra = {}) => buildFineOcclusion({ coarse: f.seed, refined: f.seed, rug: null, coverage: f.coverage, rgba: f.rgba, width: f.w, height: f.h, ...extra });
const at = (f, a, x, y) => a[y * f.w + x];
const results = {};

// 1. thin vertical leg 5 px with an antialiased edge: core stays source, edge solved, floor gets parquet.
{
  const f = fixture(), r = run(f), y = 60;
  for (let x = 58; x < 63; x++) { assert.equal(at(f, r.merged, x, y), 255, 'core leg pixel kept'); assert.equal(at(f, r.trimap, x, y), TRIMAP.CORE); }
  const left = at(f, r.merged, 57, y), right = at(f, r.merged, 63, y);
  assert.ok(left > 90 && left < 170 && right > 90 && right < 170, `mixed edge pixel ≈ 0.5 alpha (${left}, ${right})`);
  const p = 4 * (y * f.w + 57), dist = Math.hypot(r.decontaminated[p] - LEG[0], r.decontaminated[p + 1] - LEG[1], r.decontaminated[p + 2] - LEG[2]);
  assert.ok(dist < 25, `edge pixel decontaminated towards the leg colour (Δ=${dist.toFixed(1)})`);
  for (const x of [52, 54, 55, 66, 70]) assert.equal(at(f, r.merged, x, y), 0, `floor pixel ${x} receives parquet`);
  const comp = r.components.find((c) => c.kind === 'THIN');
  assert.ok(comp && comp.thicknessSrcPx <= 8, 'leg detected as THIN component');
  results.thinLeg = { left, right, decontaminationDelta: +dist.toFixed(1), component: comp };
}
// 2. dark object on light parquet: no 5 px source halo around it.
{
  const f = fixture({ legW: 30, legX: 45 }), r = run(f);
  let halo = 0;
  for (let y = 35; y < 80; y++) for (let x = 0; x < f.w; x++) { const d = x < 45 ? 45 - x : x - 74; if (d >= 3 && r.merged[y * f.w + x] > 0) halo++; }
  assert.equal(halo, 0, 'no protected pixel 3+ px away from a dark object');
  results.darkObjectHalo3px = halo;
}
// 3. no object in the seed: nothing is hallucinated (MISSING_FOREGROUND_SEED stays missing).
{
  const f = fixture({ seedLeg: false }), r = run(f);
  assert.equal(r.merged.reduce((a, v) => a + (v > 0), 0), 0, 'no alpha without a seed');
  assert.equal(r.components.length, 0);
  results.missingSeedPixels = 0;
}
// 4. contour too wide (old floor inside the seed): the inward band removes it, the leg core stays.
{
  const f = fixture({ seedPad: 3, aa: false }), r = run(f), y = 60;
  for (let x = 58; x < 63; x++) assert.equal(at(f, r.merged, x, y), 255, 'leg core never eroded');
  const kept = [55, 56, 57, 63, 64, 65].filter((x) => at(f, r.merged, x, y) > 127).length;
  assert.ok(kept <= 2, `wide contour: at most 1 px of old floor kept per side (kept ${kept})`);
  results.wideContourOldFloorKept = kept;
}
// 5. leg with the floor colour (ambiguous): the seeded core is still never painted over.
{
  const f = fixture({ extra: (x, y, c) => c }), g = fixture();
  for (let i = 0; i < f.w * f.h; i++) if (g.seed[i]) f.rgba.set([...FLOOR, 255], 4 * i);
  const r = run(f);
  for (let i = 0; i < f.w * f.h; i++) if (f.seed[i]) assert.equal(r.merged[i], 255, 'ambiguous core still preserved');
  results.ambiguousCorePreserved = true;
}
// 6. no global dilation: a large object gets at most its ring-0 prior outward.
{
  const f = fixture({ legW: 60, legX: 30, legTop: 35, legBottom: 95 }), r = run(f);
  let beyond = 0;
  for (let y = 40; y < 90; y++) for (let x = 0; x < f.w; x++) { const d = x < 30 ? 30 - x : x - 89; if (d >= 2 && r.merged[y * f.w + x] > 0) beyond++; }
  assert.equal(beyond, 0, 'large object: no band beyond 1 source px');
  results.largeObjectBeyond1px = beyond;
}
// 7. contact shadow (darker floor, same chroma) is floor, not object.
{
  const f = fixture({ extra: (x, y, c) => (y >= 80 && y < 84 && x >= 50 && x < 72 ? FLOOR.map((v) => Math.round(v * .55)) : c) }), r = run(f);
  const shadow = [80, 81].map((y) => at(f, r.merged, 50, y));
  assert.ok(shadow.every((v) => v === 0), 'shadow pixel left to the parquet + lighting');
  const contact = r.contact.reduce((a, v) => a + (v > 0), 0);
  results.shadowAlpha = shadow; results.contactPixels = contact;
}
// 8. floating fragment in the middle of the floor gets no protection band.
{
  const f = fixture({ seedLeg: false });
  for (const [x, y] of [[20, 60], [21, 60], [20, 61], [21, 61]]) { f.seed[y * f.w + x] = 255; f.rgba.set([...JOINT, 255], 4 * (y * f.w + x)); }
  const r = run(f), comp = r.components[0];
  assert.equal(comp.kind, 'FLOATING_FRAGMENT');
  assert.equal(at(f, r.merged, 19, 60) + at(f, r.merged, 22, 61), 0, 'no band around a floating fragment');
  results.floating = comp;
}
// 9. resolution scaling: same decisions at 50 % raster (source px semantics).
{
  const f = fixture({ w: 240, h: 200, legX: 116, legW: 6, legTop: 20, legBottom: 160 });
  for (let y = 0; y < f.h; y++) for (let x = 0; x < f.w; x++) f.coverage[y * f.w + x] = y >= 60 ? 255 : 0;
  const full = run(f), half = fixture({ legW: 3 });
  const rh = run(half, { sourceWidth: 240, sourceHeight: 200 });
  const kf = full.components.find((c) => c.kind === 'THIN'), kh = rh.components.find((c) => c.kind === 'THIN');
  assert.ok(kf && kh, 'leg is THIN at native and 50 % raster');
  assert.ok(Math.abs(kf.thicknessSrcPx - kh.thicknessSrcPx) <= 2, `thickness in source px stable (${kf.thicknessSrcPx} vs ${kh.thicknessSrcPx})`);
  results.scaling = { native: kf.thicknessSrcPx, half: kh.thicknessSrcPx };
}
// 11. object part of another colour missed by the seed (white sole under a dark shoe): kept, not parquet.
{
  const SOLE = [245, 245, 240];
  const f = fixture({ legW: 30, legX: 45, legBottom: 70, extra: (x, y, c) => (y >= 70 && y < 73 && x >= 45 && x < 75 ? SOLE : c) });
  const r = run(f);
  const sole = [70, 71, 72].map((y) => at(f, r.merged, 60, y));
  assert.ok(sole.every((v) => v === 255), `sole kept as photo (${sole})`);
  assert.equal(at(f, r.merged, 60, 76), 0, 'floor below the sole gets parquet');
  results.soleKept = sole;
}
// 12. a darker plank next to an object (same chroma) is floor, never grown into the object.
{
  const f = fixture({ legW: 30, legX: 45, extra: (x, y, c) => (x >= 75 && x < 79 && y >= 40 ? FLOOR.map((v) => Math.round(v * .8)) : c) });
  const r = run(f);
  const plank = [76, 77, 78].map((x) => at(f, r.merged, x, 60));
  assert.ok(plank.every((v) => v === 0), `darker plank stays floor (${plank})`);
  results.darkPlank = plank;
}
// 10. trimap validity.
{
  const f = fixture(), r = run(f);
  for (let i = 0; i < f.w * f.h; i++) {
    assert.ok([0, 128, 255].includes(r.trimap[i]));
    if (r.trimap[i] === TRIMAP.CORE) assert.ok(f.seed[i] >= 128, 'CORE inside the seed');
  }
  results.trimapValues = 'ok';
}
console.log(JSON.stringify({ policy: FINE_POLICY, results }, null, 1));
console.log('fine-occlusion-v1 synthetic checks: OK');
