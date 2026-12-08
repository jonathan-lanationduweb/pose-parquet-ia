// Plugin « Simulateur Parquet » sur le WordPress LOCAL (pose-parquet-dev.local, thème du site).
// Prérequis : plugin activé, réglage url=http://127.0.0.1:8000, page de test avec 3 shortcodes
// (dont un aux attributs malveillants), simulateur lancé avec --embed-origin http://pose-parquet-dev.local
import fs from 'node:fs';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const { chromium } = createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE);
const PAGE = process.env.PPAI_WP_PAGE || 'http://pose-parquet-dev.local/test-simulateur-parquet-temporaire/';
const SIM = 'http://127.0.0.1:8000';
const OUT = 'review/integration-wordpress';
fs.mkdirSync(OUT, { recursive: true });
const results = {};
const b = await chromium.launch({ channel: 'chrome', headless: true });
const simFrames = (p) => p.frames().filter((f) => f.url().startsWith(SIM + '/tools/product-concept.html'));
try {
  for (const vp of [{ name: 'desktop', viewport: { width: 1366, height: 900 } }, { name: 'mobile-390', viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }]) {
    const ctx = await b.newContext(vp);
    const p = await ctx.newPage(), errors = [], consoleErrors = [];
    p.on('pageerror', (e) => errors.push(e.message));
    p.on('console', (m) => { if (m.type() === 'error' && !m.location().url.startsWith(SIM)) consoleErrors.push(m.text().slice(0, 200)); });
    let dialogs = 0; p.on('dialog', (d) => { dialogs++; d.dismiss(); });
    await p.goto(PAGE, { timeout: 120000 });
    const html = await p.content();
    // Échappement : rien du shortcode malveillant ne devient du HTML actif.
    assert.ok(!html.includes('<img src=x onerror'), 'titre échappé');
    assert.ok(!html.includes('<script>x</script>'), 'produit échappé');
    const blocs = await p.locator('.spq-embed').count();
    assert.equal(blocs, 3);
    // Chargement différé : on fait défiler jusqu'à chaque bloc.
    for (let i = 0; i < blocs; i++) { await p.locator('.spq-embed').nth(i).scrollIntoViewIfNeeded(); await p.waitForTimeout(300); }
    await p.waitForFunction(() => document.querySelectorAll('.spq-embed.spq-loaded').length === 3, null, { timeout: 120000 });
    const info = await p.evaluate(() => [...document.querySelectorAll('.spq-embed')].map((e) => {
      const f = e.querySelector('iframe'), r = f.getBoundingClientRect(), u = new URL(f.src);
      return { w: Math.round(r.width), pw: Math.round(e.getBoundingClientRect().width), h: Math.round(r.height), border: getComputedStyle(f).borderTopWidth,
        productId: u.searchParams.get('productId'), parentOrigin: u.searchParams.get('parentOrigin'), origin: u.origin, sandbox: f.getAttribute('sandbox') };
    }));
    for (const x of info) { assert.equal(x.origin, SIM); assert.equal(x.parentOrigin, 'http://pose-parquet-dev.local'); assert.equal(x.border, '0px'); assert.ok(Math.abs(x.w - x.pw) <= 1); }
    assert.equal(info[1].productId, 'CHENF36015');
    assert.equal(info[2].productId, null, 'identifiant produit invalide ignoré');
    const overflow = await p.evaluate(() => document.documentElement.scrollWidth > innerWidth);
    assert.equal(overflow, false);
    if (vp.name === 'desktop') { assert.equal(info[0].h, 700); assert.equal(info[1].h, 600); }
    else assert.ok(Math.abs(info[0].h - Math.round(844 * 0.88)) <= 2 && Math.abs(info[1].h - Math.round(844 * 0.80)) <= 2, JSON.stringify(info));
    // Chaque simulateur répond et un clic dans l'un n'affecte pas l'autre.
    const frames = simFrames(p);
    assert.equal(frames.length, 3);
    const ids = await Promise.all(frames.map((f) => f.evaluate(() => window.__concept.state.productId)));
    assert.ok(ids.includes('CHENF36015'));
    // Événements DOM du plugin : une action dans le 1er simulateur remonte sur SON bloc seulement.
    const ev = p.evaluate(() => new Promise((res) => {
      const blocs = document.querySelectorAll('.spq-embed'), recu = [];
      blocs.forEach((el, i) => el.addEventListener('simulateur-parquet:room_selected', () => recu.push(i)));
      setTimeout(() => res(recu), 8000);
    }));
    const premier = frames.find((f) => !f.url().includes('productId='));
    await premier.evaluate(() => window.__concept.openRoom('chambre'));
    const recus = await ev;
    assert.equal(recus.length, 1, "un seul bloc reçoit l’événement : " + JSON.stringify(recus));
    assert.deepEqual(errors, []);
    assert.deepEqual(consoleErrors, [], consoleErrors.join(' | '));
    assert.equal(dialogs, 0);
    await p.locator('.spq-embed').first().scrollIntoViewIfNeeded();
    await p.screenshot({ path: `${OUT}/${vp.name}.png` });
    results[vp.name] = { info, overflow, consoleErrors, domEvents: recus };
    await ctx.close();
    console.log('PASS WordPress', vp.name, ': 3 shortcodes, sorties échappées, iframes READY, dimensions, aucun conflit/erreur console du thème');
  }
  // Simulateur injoignable : message clair du plugin (pas de cadre vide).
  {
    const ctx = await b.newContext({ viewport: { width: 1366, height: 900 } });
    await ctx.route('**/tools/product-concept.html**', (r) => r.abort('connectionrefused'));
    const p = await ctx.newPage();
    await p.goto(PAGE, { timeout: 120000 });
    const status = p.locator('.spq-embed').first().locator('.spq-status');
    await p.waitForFunction(() => document.querySelector('.spq-embed').classList.contains('spq-unavailable'), null, { timeout: 30000 });
    const texte = (await status.innerText()).trim();
    assert.match(texte, /momentanément indisponible/);
    assert.ok(await p.locator('.spq-embed').first().locator('.spq-retry').isVisible());
    await p.screenshot({ path: `${OUT}/indisponible.png` });
    results.unavailable = texte;
    await ctx.close();
    console.log('PASS WordPress simulateur injoignable :', texte.replace(/\s+/g, ' ').slice(0, 120));
  }
  fs.writeFileSync(`${OUT}/results.json`, JSON.stringify(results, null, 2));
} finally { await b.close(); }
