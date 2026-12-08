/** Photo exfiltration guard — node tools/api-exfil.check.mjs
 * `?api=` may redirect the photo upload ONLY when the page is on a loopback host with ?dev=1, and ONLY
 * towards a bare loopback origin. Everywhere else the API is the page origin. Derived from the Cowork
 * A7 check (cycle 3), extended with more bypass attempts and source-level checks. */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { apiBase } from '../web/product/room-analysis-client.js';
import { isLoopbackHost, devDiagnosticsAllowed, diagnosticParam, parseHttpUrl } from '../web/scene/dev-flags.js';

const sendHost = (base) => { try { return new URL(`${base}/v1/analyze-room`).hostname; } catch { return 'INVALID'; } };
const okHost = (h) => h === 'INVALID' || isLoopbackHost(h);
const enc = encodeURIComponent;
let checks = 0;
const eq = (a, b, m) => { assert.equal(a, b, m); checks++; };

// 0. Primitive: exact host comparison, no substring / suffix logic.
for (const h of ['localhost', 'LOCALHOST', '127.0.0.1', '[::1]']) { assert.ok(isLoopbackHost(h), h); checks++; }
for (const h of ['localhost.', 'foo.localhost', 'localhost.evil.example', '127.0.0.1.evil.example', '127.0.0.1.nip.io', '127.0.0.2',
  '0.0.0.0', '[::ffff:7f00:1]', '[::ffff:127.0.0.1]', '::1', '', ' localhost', 'localhost ', null, undefined, 42, {}])
  { assert.equal(isLoopbackHost(h), false, String(h)); checks++; }
eq(parseHttpUrl('http://user:pw@127.0.0.1:8001'), null, 'credentials refused');
eq(parseHttpUrl('ftp://127.0.0.1'), null, 'non-http refused');
eq(parseHttpUrl('//127.0.0.1:8001'), null, 'protocol-relative refused');

// 1. Non-loopback page: api= is always ignored, even with dev=1 and even towards loopback.
const PUBLIC_PAGES = ['https://pose-parquet.com', 'https://abc-def.trycloudflare.com', 'http://192.168.1.20:8000', 'http://127.0.0.1.nip.io:8000',
  'http://localhost.:8000', 'http://foo.localhost:8000', 'http://[::ffff:7f00:1]:8000', 'http://0.0.0.0:8000', 'http://localhost.evil.example',
  'http://127.0.0.1.evil.example:8000', 'http://10.0.0.5', 'http://[fe80::1]:8000', 'https://EVIL.example'];
for (const page of PUBLIC_PAGES)
  for (const api of ['https://evil.example', 'http://evil.example', 'http://127.0.0.1:8001', 'http://localhost:8001', 'http://[::1]:8001'])
    eq(apiBase({ search: `?dev=1&api=${enc(api)}`, origin: page, dev: true }), new URL(page).origin, `${page} api=${api}`);

// 2. Loopback page + dev=1: every non-loopback (or non-bare) target is refused -> page origin.
const EVIL = [
  // plain / scheme / case / ports
  'https://evil.example', 'http://evil.example', 'https://evil.example:8443', 'HTTP://EVIL.EXAMPLE', 'hTtPs://Evil.Example:443',
  // look-alike loopback names
  'http://localhost.evil.example', 'http://127.0.0.1.evil.example', 'http://localhost.:8001', 'http://foo.localhost:8001',
  'http://127.0.0.1.nip.io:8001', 'http://127.0.0.1.sslip.io:8001', 'http://127.0.0.2:8001', 'http://0:8001', 'http://0.0.0.0:8001',
  // userinfo tricks
  'http://127.0.0.1@evil.example', 'http://localhost:x@evil.example', 'http://user:pass@127.0.0.1:8001', 'http://127.0.0.1:8001@evil.example',
  'http://evil.example@127.0.0.1:8001', 'http://%31%32%37.0.0.1@evil.example',
  // fragment / query / backslash / path tricks
  'http://evil.example#@127.0.0.1', 'http://evil.example?@127.0.0.1', 'http://evil.example\\@127.0.0.1', 'http://127.0.0.1:8001\\@evil.example',
  'http://127.0.0.1:8001/x', 'http://127.0.0.1:8001/?next=http://evil.example', 'http://127.0.0.1:8001#evil', 'http://127.0.0.1:8001/redirect?to=https://evil.example',
  'http://127.0.0.1:8001/..//evil.example',
  // IPv6
  'http://[::ffff:7f00:1]:8001', 'http://[::ffff:127.0.0.1]:8001', 'http://[0:0:0:0:0:0:0:1]:8001x', 'http://[::1].evil.example',
  // protocol-relative / relative / other schemes
  '//evil.example', '///evil.example', '\\\\evil.example', 'evil.example', '/relative', 'data:text/plain,x', 'javascript:alert(1)',
  'file:///etc/passwd', 'ws://127.0.0.1:8001', 'blob:http://127.0.0.1:8001/x',
  // encoding / unicode
  'http://evil%2Eexample', 'http://127.0.0.1%40evil.example', 'http%3A%2F%2Fevil.example', 'http://evil。example', 'http://ｅｖｉｌ.example',
  // whitespace / control / malformed
  ' http://evil.example', 'http://evil.example ', 'http://evil.example\n', '\thttp://evil.example', 'http://', 'http:', 'http://:8001',
  'http://[::1', 'http://127.0.0.1:99999', '', ' ',
];
for (const page of ['http://localhost:8000', 'http://127.0.0.1:8000', 'http://[::1]:8000'])
  for (const api of EVIL) {
    const b = apiBase({ search: `?dev=1&api=${enc(api)}`, origin: page, dev: true });
    eq(b, page, `${page} api=${JSON.stringify(api)} -> ${b}`);
  }
// Double encoding: the parameter value stays encoded once decoded -> not a URL -> refused.
eq(apiBase({ search: `?dev=1&api=${enc(enc('http://evil.example'))}`, origin: 'http://127.0.0.1:8000', dev: true }), 'http://127.0.0.1:8000', 'double encoding');
// Raw (unencoded) query forms that a link could carry.
for (const raw of ['?dev=1&api=http://evil.example', '?dev=1&api=//evil.example', '?dev=1&api=http://127.0.0.1@evil.example',
  '?dev=1&api=http://evil.example%23@127.0.0.1', '?dev=1&api=http%3A%2F%2Fevil.example', '?dev=1&api=http://evil.example&api=http://127.0.0.1:8001'])
  eq(apiBase({ search: raw, origin: 'http://127.0.0.1:8000', dev: true }), 'http://127.0.0.1:8000', raw);
// Duplicate parameters: the first one wins and is validated.
eq(apiBase({ search: '?dev=1&api=http://evil.example&api=http://127.0.0.1:8001', origin: 'http://127.0.0.1:8000', dev: true }), 'http://127.0.0.1:8000', 'duplicate');

// 3. Nominal DEV path kept: loopback -> loopback (returned as the parser's origin).
eq(apiBase({ search: '?api=http://127.0.0.1:8001', origin: 'http://127.0.0.1:8000', dev: true }), 'http://127.0.0.1:8001', 'loopback->loopback');
eq(apiBase({ search: '?api=http://127.0.0.1:8001/', origin: 'http://127.0.0.1:8000', dev: true }), 'http://127.0.0.1:8001', 'trailing slash');
eq(apiBase({ search: '?api=http://localhost:8001', origin: 'http://127.0.0.1:8000', dev: true }), 'http://localhost:8001', 'localhost target');
eq(apiBase({ search: '?api=http://LOCALHOST:8001', origin: 'http://127.0.0.1:8000', dev: true }), 'http://localhost:8001', 'case normalised');
eq(apiBase({ search: '?api=http://[::1]:8001', origin: 'http://localhost:8000', dev: true }), 'http://[::1]:8001', 'IPv6 loopback');
eq(apiBase({ search: '?api=http://0x7f000001:8001', origin: 'http://127.0.0.1:8000', dev: true }), 'http://127.0.0.1:8001', 'numeric IPv4 -> 127.0.0.1');
eq(apiBase({ search: '?api=http://127.0.0.1:8001', origin: 'http://127.0.0.1:8000', dev: false }), 'http://127.0.0.1:8000', 'dev=false ignores api');
// 4. Page origin fallbacks (unchanged behaviour).
eq(apiBase({}), 'http://127.0.0.1:8000', 'default');
eq(apiBase({ origin: 'null' }), 'http://127.0.0.1:8000', 'file:// page');
eq(apiBase({ origin: 'https://pose-parquet.com' }), 'https://pose-parquet.com', 'public page, no param');
eq(apiBase({ origin: 'http://127.0.0.1:8000/' }), 'http://127.0.0.1:8000', 'trailing slash on origin');

// 5. Property: whatever api= is accepted, the final upload host is loopback (deterministic fuzz).
let seed = 7; const rnd = (n) => { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed % n; };
const parts = ['http://', 'https://', '//', '127.0.0.1', 'localhost', '[::1]', 'evil.com', '@', '#', '?', '\\', ':', '%40', '%2F', '%2E', '.', '1', '8001',
  ' ', '\t', '\n', '。', '/', '[', ']', 'x@', 'LOCALHOST', '0x7f000001'];
for (const page of ['http://127.0.0.1:8000', 'https://pose-parquet.com'])
  for (let i = 0; i < 100000; i++) {
    let s = parts[rnd(3)]; for (let k = 1 + rnd(7); k; k--) s += parts[rnd(parts.length)];
    const b = apiBase({ search: `?dev=1&api=${enc(s)}`, origin: page, dev: true });
    if (page.startsWith('https://pose')) assert.equal(b, page, `public fuzz ${JSON.stringify(s)} -> ${b}`);
    else assert.ok(okHost(sendHost(b)), `fuzz ${JSON.stringify(s)} -> ${b}`);
    checks++;
  }

// 6. Page-level DEV gate and the shared diagnostic primitive.
eq(devDiagnosticsAllowed({ hostname: 'abc.trycloudflare.com', search: '?dev=1' }), false, 'tunnel');
eq(devDiagnosticsAllowed({ hostname: '192.168.1.20', search: '?dev=1' }), false, 'LAN');
eq(devDiagnosticsAllowed({ hostname: 'localhost.evil.example', search: '?dev=1' }), false, 'look-alike');
eq(devDiagnosticsAllowed({ hostname: '127.0.0.1', search: '?dev=1' }), true, 'loopback');
eq(devDiagnosticsAllowed({ hostname: '127.0.0.1', search: '?dev=0' }), false, 'dev=0');
eq(diagnosticParam('api', { hostname: 'pose-parquet.com', search: '?dev=1&api=x' }), null, 'param hidden on public host');
eq(diagnosticParam('api', { hostname: 'localhost', search: '?dev=1&api=x' }), 'x', 'param visible on loopback');

// 7. Source-level guards that Node cannot execute (classic script, fetch options).
const html = fs.readFileSync(new URL('./product-concept.html', import.meta.url), 'utf8');
assert.match(html, /const DEV = \(\(\) => \{\s*try \{\s*return \['localhost', '127\.0\.0\.1', '\[::1\]'\]\.includes\(window\.location\.hostname\.toLowerCase\(\)\)\s*&& new URLSearchParams\(window\.location\.search\)\.get\('dev'\) === '1';/,
  'DEV gate must require a loopback host'); checks++;
assert.ok(!/\r?\n(?<!\r\n)/.test(html.replace(/\r\n/g, '')), 'product-concept.html stays CRLF'); checks++;
const client = fs.readFileSync(new URL('../web/product/room-analysis-client.js', import.meta.url), 'utf8');
assert.match(client, /\/v1\/analyze-room`, \{[\s\S]*?redirect: 'error'/, 'photo POST must not follow redirects'); checks++;
console.log(`api-exfil checks: ok (${checks} assertions)`);
