/**
 * Diagnostic URL parameters: the single gate for the visualiser front end
 * (web/** and tools/product-concept.html).
 *
 * A DIAGNOSTIC parameter (dev=1 itself, api=, renderer=legacy, presentation=legacy, placement=previous,
 * canonicalplacement=0, calibration=v1, fineocclusion, occlusionhalo, seeddecon, seedrecovery, realism,
 * material / mr / finish / micro / productfinish / materialassets / acquisitionindex / mrdebug / share /
 * separation / sep, textureSize, perf, prefetch, revue, atimeout, ptimeout, initialProduct) changes
 * behaviour only with `?dev=1` AND a page served on a loopback host. Everywhere else (public domain, LAN
 * address, tunnel) it reads as absent, in both directions (`=0` / `=off` included): the server flags
 * (PPAI_*, stamped into SceneData) remain the only source of truth.
 *
 * Not diagnostics, deliberately public: the retailer embed and share links read by web/integration/
 * (retailerId, catalogId, locale, mode, parentOrigin checked against the deployment registry, productId,
 * roomId, angle, telemetry=0) and the phone-transfer token in the URL fragment (web/product/phone-upload.js).
 * Internal tools served only by the dev server (tools/annotate.html, ...) are outside this rule.
 *
 * Two classic scripts cannot import this module and repeat the host list: the `DEV` expression of
 * tools/product-concept.html (it must run before any module) and the http-on-loopback check of
 * web/integration/widget.js (third-party loader). tools/security-flags.check.mjs proves both equal to
 * LOOPBACK_HOSTS / devDiagnosticsAllowed(); change them together.
 *
 * Hosts are compared EXACTLY, after the browser URL parser has normalised them (lower case, IPv4
 * numeric forms such as 0x7f000001 -> 127.0.0.1, IPv6 in brackets). No substring or suffix test:
 * `localhost.evil.example`, `127.0.0.1.nip.io`, `localhost.` or `foo.localhost` are NOT loopback here.
 */
export const LOOPBACK_HOSTS = Object.freeze(['localhost', '127.0.0.1', '[::1]']);

/** `hostname` as given by `URL#hostname` / `location.hostname`. */
export function isLoopbackHost(hostname) {
  return typeof hostname === 'string' && LOOPBACK_HOSTS.includes(hostname.toLowerCase());
}

/** An absolute http(s) URL without credentials, parsed by the platform parser; otherwise null. */
export function parseHttpUrl(value) {
  if (typeof value !== 'string' || value === '') return null;
  try {
    const url = new URL(value);
    if (url.protocol !== 'http:' && url.protocol !== 'https:') return null;
    if (url.username || url.password) return null;
    return url;
  } catch {
    return null;
  }
}

function pageLocation(loc) {
  return loc || (typeof location !== 'undefined' ? location : null);
}

/** True only for `?dev=1` on a loopback host. `loc` = {hostname, search}; defaults to the page. */
export function devDiagnosticsAllowed(loc) {
  const l = pageLocation(loc);
  if (!l) return false;
  try {
    return isLoopbackHost(l.hostname) && new URLSearchParams(l.search || '').get('dev') === '1';
  } catch {
    return false;
  }
}

/** The page query when diagnostics are allowed, otherwise an EMPTY query (every parameter absent). */
export function diagnosticQuery(loc) {
  const l = pageLocation(loc);
  if (!devDiagnosticsAllowed(l)) return new URLSearchParams();
  try {
    return new URLSearchParams(l.search || '');
  } catch {
    return new URLSearchParams();
  }
}

/** A diagnostic parameter, or null when diagnostics are not allowed on this page. */
export function diagnosticParam(name, loc) {
  const l = pageLocation(loc);
  if (!devDiagnosticsAllowed(l)) return null;
  try {
    return new URLSearchParams(l.search || '').get(name);
  } catch {
    return null;
  }
}
