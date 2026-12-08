/** Occlusion Halo V1 — synthetic checks of the edge policies (pure modules, no browser).
 *   node tools/occlusion-halo-v1.check.mjs   (exit code 1 on failure; run by tests/test_occlusion_halo.py)
 * Scenes: a 6 px dark leg with antialiased edges on an old orange parquet, seeded by a polygon drawn
 * ~2 px too wide (as the real P1 seed); the same leg with a contact shadow; a massive sofa; a rug;
 * a fragmented thin leg. The seed is bit-identical with and without the halo policy.
 */
import {buildConservativeOcclusion} from '../web/scene/conservative-occlusion.js';
import {buildFineOcclusion, HALO_POLICY, occlusionHaloEnabled} from '../web/scene/fine-occlusion.js';

const W = 120, H = 120, N = W * H;
let failures = 0;
const check = (name, ok, info = '') => { console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${info ? ' — ' + info : ''}`); if (!ok) failures++; };
const rnd = (() => { let s = 7; return () => (s = (s * 16807) % 2147483647) / 2147483647; })();

function parquet() {
  const rgba = new Uint8ClampedArray(4 * N);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const p = 4 * (y * W + x), grain = 8 * Math.sin((x + 2 * y) * .35) + 6 * (rnd() - .5), joint = y % 24 === 0 ? -14 : 0;
    rgba[p] = 178 + grain + joint; rgba[p + 1] = 98 + grain * .6 + joint * .6; rgba[p + 2] = 48 + grain * .3 + joint * .3; rgba[p + 3] = 255;
  }
  return rgba;
}
const LEG = [58, 36, 24];
/** 6 px leg x in [57, 63), antialiased columns 56 / 63 (50 %), rows [y0, y1). */
function paintLeg(rgba, y0 = 10, y1 = 100, x0 = 57, w = 6) {
  for (let y = y0; y < y1; y++) for (let x = x0 - 1; x <= x0 + w; x++) {
    const a = x === x0 - 1 || x === x0 + w ? .5 : 1, p = 4 * (y * W + x);
    for (let c = 0; c < 3; c++) rgba[p + c] = Math.round(a * LEG[c] + (1 - a) * rgba[p + c]);
  }
}
const rect = (x0, y0, x1, y1, v = 255, a = new Uint8ClampedArray(N)) => { for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) a[y * W + x] = v; return a; };
const full = () => new Uint8ClampedArray(N).fill(255);
const fine = (inp, halo) => buildFineOcclusion({...inp, width: W, height: H, ...(halo ? {halo, lowConfidence: null} : {})});
const cons = (inp, halo) => buildConservativeOcclusion({...inp, width: W, height: H, lowConfidence: null, ...(halo ? {halo, haloLowConfidence: null} : {})});
const same = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);
const leg = rect(57, 10, 63, 100); // the real leg (opaque part)
const dist = (() => { const d = new Float32Array(N); for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) { let m = Infinity; for (let yy = Math.max(0, y - 6); yy < Math.min(H, y + 7); yy++) for (let xx = Math.max(0, x - 6); xx < Math.min(W, x + 7); xx++) if (leg[yy * W + xx]) m = Math.min(m, Math.hypot(x - xx, y - yy)); d[y * W + x] = m; } return d; })();
const oldFloorKept = (alpha, minD) => { let n = 0; for (let i = 0; i < N; i++) if (alpha[i] > 127 && dist[i] >= minD) n++; return n; };
const parquetOnLeg = (alpha) => { let n = 0; for (let i = 0; i < N; i++) if (leg[i] && alpha[i] <= 127) n++; return n; };

check('flag off by default', !occlusionHaloEnabled({}) && occlusionHaloEnabled({occlusionHaloPolicy: 'v1'}));

// 1. 6 px leg whose seed is OFFSET by 2 px (P1: the polygon misses one side and carries old floor on the
//    other side). The halo policy must keep the whole leg and drop the old parquet band.
{
  const rgba = parquet(); paintLeg(rgba);
  const coarse = rect(58, 10, 66, 100), inp = {coarse, refined: new Uint8ClampedArray(coarse), rug: null, coverage: full(), rgba};
  const B = fine(inp, null), D = fine(inp, HALO_POLICY);
  check('seed bit-identical with the halo policy', same(B.seed, D.seed));
  check('leg stays photo (no parquet on the 6 px leg)', parquetOnLeg(D.merged) <= parquetOnLeg(B.merged), `parquet on leg: current ${parquetOnLeg(B.merged)}, halo ${parquetOnLeg(D.merged)}`);
  const b2 = oldFloorKept(B.merged, 2), d2 = oldFloorKept(D.merged, 2), b3 = oldFloorKept(B.merged, 3), d3 = oldFloorKept(D.merged, 3);
  check('no 3-5 px band of old parquet around the leg', d3 <= b3 * .25, `old floor >=3 px: current ${b3}, halo ${d3}`);
  check('old parquet >=2 px from the leg strongly reduced', d2 <= b2 * .5, `current ${b2}, halo ${d2}`);
  // Conservative has no colour model: it keeps its ring where the seed edge is not a photo edge (here).
  const A = cons(inp, null), C = cons(inp, HALO_POLICY);
  check('Conservative + halo: never more old floor than the current ring', oldFloorKept(C.merged, 2) <= oldFloorKept(A.merged, 2), `current ${oldFloorKept(A.merged, 2)}, halo ${oldFloorKept(C.merged, 2)}`);
  check('Conservative seed unchanged', same(A.confirmed, C.confirmed));
}
// 1b. Seed aligned on the leg (its edge is a real photo edge): the Conservative ring disappears.
{
  const rgba = parquet(); paintLeg(rgba);
  const coarse = rect(57, 10, 63, 100), inp = {coarse, refined: new Uint8ClampedArray(coarse), rug: null, coverage: full(), rgba};
  const A = cons(inp, null), C = cons(inp, HALO_POLICY);
  check('Conservative + halo: no 2 px ring around a thin seed on a real edge', oldFloorKept(C.merged, 2) < oldFloorKept(A.merged, 2) * .25, `current ${oldFloorKept(A.merged, 2)}, halo ${oldFloorKept(C.merged, 2)}`);
  check('Conservative + halo: leg kept', parquetOnLeg(C.merged) === 0);
}
// 2. Leg + contact shadow (darker, same hue) to the right of its foot: the shadow never becomes foreground.
{
  const rgba = parquet(); paintLeg(rgba);
  for (let y = 92; y < 104; y++) for (let x = 64; x < 80; x++) { const p = 4 * (y * W + x); for (let c = 0; c < 3; c++) rgba[p + c] = Math.round(rgba[p + c] * .55); }
  const coarse = rect(56, 10, 64, 100), inp = {coarse, refined: new Uint8ClampedArray(coarse), rug: null, coverage: full(), rgba};
  const B = fine(inp, null), D = fine(inp, HALO_POLICY);
  let shB = 0, shD = 0; for (let y = 92; y < 104; y++) for (let x = 66; x < 80; x++) { shB += B.merged[y * W + x] > 127 ? 1 : 0; shD += D.merged[y * W + x] > 127 ? 1 : 0; }
  check('shadow does not become foreground (no more than the current policy)', shD <= shB, `shadow kept as source: current ${shB}, halo ${shD}`);
  check('leg kept with its shadow', parquetOnLeg(D.merged) === 0);
}
// 3. Massive sofa (90 x 40 px): the thin policy is never applied, output identical.
{
  const rgba = parquet(); for (let y = 30; y < 70; y++) for (let x = 15; x < 105; x++) { const p = 4 * (y * W + x); rgba[p] = 70; rgba[p + 1] = 80; rgba[p + 2] = 95; }
  const coarse = rect(15, 30, 105, 70), inp = {coarse, refined: new Uint8ClampedArray(coarse), rug: null, coverage: full(), rgba};
  check('massive object: Fine output identical', same(fine(inp, null).merged, fine(inp, HALO_POLICY).merged));
  check('massive object: Conservative output identical', same(cons(inp, null).merged, cons(inp, HALO_POLICY).merged));
}
// 4. Thin rug fringe: rugs keep their own (conservative) policy.
{
  const rgba = parquet(); const rug = rect(20, 50, 100, 56), coarse = new Uint8ClampedArray(rug);
  const inp = {coarse, refined: new Uint8ClampedArray(coarse), rug, coverage: full(), rgba};
  check('rug: Fine output identical', same(fine(inp, null).merged, fine(inp, HALO_POLICY).merged));
  check('rug: Conservative output identical', same(cons(inp, null).merged, cons(inp, HALO_POLICY).merged));
}
// 5. Fragmented thin leg (seed gap of 3 px inside the leg): the gap is bridged, never parquet.
{
  const rgba = parquet(); paintLeg(rgba);
  const coarse = rect(57, 10, 63, 100); for (let y = 50; y < 53; y++) for (let x = 57; x < 63; x++) coarse[y * W + x] = 0;
  const inp = {coarse, refined: new Uint8ClampedArray(coarse), rug: null, coverage: full(), rgba};
  const D = fine(inp, HALO_POLICY), C = cons(inp, HALO_POLICY);
  let gD = 0, gC = 0; for (let y = 50; y < 53; y++) for (let x = 58; x < 62; x++) { gD += D.merged[y * W + x] <= 127 ? 1 : 0; gC += C.merged[y * W + x] <= 127 ? 1 : 0; }
  check('fragmented leg: gap bridged (Fine + halo)', gD === 0, `parquet in gap ${gD}`);
  check('fragmented leg: gap bridged (Conservative + halo)', gC === 0, `parquet in gap ${gC}`);
}
// 6. Two parallel legs 6 px apart: the floor between them is not bridged.
{
  const rgba = parquet(); paintLeg(rgba, 10, 100, 50, 5); paintLeg(rgba, 10, 100, 61, 5);
  const coarse = rect(50, 10, 55, 100); rect(61, 10, 66, 100, 255, coarse);
  const D = fine({coarse, refined: new Uint8ClampedArray(coarse), rug: null, coverage: full(), rgba}, HALO_POLICY);
  let between = 0; for (let y = 20; y < 90; y++) for (let x = 57; x < 59; x++) between += D.merged[y * W + x] > 127 ? 1 : 0;
  check('parallel legs: floor between them stays parquet', between === 0, `kept ${between}`);
}
console.log(failures ? `${failures} FAILURE(S)` : 'ALL PASS');
process.exit(failures ? 1 : 0);
