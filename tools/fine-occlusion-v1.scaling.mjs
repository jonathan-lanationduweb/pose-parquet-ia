// Fine Occlusion V1 — run the pure module on raw dumps (resolution-scaling benchmark).
//   node tools/fine-occlusion-v1.scaling.mjs <dir>   (dir: rgba.bin seed.bin cov.bin size.txt -> merged.bin, stats.json)
import fs from 'node:fs';
import path from 'node:path';
import { buildFineOcclusion } from '../web/scene/fine-occlusion.js';
const dir = process.argv[2];
const [w, h, sw, sh] = fs.readFileSync(path.join(dir, 'size.txt'), 'utf8').trim().split(/\s+/).map(Number);
const read = (f) => new Uint8ClampedArray(fs.readFileSync(path.join(dir, f)));
const seed = read('seed.bin');
const r = buildFineOcclusion({ coarse: seed, refined: seed, rug: null, coverage: read('cov.bin'), rgba: read('rgba.bin'), width: w, height: h, sourceWidth: sw, sourceHeight: sh });
fs.writeFileSync(path.join(dir, 'merged.bin'), r.merged);
fs.writeFileSync(path.join(dir, 'stats.json'), JSON.stringify({ ms: Math.round(r.stats.ms), edgePixels: r.stats.edgePixels, componentCounts: r.stats.componentCounts, thin: r.components.filter((c) => c.kind === 'THIN').map((c) => c.thicknessSrcPx) }));
