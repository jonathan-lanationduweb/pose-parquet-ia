import { diagnosticQuery } from './dev-flags.js';

/** Material Assets V1 — which REAL material asset a product has (flag PPAI_MATERIAL_ASSETS_V1, OFF).
 *
 * Reads the compact index built by scripts/build_material_assets_v1.py
 * (web/data/material-assets-v1/runtime.json; the full contract is manifest.json).
 * This layer never generates pixels. It tells the renderer:
 *   - the product's best real source (sourceKind, confidences, true detail);
 *   - whether the albedo actually drawn is that own asset or the current fallback;
 *   - microNormalScale: attenuation of the micro-normal proxy when the albedo's fine
 *     detail is NOT trustworthy (upsampled ambiance crop / thumbnail), so JPEG blocks
 *     and resampling never become relief. Colour, roughness, F0, D2 stay untouched.
 */
export const MATERIAL_ASSETS_VERSION = 'material-assets-v1';
export const LOW_QUALITY_FLAG = 'LOW_QUALITY_MATERIAL_ASSET';
const KINDS = ['MANUFACTURER_TEXTURE', 'CONTROLLED_PRODUCT_TEXTURE', 'OFFICIAL_PRODUCT_TEXTURE', 'OFFICIAL_PRODUCT_PHOTO_DERIVABLE', 'DERIVED_COLOR_ATLAS',
  'REPRESENTATIVE_TEXTURE', 'THUMBNAIL_ONLY', 'NO_USABLE_ASSET'];
const CONF = ['HIGH', 'MEDIUM', 'LOW'];
const indexes = new Map();

/** Validates and expands the compact runtime index. Bad entries are dropped (=> fallback), never trusted. */
export function parseMaterialAssetsIndex(raw) {
  if (!raw || raw.version !== MATERIAL_ASSETS_VERSION || typeof raw.assets !== 'object') return {version: null, assets: {}};
  const assets = {};
  for (const [id, r] of Object.entries(raw.assets)) {
    if (!r || !KINDS.includes(r.k) || !CONF.includes(r.a) || !CONF.includes(r.d) || typeof r.h !== 'string') continue;
    const m = Number(r.m);
    assets[id] = {
      version: MATERIAL_ASSETS_VERSION, productId: id, hash: r.h, sourceKind: r.k, assetConfidence: r.a, detailConfidence: r.d,
      microNormalScale: Number.isFinite(m) && m > 0 && m <= 1 ? m : 1, fallback: r.f !== false || !r.u,
      sourceWidth: r.sw ?? null, sourceHeight: r.sh ?? null, realSourceVariants: r.v ?? 0,
      albedo: r.u ? {url: r.u, sha: r.s, fileWidth: r.fw, fileHeight: r.fh, trueDetailWidth: r.tw, trueDetailHeight: r.th,
        truePxPerMm: r.p, effectivePixelsPerBoardWidth: r.bw} : null,
    };
  }
  return {version: MATERIAL_ASSETS_VERSION, assets};
}

/** One fetch per URL; a failure gives an empty index (every product falls back). */
export function loadMaterialAssetsIndex(url, fetchImpl = globalThis.fetch) {
  if (!indexes.has(url)) indexes.set(url, fetchImpl(url, {cache: 'no-cache'})
    .then(r => (r.ok ? r.json() : null)).then(parseMaterialAssetsIndex).catch(() => parseMaterialAssetsIndex(null)));
  return indexes.get(url);
}

/** Always returns a usable descriptor: unknown products are an explicit, flagged fallback. */
export function resolveMaterialAsset(index, productId) {
  const a = productId && index?.assets?.[productId];
  if (a) return {...a, flags: a.fallback || a.assetConfidence === 'LOW' ? [LOW_QUALITY_FLAG] : []};
  return {version: MATERIAL_ASSETS_VERSION, productId: productId || null, hash: 'none', sourceKind: 'NO_USABLE_ASSET',
    assetConfidence: 'LOW', detailConfidence: 'LOW', microNormalScale: 1, fallback: true, albedo: null, realSourceVariants: 0,
    flags: [LOW_QUALITY_FLAG], reason: 'not-in-index'};
}

/** Cache identity: a changed asset (hash) invalidates; same product in another scene reuses it. */
export const materialAssetKey = a => (a ? `${a.version}|${a.productId}|${a.hash}` : 'none');

/** Which albedo the renderer really draws, and the micro-normal scale that goes with it. */
export function albedoInUse(asset, material) {
  if (!asset) return {albedo: 'current', microNormalScale: 1};
  const atlasUrl = String(material?.atlas?.url || '');
  if (!asset.fallback && asset.albedo && atlasUrl.split('?')[0].endsWith(asset.albedo.url))
    return {albedo: 'own-atlas', microNormalScale: asset.microNormalScale};
  if (!asset.fallback && asset.albedo)  // declared own atlas not loaded (not served): keep the current material, say it
    return {albedo: 'current-fallback', warning: 'OWN_ATLAS_NOT_LOADED', microNormalScale: material?.atlas ? asset.microNormalScale : 1};
  return {albedo: 'current-fallback', microNormalScale: 1};
}

/** Material Data Acquisition V1: index of acquired (reviewed) materials, or null when not requested.
 * Albedo swap is PAGE-level (?materialassets=1): materials are chosen before any photo analysis.
 * Dev only: ?acquisitionindex=<path relative to web/> points to another index (dry runs).
 * Security 02: both parameters are diagnostics: honoured only with ?dev=1 on a loopback host (dev-flags.js).
 * `loc` = {hostname, search}; defaults to the page. */
export function acquiredIndexPath(loc) {
  const q = diagnosticQuery(loc);
  if (q.get('materialassets') !== '1') return null;
  const alt = q.get('acquisitionindex');
  if (alt && /^(\.\.\/)?[\w\-/]+\.json$/.test(alt) && !alt.slice(3).includes('..')) return alt;
  return 'data/material-acquisition-v1/index.json';
}

/** Validated acquisitions -> entries in the exact-material loader format. */
export function acquiredEntries(index) {
  if (!index || index.contract !== 'material-data-acquisition/1') return [];
  return Object.entries(index.products || {})
    .filter(([, e]) => e && e.status === 'VALIDATED' && typeof e.definition === 'string')
    .map(([id, e]) => [id, {materialFidelity: e.sourceType === 'LEGACY_PRODUCT_PHOTO' ? 'legacy-acquired' : 'controlled',
      definition: e.definition, pattern: e.pattern || 'lames', widthMm: e.widthMm, lengthMm: e.lengthMm}]);
}

/** Screen pixels per metre of floor at image point (x,y), from the image->floor homography (row-major 3x3). */
export function screenPixelsPerMeter(H, x, y) {
  const f = (u, v) => { const w = H[6] * u + H[7] * v + H[8]; return [(H[0] * u + H[1] * v + H[2]) / w, (H[3] * u + H[4] * v + H[5]) / w]; };
  const p = f(x, y), px = f(x + 1, y), py = f(x, y + 1);
  const det = Math.abs((px[0] - p[0]) * (py[1] - p[1]) - (px[1] - p[1]) * (py[0] - p[0]));
  return det > 0 && Number.isFinite(det) ? 1 / Math.sqrt(det) : null;
}
