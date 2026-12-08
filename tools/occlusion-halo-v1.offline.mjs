/** Occlusion Halo V1 — offline replay of the real edge policies on the dumped inputs (DEV only).
 *   node tools/occlusion-halo-v1.offline.mjs [scene ...]  [--halo='{"outThin":1,...}']
 * Inputs: review/occlusion-halo-v1/inputs/<scene>/ (tools/occlusion-halo-v1.dump.mjs).
 * Variants: A Conservative, B Fine, C Conservative + halo, D Fine + halo. Same seed for all.
 * Writes review/occlusion-halo-v1/offline/<scene>/<variant>-{alpha,confirmed,trimap,plate}.u8 + stats.json.
 */
import fs from 'node:fs';
import path from 'node:path';
import {buildConservativeOcclusion} from '../web/scene/conservative-occlusion.js';
import {buildFineOcclusion, HALO_POLICY} from '../web/scene/fine-occlusion.js';

const IN = process.env.PPAI_HALO_IN || 'review/occlusion-halo-v1/inputs', OUT = process.env.PPAI_HALO_OUT || 'review/occlusion-halo-v1/offline';
const argv = process.argv.slice(2), haloArg = argv.find(a => a.startsWith('--halo='));
const halo = {...HALO_POLICY, ...(haloArg ? JSON.parse(haloArg.slice(7)) : {})};
const ids = argv.filter(a => !a.startsWith('--'));
const scenes = ids.length ? ids : fs.readdirSync(IN);
const read = (d, k) => { const f = path.join(d, `${k}.u8`); return fs.existsSync(f) ? new Uint8ClampedArray(fs.readFileSync(f)) : null; };
const report = {};
for (const id of scenes) {
  const d = path.join(IN, id), meta = JSON.parse(fs.readFileSync(path.join(d, 'meta.json'), 'utf8'));
  const {width, height, sourceWidth, sourceHeight} = meta;
  const coarse = read(d, 'coarse'), refined = read(d, 'refined'), rug = read(d, 'rug'), lowConfidence = read(d, 'lowConfidence'), coverage = read(d, 'coverage'), rgba = read(d, 'rgba');
  const common = {coarse, refined, rug, coverage, rgba, width, height, sourceWidth, sourceHeight};
  const dest = path.join(OUT, id); fs.mkdirSync(dest, {recursive: true});
  const out = {};
  const run = (name, fn) => {
    const t = performance.now(), r = fn(), ms = performance.now() - t;
    fs.writeFileSync(path.join(dest, `${name}-alpha.u8`), r.merged);
    fs.writeFileSync(path.join(dest, `${name}-confirmed.u8`), r.confirmed);
    if (r.trimap) fs.writeFileSync(path.join(dest, `${name}-trimap.u8`), r.trimap);
    if (r.seed) fs.writeFileSync(path.join(dest, `${name}-seed.u8`), r.seed);
    if (r.decontaminated) {
      const plate = new Uint8ClampedArray(r.decontaminated);
      for (let i = 0; i < r.confirmed.length; i++) if (r.confirmed[i] >= 250) { const p = 4 * i; plate[p] = rgba[p]; plate[p + 1] = rgba[p + 1]; plate[p + 2] = rgba[p + 2]; }
      fs.writeFileSync(path.join(dest, `${name}-plate.u8`), plate);
    }
    out[name] = {ms: +ms.toFixed(1), halo: r.stats?.halo || null, edgePixels: r.stats?.edgePixels ?? null};
  };
  run('A', () => buildConservativeOcclusion({...common, lowConfidence}));
  run('B', () => buildFineOcclusion({...common}));
  // Halo gate: only an EXPLICIT confidence < .6 is low (every automatic occluder has confidence null here).
  run('C', () => buildConservativeOcclusion({...common, lowConfidence, halo, haloLowConfidence: null}));
  run('D', () => buildFineOcclusion({...common, halo, lowConfidence: null}));
  const dumped = read(d, 'occlusion');
  if (dumped) { const a = new Uint8Array(fs.readFileSync(path.join(dest, 'A-alpha.u8'))); let diff = 0; for (let i = 0; i < a.length; i++) if (a[i] !== dumped[i]) diff++; out.sanityA_vs_browser = diff; }
  report[id] = out;
  console.log(id, JSON.stringify(out));
}
fs.writeFileSync(path.join(OUT, 'stats.json'), JSON.stringify({halo, report}, null, 1));
