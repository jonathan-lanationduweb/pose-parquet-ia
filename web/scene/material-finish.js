/** Material Finish V1 — product finish data -> optical response (flag PPAI_MATERIAL_FINISH_V1).
 *
 * Built ONLY from fields that exist in the Premibel catalogue:
 *   finish : 'verni' | 'huile' | 'brut'            (coating)
 *   aspect : comma list of 'Mat' | 'Satiné' | 'Brillant' (sheen) and
 *            'Brossé' | 'Vieilli' | 'Fumé' | 'Tramé'   (surface/colour, NOT sheen)
 * Nothing is invented: an explicit sheen word wins, the coating alone gives a weaker
 * hint, and a varnish with no sheen word falls back to SATIN (flagged as fallback).
 * Roughness is perceptual GGX roughness (alpha = r²); F0 stays dielectric.
 * Brossé / Vieilli / Fumé / Tramé are recorded but change nothing optical in V1
 * (anisotropy and micro-normal are frozen in this lot).
 */
export const FINISH_CATEGORIES = {
  VARNISH_GLOSS: {roughness: .30, specF0: .045, label: 'verni brillant'},
  VARNISH_SATIN: {roughness: .50, specF0: .040, label: 'verni satiné'},
  VARNISH_MATTE: {roughness: .70, specF0: .035, label: 'verni mat'},
  OIL_SATIN: {roughness: .58, specF0: .035, label: 'huilé satiné'},
  OIL_MATTE: {roughness: .76, specF0: .035, label: 'huilé mat'},
  RAW: {roughness: .86, specF0: .035, label: 'brut'},
  UNKNOWN: {roughness: .50, specF0: .040, label: 'inconnue → SATIN (repli)'},
};
export const ROUGHNESS_BOUNDS = [.2, .9];
const fold = s => String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();

/** @returns {{category:string, roughness:number, specF0:number, confidence:'high'|'medium'|'low',
 *   fallback:boolean, coating:string|null, sheen:string|null, surfaceTokens:string[], raw:{finish:any,aspect:any}}} */
export function normalizeFinish(data) {
  const raw = {finish: data?.finish ?? null, aspect: data?.aspect ?? null};
  const coat = fold(raw.finish), tokens = fold(raw.aspect).split(/[,;/]+/).map(t => t.trim()).filter(Boolean);
  const coating = coat.startsWith('vern') || coat.startsWith('verni') ? 'varnish' : coat.startsWith('huil') ? 'oil' : coat.startsWith('brut') ? 'raw' : null;
  const sheen = tokens.includes('brillant') ? 'gloss' : tokens.some(t => t.startsWith('satin')) ? 'satin' : tokens.includes('mat') ? 'matte' : null;
  const surfaceTokens = tokens.filter(t => !['brillant', 'mat'].includes(t) && !t.startsWith('satin'));
  let category, confidence;
  if (coating === 'raw') { category = 'RAW'; confidence = 'medium'; }
  else if (coating === 'oil') { category = sheen === 'satin' || sheen === 'gloss' ? 'OIL_SATIN' : 'OIL_MATTE'; confidence = sheen ? 'high' : 'medium'; }
  else if (sheen) { category = {gloss: 'VARNISH_GLOSS', satin: 'VARNISH_SATIN', matte: 'VARNISH_MATTE'}[sheen]; confidence = coating ? 'high' : 'medium'; }
  else { category = 'UNKNOWN'; confidence = 'low'; }
  const c = FINISH_CATEGORIES[category];
  const roughness = Math.min(ROUGHNESS_BOUNDS[1], Math.max(ROUGHNESS_BOUNDS[0], c.roughness));
  return {category, roughness, specF0: c.specF0, confidence, fallback: category === 'UNKNOWN', coating, sheen, surfaceTokens, raw};
}
