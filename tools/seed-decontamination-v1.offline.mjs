/** Foreground Seed Decontamination V1 — offline replay of Fine + Halo with/without the decontamination (DEV only).
 *   node tools/seed-decontamination-v1.offline.mjs [scene ...] [--decon='{"bandPx":3,...}']
 * Inputs: review/seed-decontamination-v1/inputs/<scene>/ (tools/occlusion-halo-v1.dump.mjs with
 * PPAI_DUMP_PARAMS='seedrecovery=1&fineocclusion=1&occlusionhalo=1&seeddecon=1': the final configuration).
 * Variants (same seed): A Fine + Halo, B + colour decontamination, C + width regularization,
 * D + structural protection, E = D with the --decon overrides (best). Writes
 * review/seed-decontamination-v1/offline/<scene>/<V>-{alpha,confirmed,trimap,seed,classes}.u8 + stats.json.
 */
import fs from 'node:fs';
import path from 'node:path';
import {buildFineOcclusion, HALO_POLICY, DECON_POLICY} from '../web/scene/fine-occlusion.js';

const IN = process.env.PPAI_DECON_IN || 'review/seed-decontamination-v1/inputs', OUT = process.env.PPAI_DECON_OUT || 'review/seed-decontamination-v1/offline';
const argv = process.argv.slice(2), arg = argv.find(a => a.startsWith('--decon='));
const best = {...DECON_POLICY, ...(arg ? JSON.parse(arg.slice(8)) : {})};
const ids = argv.filter(a => !a.startsWith('--'));
const read = (d, k) => { const f = path.join(d, `${k}.u8`); return fs.existsSync(f) ? new Uint8ClampedArray(fs.readFileSync(f)) : null; };
const report = {};
for (const id of ids.length ? ids : fs.readdirSync(IN)) {
  const d = path.join(IN, id), meta = JSON.parse(fs.readFileSync(path.join(d, 'meta.json'), 'utf8'));
  const common = {coarse: read(d, 'coarse'), refined: read(d, 'refined'), rug: read(d, 'rug'), coverage: read(d, 'coverage'), rgba: read(d, 'rgba'),
    width: meta.width, height: meta.height, sourceWidth: meta.sourceWidth, sourceHeight: meta.sourceHeight, halo: HALO_POLICY, lowConfidence: null};
  const prov = read(d, 'seedProvenance');
  const dest = path.join(OUT, id); fs.mkdirSync(dest, {recursive: true});
  const variants = {
    A: null,
    B: {...DECON_POLICY, width: false, structure: false},
    C: {...DECON_POLICY, width: true, structure: false},
    D: {...DECON_POLICY, width: true, structure: true},
    E: best,
  };
  report[id] = {};
  for (const [name, deconPolicy] of Object.entries(variants)) {
    const t = performance.now();
    const r = buildFineOcclusion({...common, ...(deconPolicy ? {deconPolicy, seedProvenance: prov} : {})});
    const ms = performance.now() - t;
    fs.writeFileSync(path.join(dest, `${name}-alpha.u8`), r.merged);
    fs.writeFileSync(path.join(dest, `${name}-confirmed.u8`), r.confirmed);
    fs.writeFileSync(path.join(dest, `${name}-trimap.u8`), r.trimap);
    fs.writeFileSync(path.join(dest, `${name}-seed.u8`), r.seed);
    if (r.deconClass) fs.writeFileSync(path.join(dest, `${name}-classes.u8`), r.deconClass);
    report[id][name] = {ms: +ms.toFixed(1), decon: r.stats.seedDecontamination ? {...r.stats.seedDecontamination, policy: undefined} : null};
  }
  const dumped = read(d, 'occlusion');
  report[id].sanityA_vs_browser = null;
  if (dumped) { const a = new Uint8Array(fs.readFileSync(path.join(dest, 'A-alpha.u8'))); let diff = 0; for (let i = 0; i < a.length; i++) if (a[i] !== dumped[i]) diff++; report[id].sanityA_vs_browser = diff; }
  console.log(id, JSON.stringify(Object.fromEntries(Object.entries(report[id]).map(([k, v]) => [k, v && v.decon ? {ms: v.ms, cand: v.decon.candidates, keep: v.decon.keep, unk: v.decon.unknown, floor: v.decon.floor, prot: v.decon.protectedAxis, unkParquet: v.decon.unknownToParquet} : v]))));
}
fs.writeFileSync(path.join(OUT, 'stats.json'), JSON.stringify({best, report}, null, 1));
