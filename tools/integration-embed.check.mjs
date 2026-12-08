// E2E intégration iframe CROSS-ORIGIN (aucune réécriture d'en-tête dans ce test).
// Prérequis :
//   python -m scripts.product_dev --embed-origin http://localhost:8140      (simulateur, 127.0.0.1:8000)
//   python -m http.server 8140 --bind 127.0.0.1 --directory integration/demo (site tiers)
// Le site « autorisé » est http://localhost:8140 ; http://127.0.0.1:8140 (même fichier, autre
// origine) n'est PAS dans la liste et doit être refusé par le navigateur.
import fs from 'node:fs';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const { chromium } = createRequire(import.meta.url)(process.env.PPAI_PLAYWRIGHT_CORE);
const SIM = process.env.PPAI_BASE || 'http://127.0.0.1:8000';
const HOST = process.env.PPAI_DEMO || 'http://localhost:8140';
const BLOCKED_HOST = process.env.PPAI_DEMO_BLOCKED || 'http://127.0.0.1:8140';
const PHOTO = process.env.PPAI_PHOTO || 'C:/Users/jonat/Downloads/test salon parquet.png';
const OUT = 'review/integration-embed';
fs.mkdirSync(OUT, { recursive: true });
const results = {};
const step = (t) => { if (process.env.PPAI_STEPS) console.log('  ·', t); };
const b = await chromium.launch({ channel: 'chrome', headless: true });

const journal = (p) => p.locator('#journal').textContent();
const waitJournal = (p, text, timeout = 90000) =>
  p.waitForFunction((t) => document.getElementById('journal').textContent.includes(t), text, { timeout })
    .catch(async (e) => { throw new Error('attendu « ' + text + ' » ; journal : ' + (await journal(p).catch(() => '?')).slice(0, 900) + ' | ' + e.message.split(String.fromCharCode(10))[0]); });
// Ordre du document (les deux cadres sont distingués par leur productId d'ouverture).
const frames = (p) => p.frames().filter((f) => f.url().startsWith(SIM + '/tools/product-concept.html'))
  .sort((a, b) => (a.url().includes('CHENF39031') ? 0 : 1) - (b.url().includes('CHENF39031') ? 0 : 1));
const ready = (f, timeout = 120000) =>
  f.waitForFunction(() => window.__concept && window.__concept.etatProduit() === 'RENDER_READY', null, { timeout });

try {
  // 1. Bureau : deux simulateurs, photo réelle, parquet, rotation, comparaison, QR.
  {
    const ctx = await b.newContext({ viewport: { width: 1366, height: 900 } });
    const p = await ctx.newPage(), errors = [];
    p.on('pageerror', (e) => errors.push('host:' + e.message));
    await p.goto(HOST + '/');
    await waitJournal(p, '#1 READY'); await waitJournal(p, '#2 READY');
    const [f1, f2] = frames(p);
    assert.ok(f1 && f2, 'deux iframes');
    for (const f of [f1, f2]) f.page().on('pageerror', () => {});
    assert.equal(await f1.evaluate(() => window.__concept.state.productId), 'CHENF39031');
    assert.equal(await f2.evaluate(() => window.__concept.state.productId), 'CHENF36015');
    step('Le CSS hostile du « thème » (iframe{max-width:60%;height:120px;border:');
    // Le CSS hostile du « thème » (iframe{max-width:60%;height:120px;border:6px red}) est neutralisé.
    const box = await p.evaluate(() => [...document.querySelectorAll('iframe')].map((i) => {
      const r = i.getBoundingClientRect(), cs = getComputedStyle(i);
      return { w: Math.round(r.width), pw: Math.round(i.parentElement.getBoundingClientRect().width), h: Math.round(r.height), border: cs.borderTopWidth };
    }));
    for (const x of box) { assert.equal(x.w, x.pw); assert.ok(x.h >= 600, JSON.stringify(x)); assert.equal(x.border, '0px'); }

    step('QR code (carte « Depuis votre téléphone » sur bureau) : lien vers le S');
    // QR code (carte « Depuis votre téléphone » sur bureau) : lien vers le SIMULATEUR, jamais vers l'hôte.
    await f1.waitForFunction(() => { const i = document.getElementById('transferQr'); return i && !i.hidden && i.naturalWidth > 0; }, null, { timeout: 30000 });
    const phoneHost = await f1.evaluate(() => new URL(document.getElementById('transferLink').href).host);
    assert.notEqual(phoneHost, new URL(HOST).host);

    step('Import d’une NOUVELLE photo (jamais vue) → analyse réelle → rendu.');
    // Import d'une NOUVELLE photo (jamais vue) → analyse réelle → rendu.
    await f1.setInputFiles('#file', PHOTO);
    await waitJournal(p, '#1 PHOTO_IMPORTED');
    await ready(f1, 240000);
    await waitJournal(p, '#1 ANALYSIS_COMPLETED', 240000);
    const scene = await f1.evaluate(() => ({ source: window.__concept.state.source, posee: !!window.__concept.state.photoScene }));
    assert.equal(scene.source, 'uploaded');
    await p.screenshot({ path: OUT + '/desktop-photo.png' });

    step('Changement de parquet : depuis l’interface (suivant) puis depuis l’hôt');
    // Changement de parquet : depuis l'interface (suivant) puis depuis l'hôte (postMessage).
    const avant = await f1.evaluate(() => window.__concept.state.productId);
    await f1.evaluate(() => window.__concept.stepProduct(1));
    await ready(f1);
    const apres = await f1.evaluate(() => window.__concept.state.productId);
    assert.notEqual(apres, avant);
    await waitJournal(p, '#1 PRODUCT_SELECTED');
    // Cadre 2 visible (Chrome met en pause les iframes tierces hors écran, comme pour un vrai visiteur).
    await p.locator('iframe').nth(1).scrollIntoViewIfNeeded();
    await p.locator('#produit').click();
    await waitJournal(p, '#2 COMMAND_RESULT {"command":"SET_PRODUCT","ok":true');
    await f2.waitForFunction(() => window.__concept.state.productId === 'CHENF39031', null, { timeout: 30000 });

    step('Rotation de la pose.');
    // Rotation de la pose.
    await f1.evaluate(() => window.__concept.setOrientation(90, false));
    await ready(f1);
    assert.equal(await f1.evaluate(() => window.__concept.state.orientationDeg), 90);

    step('Comparaison (bouton réel).');
    // Comparaison (bouton réel).
    await f1.locator('#cmpBtn').click();
    await f1.locator('.pd[aria-pressed="false"]:visible').first().click();
    await waitJournal(p, '#1 COMPARE_OPENED');
    await ready(f1);
    assert.ok(await f1.evaluate(() => !!window.__concept.state.compare));
    await p.screenshot({ path: OUT + '/desktop-compare.png' });

    step('Messages forgés : ni l’hôte lui-même, ni un cadre frère ne sont écouté');
    // Messages forgés : ni l'hôte lui-même, ni un cadre frère ne sont écoutés.
    await p.evaluate(() => window.postMessage({ source: 'pose-parquet-visualizer', version: 1, type: 'PRODUCT_SELECTED', payload: { productId: 'FORGE' } }, '*'));
    await p.evaluate(() => { const f = document.createElement('iframe'); f.srcdoc = '<script>parent.frames[1].postMessage({source:"pose-parquet-retailer",version:1,type:"SET_PRODUCT",payload:{productId:"CHENF36015"}},"*")<\/script>'; document.body.append(f); });
    await p.waitForTimeout(600);
    assert.ok(!(await journal(p)).includes('FORGE'));
    assert.equal(await f2.evaluate(() => window.__concept.state.productId), 'CHENF39031');
    assert.deepEqual(errors, []);
    results.desktop = { iframes: box, phoneHost, scene, produit: { avant, apres }, rotation: 90, compare: true };
    await ctx.close();
    console.log('PASS bureau : 2 simulateurs, CSS du thème neutralisé, QR, photo importée+rendu, parquet, rotation, comparaison, messages forgés ignorés');
  }

  // 2. Mobile 390 tactile.
  {
    const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
    const p = await ctx.newPage(), errors = [];
    p.on('pageerror', (e) => errors.push(e.message));
    await p.goto(HOST + '/');
    await waitJournal(p, '#1 READY'); await waitJournal(p, '#2 READY');
    const [f1] = frames(p);
    const host = await p.evaluate(() => ({ overflow: document.documentElement.scrollWidth > innerWidth, h: Math.round(document.querySelector('iframe').getBoundingClientRect().height), vh: innerHeight }));
    assert.equal(host.overflow, false);
    assert.ok(Math.abs(host.h - Math.round(host.vh * 0.88)) <= 2, JSON.stringify(host));
    await f1.locator('#guidedPhotoOpen').tap();
    assert.ok(await f1.locator('#captureGuide').isVisible());
    await f1.locator('#captureGuide .pp-close').tap();
    await f1.evaluate(() => window.__concept.openRoom('chambre'));
    await ready(f1);
    await f1.locator('#cmpBtn').tap();
    await f1.locator('.pd[aria-pressed="false"]:visible').first().tap();
    await waitJournal(p, '#1 COMPARE_OPENED');
    const inner = await f1.evaluate(() => ({ w: innerWidth, overflow: document.documentElement.scrollWidth > innerWidth }));
    assert.equal(inner.overflow, false);
    await p.screenshot({ path: OUT + '/mobile-390.png' });
    assert.deepEqual(errors, []);
    results.mobile = { host, inner };
    await ctx.close();
    console.log('PASS mobile 390 tactile : hauteur 88dvh, aucun débordement, guide, pièce, comparaison au toucher');
  }

  // 3. Origine non autorisée : le navigateur refuse d'afficher le simulateur, l'hôte affiche le repli.
  {
    const ctx = await b.newContext({ viewport: { width: 1200, height: 900 } });
    const p = await ctx.newPage();
    await p.goto(BLOCKED_HOST + '/');
    await p.waitForFunction(() => document.body.textContent.includes('ne répond pas en mode intégré'), null, { timeout: 30000 });
    assert.ok(!(await journal(p)).includes('READY'));
    const fr = frames(p);
    const loaded = await Promise.all(fr.map((f) => f.evaluate(() => !!window.__concept).catch(() => false)));
    assert.ok(loaded.every((x) => !x), 'aucun simulateur chargé');
    results.blockedOrigin = { origin: BLOCKED_HOST, fallback: true };
    await ctx.close();
    console.log('PASS origine non listée : encadrement refusé (frame-ancestors), lien de repli affiché');
  }

  // 4. Service d'analyse indisponible : message compréhensible, pas d'écran blanc.
  {
    const ctx = await b.newContext({ viewport: { width: 1366, height: 900 } });
    await ctx.route('**/v1/analyze-room', (r) => r.abort('connectionrefused'));
    const p = await ctx.newPage(), errors = [];
    p.on('pageerror', (e) => errors.push(e.message));
    await p.goto(HOST + '/');
    await waitJournal(p, '#1 READY');
    const [f1] = frames(p);
    await f1.setInputFiles('#file', PHOTO);
    await waitJournal(p, '#1 ANALYSIS_COMPLETED {"status":"unavailable"}', 60000);
    await p.waitForTimeout(500);
    // Le message doit être VISIBLE (texte rendu, pas seulement présent dans le DOM).
    const msg = f1.getByText(/Service d’analyse injoignable/).filter({ visible: true }).first();
    await msg.waitFor({ timeout: 15000 });
    const texte = (await msg.innerText()).trim();
    assert.match(texte, /Réessayez, ou tracez le sol vous-même/);
    assert.ok(await f1.locator('#photo').isVisible(), 'la photo reste affichée');
    await p.screenshot({ path: OUT + '/analyse-indisponible.png' });
    assert.deepEqual(errors, []);
    results.analysisDown = { message: texte };
    await ctx.close();
    console.log('PASS analyse indisponible :', texte.slice(0, 160));
  }

  // 5. Simulateur injoignable : repli de l'hôte au lieu d'un cadre vide.
  {
    const ctx = await b.newContext({ viewport: { width: 1200, height: 900 } });
    await ctx.route('**/tools/product-concept.html**', (r) => r.abort('connectionrefused'));
    const p = await ctx.newPage();
    await p.goto(HOST + '/');
    await p.waitForFunction(() => document.body.textContent.includes('Ouvrir le visualiseur dans un nouvel onglet'), null, { timeout: 30000 });
    results.simulatorDown = { fallback: true };
    await ctx.close();
    console.log('PASS simulateur injoignable : message et lien de repli');
  }

  fs.writeFileSync(OUT + '/results.json', JSON.stringify(results, null, 2));
} finally {
  await b.close();
}
