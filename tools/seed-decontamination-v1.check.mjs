/** Foreground Seed Decontamination V1 — synthetic checks (pure modules, no browser).
 *   node tools/seed-decontamination-v1.check.mjs   (exit code 1 on failure; run by tests/test_seed_decontamination.py)
 * Every case compares the final configuration Fine + Halo without (A) and with (E) the decontamination.
 */
import {buildFineOcclusion, HALO_POLICY, DECON_POLICY, seedDecontaminationEnabled} from '../web/scene/fine-occlusion.js';

const W = 120, H = 120, N = W * H;
let failures = 0;
const check = (name, ok, info = '') => { console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${info ? ' — ' + info : ''}`); if (!ok) failures++; };
const rnd = (() => { let s = 11; return () => (s = (s * 16807) % 2147483647) / 2147483647; })();
function floorImg(base = [178, 98, 48], joints = true) {
  const rgba = new Uint8ClampedArray(4 * N);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const p = 4 * (y * W + x), g = 6 * Math.sin((x + 2 * y) * .35) + 5 * (rnd() - .5), j = joints && y % 24 === 0 ? -14 : 0;
    rgba[p] = base[0] + g + j; rgba[p + 1] = base[1] + g * .6 + j * .6; rgba[p + 2] = base[2] + g * .3 + j * .3; rgba[p + 3] = 255;
  }
  return rgba;
}
function paint(rgba, x0, y0, x1, y1, col, aaEdges = true) {
  for (let y = y0; y < y1; y++) for (let x = x0 - (aaEdges ? 1 : 0); x <= x1 - 1 + (aaEdges ? 1 : 0); x++) {
    const a = aaEdges && (x === x0 - 1 || x === x1) ? .5 : 1, p = 4 * (y * W + x);
    for (let c = 0; c < 3; c++) rgba[p + c] = Math.round(a * col[c] + (1 - a) * rgba[p + c]);
  }
}
const rect = (x0, y0, x1, y1, v = 255, a = new Uint8ClampedArray(N)) => { for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) a[y * W + x] = v; return a; };
const full = () => new Uint8ClampedArray(N).fill(255);
const run = (rgba, coarse, rug = null, decon = true) => buildFineOcclusion({coarse, refined: new Uint8ClampedArray(coarse), rug, coverage: full(), rgba, width: W, height: H, halo: HALO_POLICY, lowConfidence: null, ...(decon ? {deconPolicy: DECON_POLICY, seedProvenance: null} : {})});
const count = (alpha, mask, keep = true) => { let n = 0; for (let i = 0; i < N; i++) if (mask[i] && (keep ? alpha[i] > 127 : alpha[i] <= 127)) n++; return n; };
const same = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);
const LEG = [58, 36, 24];

check('flag off by default', !seedDecontaminationEnabled({}) && seedDecontaminationEnabled({seedDecontaminationPolicy: 'v1'}));

// 1. 6 px leg, seed 2 px too wide on each side.
{
  const rgba = floorImg(); paint(rgba, 57, 10, 63, 100, LEG);
  const coarse = rect(55, 10, 65, 100), leg = rect(57, 10, 63, 100), oldFloor = rect(55, 10, 56, 100); rect(64, 10, 65, 100, 255, oldFloor);
  const A = run(rgba, coarse, null, false), E = run(rgba, coarse);
  check('seed bit-identical with the decontamination', same(A.seed, E.seed));
  check('6 px leg kept whole', count(E.merged, leg, false) === 0, `parquet on leg ${count(E.merged, leg, false)}`);
  check('old floor inside the over-wide seed: never more kept than today', count(E.merged, oldFloor) <= count(A.merged, oldFloor), `kept: current ${count(A.merged, oldFloor)}, decon ${count(E.merged, oldFloor)}`);
}
// 2. Dark leg on dark floor (P4-like): ambiguous colour -> never removed.
{
  const rgba = floorImg([62, 44, 34]); paint(rgba, 57, 10, 63, 100, [48, 34, 27]);
  const coarse = rect(55, 10, 65, 100), leg = rect(57, 10, 63, 100);
  const A = run(rgba, coarse, null, false), E = run(rgba, coarse);
  // The current Fine + Halo already loses part of a dark-on-dark leg (P4); the decontamination must not add to it.
  check('dark leg on dark floor: no more parquet on the leg than today', count(E.merged, leg, false) <= count(A.merged, leg, false), `parquet on leg: current ${count(A.merged, leg, false)}, decon ${count(E.merged, leg, false)}`);
  check('dark leg on dark floor: nothing REMOVED to floor', E.stats.seedDecontamination.floor === 0, `floor ${E.stats.seedDecontamination.floor}`);
}
// 3. Leg + contact shadow inside the seed: the shadow is never kept more than today, the leg stays.
{
  const rgba = floorImg(); paint(rgba, 57, 10, 63, 100, LEG);
  for (let y = 88; y < 100; y++) for (let x = 63; x < 70; x++) { const p = 4 * (y * W + x); for (let c = 0; c < 3; c++) rgba[p + c] = Math.round(rgba[p + c] * .6); }
  const coarse = rect(57, 10, 63, 100); rect(63, 88, 70, 100, 255, coarse);
  const shadow = rect(64, 88, 70, 100), leg = rect(57, 10, 63, 100);
  const A = run(rgba, coarse, null, false), E = run(rgba, coarse);
  check('shadow inside the seed: not kept more than today', count(E.merged, shadow) <= count(A.merged, shadow), `kept: current ${count(A.merged, shadow)}, decon ${count(E.merged, shadow)}`);
  check('leg kept next to its shadow', count(E.merged, leg, false) === 0);
}
// 4. Fragmented leg: no hole is opened.
{
  const rgba = floorImg(); paint(rgba, 57, 10, 63, 100, LEG);
  const coarse = rect(57, 10, 63, 100); for (let y = 50; y < 53; y++) for (let x = 57; x < 63; x++) coarse[y * W + x] = 0;
  const E = run(rgba, coarse), gap = rect(58, 50, 62, 53);
  check('fragmented leg: gap stays photo', count(E.merged, gap, false) === 0);
}
// 5. Two separate legs inside one polygon (floor wedge between them, 6 px).
{
  const rgba = floorImg(); paint(rgba, 48, 10, 54, 100, LEG); paint(rgba, 60, 10, 66, 100, LEG);
  const coarse = rect(48, 10, 66, 100), legs = rect(48, 10, 54, 100); rect(60, 10, 66, 100, 255, legs);
  const wedge = rect(56, 10, 58, 100), A = run(rgba, coarse, null, false), E = run(rgba, coarse);
  check('two legs in one polygon: legs kept', count(E.merged, legs, false) === 0, `parquet on legs ${count(E.merged, legs, false)}`);
  check('two legs in one polygon: floor wedge not kept more than today', count(E.merged, wedge) <= count(A.merged, wedge), `kept: current ${count(A.merged, wedge)}, decon ${count(E.merged, wedge)}`);
}
// 6. Sofa (massive, distinct colour): no parquet on it.
{
  const rgba = floorImg(); paint(rgba, 15, 30, 105, 70, [70, 80, 95], false);
  const coarse = rect(15, 30, 105, 70), sofa = rect(15, 30, 105, 70);
  check('sofa: no parquet on the sofa', count(run(rgba, coarse).merged, sofa, false) === 0);
}
// 7. Rug: identical output.
{
  const rgba = floorImg(); const rug = rect(20, 50, 100, 70), coarse = new Uint8ClampedArray(rug);
  check('rug: output identical', same(run(rgba, coarse, rug, false).merged, run(rgba, coarse, rug).merged));
}
// 8. Parquet joint crossing a seed overhang: a dark joint line is not kept because it is dark.
{
  const rgba = floorImg(); paint(rgba, 57, 10, 63, 100, LEG);
  const coarse = rect(54, 10, 66, 100), joint = new Uint8ClampedArray(N);
  for (const y of [24, 48, 72, 96]) for (const x of [54, 55, 64, 65]) joint[y * W + x] = 255;
  const A = run(rgba, coarse, null, false), E = run(rgba, coarse);
  check('parquet joint in the overhang: not kept more than today', count(E.merged, joint) <= count(A.merged, joint), `kept: current ${count(A.merged, joint)}, decon ${count(E.merged, joint)}`);
}
// 9. Low-contrast object (ΔE ~ 8 from the floor): never cut.
{
  const rgba = floorImg(); paint(rgba, 50, 10, 64, 100, [166, 92, 50]);
  const coarse = rect(50, 10, 64, 100), obj = rect(50, 10, 64, 100);
  check('low-contrast object: no parquet on it', count(run(rgba, coarse).merged, obj, false) === 0, `parquet ${count(run(rgba, coarse).merged, obj, false)}`);
}
console.log(failures ? `${failures} FAILURE(S)` : 'ALL PASS');
process.exit(failures ? 1 : 0);
