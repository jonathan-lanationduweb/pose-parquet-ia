// Foreground Seed Recovery V1 — synthetic fixtures for the pure module.
//   node tools/seed-recovery-v1.check.mjs
import assert from 'node:assert/strict';
import { recoverSeed } from '../web/scene/seed-recovery.js';

const FLOOR = [205, 175, 135], LEG = [45, 38, 32];
function scene({ w = 160, h = 200, legX = 78, legW = 6, legTop = 10, legBottom = 150, seedBottom = 70, seedTop = 10, extra = null, seedRows = null } = {}) {
  const rgba = new Uint8ClampedArray(w * h * 4), coverage = new Uint8ClampedArray(w * h), seed = new Uint8ClampedArray(w * h);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const i = y * w + x; let c = FLOOR;
    if (y >= legTop && y < legBottom && x >= legX && x < legX + legW) c = LEG;
    if (extra) c = extra(x, y, c);
    rgba.set([...c, 255], 4 * i);
    coverage[i] = y >= 40 ? 255 : 0;
    const inSeed = seedRows ? seedRows(y) : y >= seedTop && y < seedBottom;
    if (inSeed && x >= legX && x < legX + legW && y < legBottom) seed[i] = 255;
  }
  return { rgba, coverage, seed, w, h, legX, legW };
}
const run = (f) => recoverSeed({ seed: f.seed, coverage: f.coverage, rgba: f.rgba, width: f.w, height: f.h });
const addedRows = (f, r, v = 255) => { const ys = new Set(); for (let i = 0; i < f.w * f.h; i++) if (r.added[i] === v) ys.add((i / f.w) | 0); return [...ys].sort((a, b) => a - b); };
const offLeg = (f, r) => { let n = 0; for (let i = 0; i < f.w * f.h; i++) if (r.added[i]) { const x = i % f.w; if (x < f.legX - 1 || x > f.legX + f.legW) n++; } return n; };
const res = {};

// 1. PARTIAL_SEED leg: the seed stops at y=70, the leg continues to y=150 -> continued (HIGH), on the leg only.
{
  const f = scene(), r = run(f), rows = addedRows(f, r);
  assert.ok(r.endpoints.some((e) => e.confidence === 'HIGH'), 'HIGH continuation');
  assert.ok(rows.length >= 50 && rows[rows.length - 1] >= 130, `continued down the leg (${rows[0]}..${rows[rows.length - 1]})`);
  assert.equal(offLeg(f, r), 0, 'no pixel added beside the leg');
  res.partialLeg = { rows: [rows[0], rows[rows.length - 1]], offLeg: 0 };
}
// 2. ZERO_SEED: a leg without any seed is never created.
{
  const f = scene({ seedRows: () => false }), r = run(f);
  assert.equal(r.added.reduce((a, v) => a + (v > 0), 0), 0, 'nothing added without seed');
  res.zeroSeed = 0;
}
// 3. Shadow below a truncated leg (same chroma as the floor, darker, widening) is not continued as HIGH.
{
  const f = scene({ legBottom: 70, extra: (x, y, c) => (y >= 70 && y < 120 && Math.abs(x - 81) < 3 + (y - 70) / 6 ? FLOOR.map((v) => Math.round(v * .6)) : c) });
  const r = run(f);
  assert.equal(addedRows(f, r).length, 0, 'shadow not added to the seed');
  res.shadowHigh = 0;
}
// 4. Floor joint continuing a truncated leg, parallel to the floor texture: not HIGH.
{
  const JOINT = FLOOR.map((v) => Math.round(v * .55));
  const f = scene({ legBottom: 70, extra: (x, y, c) => (y >= 40 && x % 14 === 4 ? JOINT : y >= 70 && x >= 79 && x < 81 ? JOINT : c) });
  const r = run(f);
  assert.equal(addedRows(f, r).length, 0, 'joint not added to the seed');
  res.jointHigh = 0;
}
// 5. Length is bounded: a very long structure is never continued beyond the relative cap.
{
  const f = scene({ h: 400, legBottom: 400, seedTop: 30, seedBottom: 45 }), r = run(f), rows = addedRows(f, r);
  const e = r.endpoints.find((x) => x.confidence === 'HIGH');
  assert.ok(!e || rows.length <= e.maxLengthSrcPx + 1, 'continuation bounded by maxLength');
  assert.ok(rows.length < 150, `not continued arbitrarily (${rows.length} rows)`);
  res.boundedLength = rows.length;
}
// 6. bridgeGap: two seed parts separated by 2 px are reconnected.
{
  const f = scene({ legBottom: 150, seedRows: (y) => (y >= 10 && y < 70) || (y >= 72 && y < 150) }), r = run(f);
  const gap = [70, 71].every((y) => r.added[y * f.w + f.legX + 2] === 255);
  assert.ok(gap, 'gap bridged');
  res.bridge = true;
}
// 7. Existing seed never changed; only additions.
{
  const f = scene(), r = run(f);
  for (let i = 0; i < f.w * f.h; i++) assert.ok(r.seed[i] >= f.seed[i]);
  res.monotonic = true;
}
console.log(JSON.stringify(res));
console.log('seed-recovery-v1 synthetic checks: OK');
