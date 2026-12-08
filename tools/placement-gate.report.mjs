/** Placement Engine V1 — run the REAL front gate (normalizeScene -> installMetricProjection ->
 * geometry validation -> projective gate) on CURRENT and NEW SceneData of every scene.
 *   node tools/placement-gate.report.mjs  ->  review/placement-engine-v1/gates.json
 */
import fs from 'node:fs';
import {normalizeScene} from '../web/scene/schema.js';

const base = 'review/placement-engine-v1/scenes';
const out = {};
for (const file of fs.readdirSync(`${base}/current`).filter(f => f.endsWith('.json')).sort()) {
  const id = file.replace(/\.json$/, '');
  out[id] = {};
  for (const kind of ['current', 'new']) {
    const raw = JSON.parse(fs.readFileSync(`${base}/${kind}/${file}`, 'utf8'));
    if (!raw) { out[id][kind] = {scene: false}; continue; }
    try {
      const s = normalizeScene(raw);
      const v = s.geometryValidation || {};
      const fp = s.floorPlacement;
      out[id][kind] = {
        renders: v.status !== 'failed' && !s.floorZones.every(z => z.plane.projection?.status === 'NEEDS_MANUAL_GEOMETRY' && !z.projectiveOnly),
        status: v.status, decision: v.decision, reasons: v.reasons, failures: (v.zones || []).flatMap(z => z.failures || []),
        projection: s.floorZones.map(z => z.plane.projection?.status), projectiveOnly: s.floorZones.some(z => z.projectiveOnly),
        placement: fp ? {status: fp.status, source: fp.source, perspective: fp.perspectiveConfidence, scale: fp.scaleConfidence,
          boundary: fp.floorBoundaryConfidence, cameraPhysical: fp.cameraPhysicalConfidence, decision: fp.diagnostics?.decision} : null,
      };
    } catch (e) { out[id][kind] = {error: String(e.message || e)}; }
  }
}
fs.writeFileSync('review/placement-engine-v1/gates.json', JSON.stringify(out, null, 1));
for (const [id, r] of Object.entries(out)) {
  const c = r.current, n = r.new;
  console.log(id.padEnd(24), 'CURRENT', String(c.renders).padEnd(5), (c.decision || c.error || '-').padEnd(22), '| NEW', String(n.renders).padEnd(5),
    (n.decision || n.error || '-').padEnd(22), n.placement ? `${n.placement.status}/${n.placement.source}` : '', (n.reasons || []).filter(x => /PHYSICAL|architect|scale|foreground/.test(x)).join(','));
}
