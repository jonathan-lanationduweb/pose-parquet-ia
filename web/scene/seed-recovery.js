import { diagnosticParam } from './dev-flags.js';
/**
 * Foreground Seed Recovery V1 — conservative continuation of THIN structures already present in the seed.
 *
 * PARTIAL_SEED only: a recovery always starts at a tip of an existing seed structure (a leg detected
 * down to y=600 is continued while the image still shows the same structure). Nothing is created from
 * nothing: a structure with ZERO seed is never added (benchmark/diagnostic only).
 *
 * Purely local and classical: tips of thin seed parts (local PCA), a march along the tangent inside a
 * bounded corridor, and per-slice evidence (colour continuity, edge pair, stable width) with penalties
 * for shadows (same chroma as the floor, darker, widening) and floor joints (aligned with the local
 * floor texture orientation). Inputs: source RGB, existing seed, floor coverage. No camera, no model,
 * no scene id, no annotation.
 *
 *   HIGH    -> added to the seed (255)              MEDIUM -> half protection (127, below the seed threshold)
 *   LOW     -> diagnostic only
 */
export const RECOVERY_POLICY = Object.freeze({
  thinMax: 12, // source px: only structures at most this wide are continued
  tipRadius: 12, // source px: neighbourhood used to estimate direction / width at a tip
  minElongation: 3, // λ1/λ2 of the local seed shape at a tip
  floorBelow: 6, // source px: the tip must be at floor level (floor coverage within this distance)
  maxLength: 120, // source px: absolute cap of a continuation
  lengthPerWidth: 10, lengthPerStructure: .75, // relative cap: 10 x width + 0.75 x seed structure length
  failRun: 2, // consecutive failed slices that stop a march
  minColor: .5, minEdge: .4, minWidth: .3, maxPenalty: .5, // slice pass thresholds
  high: { continuity: .85, edge: .55, color: .6, width: .5, penalty: .3, minSteps: 3 },
  medium: { edge: .35, color: .5, minSteps: 2 },
  jointAngleDeg: 10, // a march parallel to the floor texture (within this angle) is joint-like
});

const clamp = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x));
const LIN = new Float32Array(256);
for (let i = 0; i < 256; i++) { const c = i / 255; LIN[i] = c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4; }
const fLab = (t) => (t > 216 / 24389 ? Math.cbrt(t) : (24389 / 27 * t + 16) / 116);

export function recoverSeed({ seed, coverage, rgba, width, height, sourceWidth = width, sourceHeight = height, existing = null, policy = RECOVERY_POLICY }) {
  const t0 = performance.now(), n = width * height, k = Math.sqrt((width / sourceWidth) * (height / sourceHeight));
  const phases = {};
  const S = new Uint8Array(n); // binary seed (+ existing authored mattes for geometry only)
  for (let i = 0; i < n; i++) S[i] = seed[i] >= 128 || existing?.[i] >= 128 ? 1 : 0;
  const added = new Uint8ClampedArray(n); // 255 HIGH, 127 MEDIUM
  const rejected = new Uint8ClampedArray(n); // LOW candidates (diagnostic)
  const out = new Uint8ClampedArray(seed);
  const empty = (why) => ({ seed: out, added, rejected, endpoints: [], stats: { mode: 'seed-recovery-v1', reason: why, ms: performance.now() - t0, phases } });
  if (!rgba || rgba.length !== 4 * n) return empty('no-source');

  // ---- Lab cache (lazy) ---------------------------------------------------------------------------
  const L = new Float32Array(n), A = new Float32Array(n), Bb = new Float32Array(n), done = new Uint8Array(n);
  const lab = (i) => {
    if (done[i]) return; done[i] = 1;
    const p = 4 * i, r = LIN[rgba[p]], g = LIN[rgba[p + 1]], b = LIN[rgba[p + 2]];
    const X = fLab((.4124 * r + .3576 * g + .1805 * b) / .95047), Y = fLab(.2126 * r + .7152 * g + .0722 * b), Z = fLab((.0193 * r + .1192 * g + .9505 * b) / 1.08883);
    L[i] = 116 * Y - 16; A[i] = 500 * (X - Y); Bb[i] = 200 * (Y - Z);
  };
  const at = (x, y) => { const xi = Math.round(x), yi = Math.round(y); return xi < 0 || yi < 0 || xi >= width || yi >= height ? -1 : yi * width + xi; };
  const meanLab = (idx) => { let l = 0, a = 0, b = 0, c = 0; for (const i of idx) { if (i < 0) continue; lab(i); l += L[i]; a += A[i]; b += Bb[i]; c++; } return c ? [l / c, a / c, b / c] : null; };
  const dE = (p, q) => Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]);

  // ---- COMPONENT ANALYSIS: floor-level seed boundary pixels with floor next to them ---------------------
  // floorBelow[x]: per column, nearest floor row at or below a pixel (local, no global morphology).
  const D = Math.ceil(policy.floorBelow * k);
  const nearFloor = new Uint8Array(n);
  for (let x = 0; x < width; x++) { let last = -1e9; for (let y = height - 1; y >= 0; y--) { const i = y * width + x; if (coverage[i]) last = y; if (S[i] && last - y <= D && last >= y) nearFloor[i] = 1; } }
  const cand = [];
  for (let y = 1; y < height - 1; y++) for (let x = 1; x < width - 1; x++) {
    const i = y * width + x; if (!nearFloor[i]) continue;
    let open = false;
    for (let dy = -1; dy <= 1 && !open; dy++) for (let dx = -1; dx <= 1; dx++) { const j = i + dy * width + dx; if (!S[j] && coverage[j]) { open = true; break; } }
    if (open) cand.push(i);
  }
  phases.componentAnalysis = Math.round(performance.now() - t0);

  // ---- ENDPOINTS: tips of thin elongated seed parts (local PCA) ----------------------------------------
  const R = Math.max(4, Math.round(policy.tipRadius * k)), step = k > 1.5 ? 2 : 1;
  const tips = [];
  for (const i of cand) {
    const px = i % width, py = (i - px) / width;
    let c = 0, mx = 0, my = 0, sxx = 0, syy = 0, sxy = 0;
    for (let dy = -R; dy <= R; dy += step) for (let dx = -R; dx <= R; dx += step) {
      if (dx * dx + dy * dy > R * R) continue;
      const x = px + dx, y = py + dy; if (x < 0 || y < 0 || x >= width || y >= height || !S[y * width + x]) continue;
      c++; mx += dx; my += dy; sxx += dx * dx; syy += dy * dy; sxy += dx * dy;
    }
    if (c < 6) continue;
    mx /= c; my /= c; const cxx = sxx / c - mx * mx, cyy = syy / c - my * my, cxy = sxy / c - mx * my;
    const tr = cxx + cyy, det = cxx * cyy - cxy * cxy, disc = Math.sqrt(Math.max(0, tr * tr / 4 - det));
    const l1 = tr / 2 + disc, l2 = Math.max(1e-6, tr / 2 - disc);
    if (l1 / l2 < policy.minElongation) continue;
    const w = Math.sqrt(12 * l2); // width of a uniform bar
    if (w / k > policy.thinMax) continue;
    let dx = cxy, dy = l1 - cxx; if (Math.abs(dx) + Math.abs(dy) < 1e-9) { dx = 1; dy = 0; }
    const nrm = Math.hypot(dx, dy); dx /= nrm; dy /= nrm;
    // Tip: the slab right ahead of p along the axis (1 px deep, structure-wide) holds no seed. Both
    // orientations are tested, so a short GAP between two seed parts is a tip too (bridgeGap).
    const slabEmpty = (ux, uy) => {
      for (let o = -Math.ceil(w / 2); o <= Math.ceil(w / 2); o++) for (const a of [1, 2]) {
        const j = at(px + ux * a - uy * o, py + uy * a + ux * o); if (j >= 0 && S[j]) return false;
      }
      return true;
    };
    const fwd = slabEmpty(dx, dy), back = slabEmpty(-dx, -dy);
    if (fwd === back) { if (!fwd) continue; if (dx * mx + dy * my > 0) { dx = -dx; dy = -dy; } } // isolated piece: away from the mass
    else if (back) { dx = -dx; dy = -dy; }
    const lateral = Math.abs(-dy * mx + dx * my); // distance of p from the local axis
    if (lateral > Math.max(1.5, w / 2)) continue;
    tips.push({ i, x: px, y: py, tx: dx, ty: dy, w, lateral, elongation: l1 / l2 });
  }
  // Non-maximum suppression: one tip per structure end.
  tips.sort((a, b) => a.lateral - b.lateral);
  const endpoints = [];
  for (const t of tips) if (!endpoints.some((e) => Math.hypot(e.x - t.x, e.y - t.y) < Math.max(3 * k, 1.5 * Math.max(t.w, e.w)))) endpoints.push(t);
  phases.endpoints = Math.round(performance.now() - t0) - phases.componentAnalysis;

  // ---- LOCAL SEARCH along each tip tangent --------------------------------------------------------------
  const tSearch = performance.now();
  const floorOrientation = (x0, y0, ux, uy, corridor) => {
    // Structure tensor of floor pixels (outside the seed) around the tip: dominant texture direction.
    const r = Math.round(20 * k); let jxx = 0, jyy = 0, jxy = 0;
    for (let y = Math.max(1, y0 - r); y < Math.min(height - 1, y0 + r); y += step) for (let x = Math.max(1, x0 - r); x < Math.min(width - 1, x0 + r); x += step) {
      const i = y * width + x; if (S[i] || !coverage[i] || S[i - 1] || S[i + 1] || S[i - width] || S[i + width]) continue;
      // exclude the search corridor itself: the candidate structure must not vote for "floor texture"
      const rx = x - x0, ry = y - y0, along = rx * ux + ry * uy, across = Math.abs(-uy * rx + ux * ry);
      if (along > -corridor && across < corridor) continue;
      lab(i - 1); lab(i + 1); lab(i - width); lab(i + width);
      const gx = L[i + 1] - L[i - 1], gy = L[i + width] - L[i - width];
      jxx += gx * gx; jyy += gy * gy; jxy += gx * gy;
    }
    const tr = jxx + jyy; if (tr < 1e-6) return null;
    const coherence = Math.sqrt((jxx - jyy) ** 2 + 4 * jxy * jxy) / tr;
    const theta = .5 * Math.atan2(2 * jxy, jxx - jyy) + Math.PI / 2; // lines run perpendicular to the gradient
    return { theta, coherence };
  };
  const results = [];
  for (const e of endpoints) {
    const w = Math.max(1, e.w), nx = -e.ty, ny = e.tx;
    // Reference colour: seed cross-sections 2..10 px behind the tip (central part).
    const refIdx = [], half = Math.max(0, w / 2 - 1);
    for (let s = 2 * k; s <= 10 * k; s += 1) for (let o = -half; o <= half; o += 1) {
      const i = at(e.x - e.tx * s + nx * o, e.y - e.ty * s + ny * o); if (i >= 0 && S[i]) refIdx.push(i);
    }
    const ref0 = meanLab(refIdx), ref = ref0 && [...ref0]; if (!ref) { results.push({ ...e, status: 'NO_REFERENCE' }); continue; }
    // Structure length behind the tip (bounded).
    // measured in a corridor of the structure width, tolerating seed gaps up to 3 source px
    let len = 0, gap = 0;
    for (let sBack = 1; sBack < 150 * k; sBack++) {
      let hit = false;
      for (let o = -w / 2; o <= w / 2 + 1e-6 && !hit; o += 1) { const i = at(e.x - e.tx * sBack + nx * o, e.y - e.ty * sBack + ny * o); if (i >= 0 && S[i]) hit = true; }
      if (hit) { len = sBack; gap = 0; } else if (++gap > 3 * k) break;
    }
    const Lmax = Math.min(policy.maxLength * k, Math.max(8 * k, policy.lengthPerWidth * w + policy.lengthPerStructure * len));
    const fo = floorOrientation(e.x, e.y, e.tx, e.ty, w + 6 * k);
    let jointPenalty = 0;
    if (fo && fo.coherence > .35) {
      const ang = Math.abs(((Math.atan2(e.ty, e.tx) - fo.theta) % Math.PI + Math.PI) % Math.PI);
      const d = Math.min(ang, Math.PI - ang) * 180 / Math.PI;
      jointPenalty = d < policy.jointAngleDeg ? clamp(fo.coherence) : 0;
    }
    const trace = policy.trace ? [] : null;
    let cx = e.x, cy = e.y, tx = e.tx, ty = e.ty, fails = 0, accepted = [], tried = 0, stop = 'max-length', widths = [];
    const sums = { color: 0, edge: 0, width: 0, shadow: 0 };
    const recentWidth = () => { const r = widths.slice(-6); return r.length ? r.reduce((a, b) => a + b, 0) / r.length : w; };
    const slice = (x, y, nX, nY) => {
      const inner = [], hw = Math.max(0, w / 2 - .5);
      for (let o = -hw; o <= hw + 1e-6; o += 1) inner.push(at(x + nX * o, y + nY * o));
      const lf = [], rf = [];
      for (let o = w / 2 + 1.5; o <= w / 2 + 3.5; o += 1) { lf.push(at(x - nX * o, y - nY * o)); rf.push(at(x + nX * o, y + nY * o)); }
      const mi = meanLab(inner), ml = meanLab(lf), mr = meanLab(rf); if (!mi || !ml || !mr) return null;
      const dRef = dE(mi, ref), dFlankRef = Math.min(dE(ml, ref), dE(mr, ref));
      const color = clamp((dFlankRef - dRef) / 10 + .5);
      const edge = clamp(Math.min(dE(mi, ml), dE(mi, mr)) / 12);
      // width: contiguous run of "closer to the reference than to the flanks" around the centre
      const flank = [(ml[0] + mr[0]) / 2, (ml[1] + mr[1]) / 2, (ml[2] + mr[2]) / 2];
      const obj = (o) => { const i = at(x + nX * o, y + nY * o); if (i < 0) return false; lab(i); const p = [L[i], A[i], Bb[i]]; return dE(p, ref) < dE(p, flank); };
      let ws = 0, oR = 0, oL = 0;
      if (obj(0)) { ws = 1; for (let o = 1; o <= w + 4 && obj(o); o++) { ws++; oR = o; } for (let o = -1; o >= -(w + 4) && obj(o); o--) { ws++; oL = o; } }
      // width stability vs the recent accepted width; tapering (narrower) is tolerated more than widening
      const wr = recentWidth(), sigma = ws < wr ? Math.max(2, .6 * wr) : Math.max(1.5, .35 * wr);
      const widthScore = ws < 1 ? 0 : Math.exp(-(((ws - wr) / sigma) ** 2));
      // shadow: same chroma as the floor flanks, darker, with an object reference of another chroma
      const abIn = Math.hypot(mi[1] - flank[1], mi[2] - flank[2]), abRef = Math.hypot(ref[1] - flank[1], ref[2] - flank[2]);
      const shadow = abIn < 5 && mi[0] < flank[0] - 4 && abRef > 8 ? 1 : abIn < 5 && mi[0] < flank[0] - 4 ? .4 : 0;
      return { color, edge, width: widthScore, ws, shadow, inner, mid: (oL + oR) / 2 };
    };
    for (let s = 1; s <= Lmax; s++) {
      tried++;
      // allow a slight curvature: best of three lateral offsets
      let best = null, bx = 0, by = 0;
      for (const off of [0, -1, 1]) {
        const x = cx + tx + -ty * off, y = cy + ty + tx * off, r = slice(x, y, -ty, tx);
        if (!r) continue;
        const sc = r.color + r.edge + r.width - r.shadow;
        if (!best || sc > best.sc + .05 * Math.abs(off)) { best = { ...r, sc }; bx = x; by = y; }
      }
      const ci = at(bx, by);
      if (!best || ci < 0) { stop = 'image-border'; break; }
      if (S[ci]) { stop = 'bridge-to-seed'; break; } // bridgeGap: reached another seed part
      if (!coverage[ci]) { stop = 'floor-limit'; break; } // contact / end of the visible floor
      const growing = widths.length > 3 && best.ws > 1.6 * Math.max(w, widths.slice(0, 3).reduce((a, b) => a + b, 0) / 3);
      const pen = Math.max(best.shadow, jointPenalty, growing ? .6 : 0);
      const pass = best.color >= policy.minColor && best.edge >= policy.minEdge && best.width >= policy.minWidth && pen < policy.maxPenalty;
      if (trace) trace.push([Math.round(bx), Math.round(by), +best.color.toFixed(2), +best.edge.toFixed(2), +best.width.toFixed(2), best.ws, best.shadow, pass ? 1 : 0]);
      if (pass) {
        fails = 0; accepted.push(best.inner.filter((i) => i >= 0)); widths.push(best.ws);
        // Adaptive reference: the structure may darken / lose its highlight along its length (slow update,
        // bounded drift from the seed colour so it cannot walk into the floor colour).
        const mi = meanLab(best.inner);
        if (mi && dE(mi, ref0) < 25) for (let c = 0; c < 3; c++) ref[c] = .85 * ref[c] + .15 * mi[c];
        sums.color += best.color; sums.edge += best.edge; sums.width += best.width; sums.shadow = Math.max(sums.shadow, best.shadow);
        // smooth the tangent with the actual displacement
        const mxv = .8 * tx + .2 * (bx - cx), myv = .8 * ty + .2 * (by - cy), nn = Math.hypot(mxv, myv); tx = mxv / nn; ty = myv / nn;
        // re-centre on the middle of the detected structure run (tracks a slightly curved / offset leg)
        cx = bx + -ty * clamp(best.mid * .5, -1, 1); cy = by + tx * clamp(best.mid * .5, -1, 1);
      } else { fails++; cx = bx; cy = by; if (fails >= policy.failRun) { stop = 'evidence-lost'; break; } }
    }
    // Trailing failed slices are not part of the recovery.
    const nAcc = accepted.length, steps = nAcc + fails;
    const m = nAcc ? { color: sums.color / nAcc, edge: sums.edge / nAcc, width: sums.width / nAcc } : { color: 0, edge: 0, width: 0 };
    const continuity = nAcc / Math.max(1, Math.min(tried, nAcc + fails));
    const penalty = Math.max(sums.shadow, jointPenalty);
    const H = policy.high, M = policy.medium;
    // bridgeGap: a short gap between two seed parts, every slice consistent, reconnects the structure.
    const bridged = stop === 'bridge-to-seed' && nAcc >= 1 && fails === 0 && nAcc <= Math.max(3 * k, w) && m.color >= H.color && m.edge >= M.edge && penalty < H.penalty;
    const confidence = bridged ? 'HIGH' : nAcc >= H.minSteps * k && continuity >= H.continuity && m.edge >= H.edge && m.color >= H.color && m.width >= H.width && penalty < H.penalty ? 'HIGH'
      : nAcc >= M.minSteps * k && m.edge >= M.edge && m.color >= M.color && penalty < policy.maxPenalty ? 'MEDIUM' : 'LOW';
    const value = confidence === 'HIGH' ? 255 : confidence === 'MEDIUM' ? 127 : 0;
    let pixels = 0;
    for (const sl of accepted) for (const i of sl) {
      if (!coverage[i] || S[i]) continue;
      if (value) { if (value > added[i]) { added[i] = value; pixels++; } } else rejected[i] = 255;
    }
    results.push({ x: e.x, y: e.y, tx: +e.tx.toFixed(3), ty: +e.ty.toFixed(3), widthSrcPx: +(w / k).toFixed(1), structureLengthSrcPx: +(len / k).toFixed(1),
      maxLengthSrcPx: +(Lmax / k).toFixed(1), stepsAccepted: nAcc, stop, confidence, addedPixels: pixels,
      scores: { continuity: +continuity.toFixed(2), color: +m.color.toFixed(2), edge: +m.edge.toFixed(2), width: +m.width.toFixed(2), shadowPenalty: +sums.shadow.toFixed(2), jointPenalty: +jointPenalty.toFixed(2) },
      trace, corridor: [[e.x, e.y], [Math.round(e.x + e.tx * Lmax), Math.round(e.y + e.ty * Lmax)]], end: [Math.round(cx), Math.round(cy)] });
  }
  phases.localSearch = Math.round(performance.now() - tSearch);

  // ---- FUSION / MERGE -------------------------------------------------------------------------------------
  const tMerge = performance.now();
  let high = 0, medium = 0;
  for (let i = 0; i < n; i++) {
    if (added[i] === 255) { out[i] = 255; high++; } else if (added[i] === 127) { out[i] = Math.max(out[i], 127); medium++; }
  }
  phases.merge = Math.round(performance.now() - tMerge);
  phases.total = Math.round(performance.now() - t0);
  const counts = results.reduce((o, r) => (o[r.confidence || r.status] = (o[r.confidence || r.status] || 0) + 1, o), {});
  return { seed: out, added, rejected, endpoints: results, stats: { mode: 'seed-recovery-v1', ms: performance.now() - t0, phases, endpoints: results.length, tipsBeforeNms: tips.length, counts, highPixels: high, mediumPixels: medium, rasterPerSourcePx: +k.toFixed(4) } };
}

/** Flag: URL ?seedrecovery=1|0 overrides; else the backend stamps scene.seedRecoveryPolicy (PPAI_FOREGROUND_SEED_RECOVERY_V1). */
export function seedRecoveryEnabled(scene) {
  const q = diagnosticParam('seedrecovery'); // dev=1 on a loopback host only (dev-flags.js)
  if (q === '1') return true;
  if (q === '0') return false;
  return scene?.seedRecoveryPolicy === 'v1';
}
