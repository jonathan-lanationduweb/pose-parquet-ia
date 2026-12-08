// Mode assisté — contrôle navigateur AUTONOME (V4, A10, RT-F5).
//
// Pourquoi ce fichier existe : `product-concept.check.js` ne s'exécute plus
// (sa regex `/<script>([\s\S]*)<\/script>/` est gourmande et avale le petit
// script de thème du <head> : « Unexpected token '<' » ; une fois corrigée,
// son DOM simulé n'a pas `window.dispatchEvent` et la page s'arrête dans
// `openRoom`). Aucun test ne couvrait donc le JS du mode assisté. Ce contrôle
// le couvre dans un VRAI Chromium, contre le VRAI serveur, moteur de placement
// V1 allumé.
//
// Une seule inférence réelle : la photo est analysée une fois par le serveur
// (décision réelle attendue : AUTO). Les autres décisions (brouillon
// MANUAL_RECOMMENDED, UNSUPPORTED, NO_FLOOR, échec 500) sont dérivées de CETTE
// réponse par interception réseau : on ne change qu'un champ de décision, la
// scène reste celle que le serveur a produite.
//
// Usage :
//   node tools/assisted-mode.check.mjs
// Variables (toutes optionnelles) :
//   PPAI_CHECK_BASE_URL  serveur déjà lancé (moteur V1 allumé) ; sinon on en lance un
//   PPAI_CHECK_PORT      port du serveur lancé (défaut 8765)
//   PPAI_PYTHON          interpréteur (défaut .venv/bin/python, sinon python3)
//   PPAI_CHECK_PHOTO     photo (défaut web/assets/images/room-bureau-meuble.jpg)
//   PPAI_CHECK_OUT       dossier des captures et du rapport JSON (défaut : aucun)
//   PLAYWRIGHT_MODULE    chemin du module playwright s'il n'est pas résolvable
//   PPAI_CHECK_CHANNEL   canal du navigateur (ex. chrome) si les navigateurs Playwright ne sont pas installés
// Sortie : une ligne OK/ECHEC par assertion ; code 1 si un ECHEC.
import fs from 'node:fs';
import path from 'node:path';
import net from 'node:net';
import { spawn, execSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(import.meta.url);

async function loadPlaywright() {
  const candidats = [process.env.PLAYWRIGHT_MODULE, 'playwright'];
  try { candidats.push(path.join(execSync('npm root -g', { encoding: 'utf8' }).trim(), 'playwright')); } catch { /* sans npm */ }
  for (const c of candidats.filter(Boolean)) {
    try { return require(c); } catch { /* suivant */ }
  }
  throw new Error('playwright introuvable (PLAYWRIGHT_MODULE=...)');
}

const PHOTO = path.resolve(process.env.PPAI_CHECK_PHOTO || path.join(ROOT, 'web/assets/images/room-bureau-meuble.jpg'));
const OUT = process.env.PPAI_CHECK_OUT ? path.resolve(process.env.PPAI_CHECK_OUT) : null;
if (OUT) fs.mkdirSync(OUT, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
/* Après une retouche, la pastille suit l'ordre de base : une perspective
   « degraded » reste « Sol détecté approximativement » ; sinon « Sol ajusté ». */
const libelleRetouche = (e) => (e.geometrie === 'failed' ? 'Perspective à ajuster' : e.geometrie === 'degraded' ? 'Sol détecté approximativement' : 'Sol ajusté');

let echecs = 0;
const rapport = [];
function ok(nom, cond, detail = '') {
  rapport.push({ nom, ok: Boolean(cond), detail: detail === '' ? undefined : detail });
  if (!cond) echecs += 1;
  console.log(`${cond ? 'OK  ' : 'ECHEC'} ${nom}${detail !== '' && !cond ? `  -> ${typeof detail === 'string' ? detail : JSON.stringify(detail)}` : ''}`);
}

/* ---------- serveur ---------- */
let enfant = null;
async function portLibre(port) {
  return new Promise((res) => { const c = net.connect(port, '127.0.0.1'); c.on('connect', () => { c.destroy(); res(false); }); c.on('error', () => res(true)); });
}
async function demarrerServeur() {
  if (process.env.PPAI_CHECK_BASE_URL) return process.env.PPAI_CHECK_BASE_URL.replace(/\/$/, '');
  const port = Number(process.env.PPAI_CHECK_PORT || 8765);
  for (let t = 0; t < 60 && !(await portLibre(port)); t += 1) await sleep(1000);
  const py = process.env.PPAI_PYTHON || (fs.existsSync(path.join(ROOT, '.venv/bin/python')) ? path.join(ROOT, '.venv/bin/python') : 'python3');
  /* Environnement propre : aucun PPAI_* hérité, seulement le moteur V1. */
  const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.startsWith('PPAI_')));
  Object.assign(env, { PPAI_PLACEMENT_ENGINE_V1: '1', PYTHONDONTWRITEBYTECODE: '1' });
  const log = OUT ? fs.openSync(path.join(OUT, 'server.log'), 'w') : 'ignore';
  /* `product_dev` refuse un port encore en TIME_WAIT : quelques essais. */
  for (let essai = 0; essai < 12; essai += 1) {
    enfant = spawn(py, ['-m', 'scripts.product_dev', '--port', String(port)], { cwd: ROOT, env, stdio: ['ignore', log, log] });
    const sorti = await new Promise((res) => { const t = setTimeout(() => res(false), 8000); enfant.once('exit', () => { clearTimeout(t); res(true); }); });
    if (!sorti) return `http://127.0.0.1:${port}`;
    await sleep(10000);
  }
  throw new Error(`le serveur ne démarre pas sur le port ${port}`);
}
async function attendreSante(base) {
  for (let t = 0; t < 300; t += 1) {
    try {
      const h = await (await fetch(`${base}/health`)).json();
      if (!h.experimentalFloor || h.experimentalFloor === 'ready' || h.experimentalFloor === 'idle') return h;
      if (h.experimentalFloor === 'error') return h;
    } catch { /* pas encore */ }
    if (enfant && enfant.exitCode !== null) throw new Error('le serveur s’est arrêté');
    await sleep(1000);
  }
  throw new Error('serveur non prêt');
}

/* ---------- variantes de la réponse réelle ---------- */
const clone = (o) => JSON.parse(JSON.stringify(o));
function variante(reelle, decision) {
  const r = clone(reelle);
  const sol = r.experimental.floor;
  const fp = sol.sceneData && sol.sceneData.floorPlacement;
  if (decision === 'MANUAL_RECOMMENDED' || decision === 'UNSUPPORTED') {
    fp.selectedPath = decision; fp.status = decision;
    if (decision === 'UNSUPPORTED') fp.sceneDomain = 'NON_INTERIOR';
  }
  if (decision === 'NO_FLOOR') {
    sol.sceneData = null; sol.sceneStatus = 'no_floor'; sol.sceneConfidence = 0;
  }
  return r;
}

/* ---------- page ---------- */
async function etat(page) {
  return page.evaluate(() => {
    const c = window.__concept, ps = c.state.photoScene;
    const vis = (n) => !!(n && !n.classList.contains('hidden') && n.offsetParent && getComputedStyle(n).display !== 'none');
    const ns = document.getElementById('noscene');
    const st = document.getElementById('status');
    const pressed = [...document.querySelectorAll('#floorTools [data-brush]')].find((b) => b.getAttribute('aria-pressed') === 'true');
    return {
      ps: ps ? { status: ps.status, posee: !!ps.posee, brouillon: !!ps.brouillon, accepted: !!ps.accepted, userAdjusted: !!ps.userAdjusted,
        manuelle: !!ps.manuelle, vierge: !!ps.vierge, traceAjoute: !!ps.traceAjoute, nonPrisEnCharge: !!ps.nonPrisEnCharge, traits: (ps.traits || []).length } : null,
      bar: vis(ns) ? (ns.querySelector('b')?.textContent || '') : null,
      barActions: vis(ns) ? [...ns.querySelectorAll('[data-open]')].map((b) => b.dataset.open) : [],
      /* La pastille se masque d'elle-même après un délai : on lit son TEXTE, visible ou non. */
      pastille: st ? st.textContent.replace(/\s+/g, ' ').trim() : null,
      pastilleVisible: vis(st),
      statusBox: vis(st) ? st.getBoundingClientRect().toJSON() : null,
      adjustBox: (() => { const b = document.getElementById('placementAdjust'); return b && !b.hidden && b.offsetParent ? b.getBoundingClientRect().toJSON() : null; })(),
      editing: document.body.classList.contains('floor-editing'),
      brush: pressed ? pressed.dataset.brush : null,
      consigne: vis(document.getElementById('floorHint')) ? document.getElementById('floorHint').textContent : null,
      rendered: document.body.classList.contains('floor-rendered'),
      moteur: !!c.state.moteurPlacement,
      geometrie: ps?.geometryValidation?.status || null,
      productId: c.state.productId,
    };
  });
}
async function attendreDecision(page) {
  await page.waitForFunction(() => {
    const c = window.__concept, ps = c.state.photoScene, a = c.state.roomAnalysis;
    if (a && ['error', 'timeout', 'unavailable', 'rejected'].includes(a.status)) return true;
    if (!ps) return false;
    if (!ps.posee && ['no_floor', 'invalid', 'needs_manual_adjustment'].includes(ps.status)) return true;
    /* Parquet immédiat (01/12/2026) : la passe rapide s'affiche en proposition PROVISOIRE ; la
       décision à tester est celle qui suit la passe qualité (ou son échec). */
    if (ps.provisoire && ps.qualityPassStatus === 'pending') return false;
    return ps.posee && c.state.applied?.key && !c.state.applying;
  }, null, { polling: 200, timeout: 240000 });
  await sleep(800);
}
async function attendreRendu(page) {
  await page.waitForFunction(() => !window.__concept.state.applying, null, { timeout: 90000 }).catch(() => {});
  await sleep(600);
}
async function trait(page, mode) {
  await page.locator(`#floorTools [data-brush="${mode}"]`).click();
  const b = await page.locator('#floorEdit').boundingBox();
  /* UI 04 : la barre du pinceau porte une consigne (plus haute) — le trait
     se fait au-dessus d'elle, dans le sol, pas sur la barre. */
  const y = b.y + b.height * 0.72, x0 = b.x + b.width * 0.3;
  await page.mouse.move(x0, y); await page.mouse.down();
  for (let k = 1; k <= 12; k += 1) await page.mouse.move(x0 + k * b.width * 0.03, y);
  await page.mouse.up(); await sleep(400);
}
const ouvrirDepuisBarre = async (page, what) => { await page.locator(`#noscene [data-open="${what}"]`).first().click(); await page.waitForFunction(() => document.body.classList.contains('floor-editing') || !document.querySelector('#noscene [data-open]'), null, { timeout: 30000 }).catch(() => {}); await sleep(800); };
const echap = async (page) => { await page.keyboard.press('Escape'); await attendreRendu(page); };
const termine = async (page) => { await page.locator('#floorDone').click(); await attendreRendu(page); };
const annulerTrait = async (page) => { await page.locator('#floorUndo').click(); await sleep(300); };
async function changerProduits(page, n = 2) {
  const ids = await page.evaluate((n) => { const c = window.__concept; return c.visible().filter((p) => p.renderable !== false && p.id !== c.state.productId).slice(0, n).map((p) => p.id); }, n);
  for (const id of ids) { await page.evaluate((id) => window.__concept.select(id), id); await attendreRendu(page); }
  return ids.length;
}

async function session(browser, base, nom, { reponse = null, echec = false, mobile = false }, corps) {
  const ctx = await browser.newContext(mobile
    ? { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true }
    : { viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const erreurs = []; page.on('pageerror', (e) => erreurs.push(e.message));
  let analyses = 0;
  let reelle = null;
  page.on('request', (r) => { if (r.method() === 'POST' && /\/v1\/analyze-room(\?|$)/.test(r.url())) analyses += 1; });
  if (reponse || echec) {
    await ctx.route(/\/v1\/analyze-room(\?.*)?$/, (route) => route.request().method() !== 'POST' ? route.continue()
      : echec ? route.fulfill({ status: 500, contentType: 'application/json', body: '{}' })
        : route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(reponse) }));
  } else {
    /* La réponse réelle, puis — si la passe qualité est demandée — son
       résultat final : la variante en sera la version FINALE, sans jeton. */
    let finale = null;
    page.on('response', async (r) => {
      try {
        if (r.request().method() === 'POST' && /\/v1\/analyze-room(\?|$)/.test(r.url()) && r.ok()) reelle = await r.json();
        if (r.request().method() === 'GET' && /\/v1\/analyze-room\/refinements\//.test(r.url()) && r.ok()) { const j = await r.json(); if (j.status === 'ready') finale = j; }
      } catch { /* corps illisible */ }
    });
    ctx.__finale = () => finale;
  }
  await page.goto(`${base}/tools/product-concept.html?prefetch=0`, { waitUntil: 'domcontentloaded' });
  await page.waitForFunction(() => window.__concept?.adapter?.connecte, null, { timeout: 120000 });
  await page.setInputFiles('#file', PHOTO);
  await attendreDecision(page);
  let i = 0;
  const capture = async (etape) => {
    const e = await etat(page);
    if (OUT) { const f = `${nom}-${String(i).padStart(2, '0')}-${etape}.png`; await page.screenshot({ path: path.join(OUT, f) }); e.capture = f; }
    i += 1; rapport.push({ session: nom, etape, ...e }); return e;
  };
  try {
    await corps({ page, capture, analyses: () => analyses });
    if (reelle && ctx.__finale) {
      const f = ctx.__finale();
      if (f && f.experimental) reelle = { ...reelle, experimental: f.experimental };
      const ref = reelle.experimental?.floor?.sceneProvenance?.refinement;
      if (ref && ref.status === 'pending') reelle = null;
      else if (ref) delete reelle.experimental.floor.sceneProvenance.refinement;
    }
  } finally {
    ok(`${nom} : aucune erreur de page`, erreurs.length === 0, erreurs.slice(0, 3));
    await ctx.close();
  }
  return reelle;
}

/* ---------- scénarios ---------- */
async function main() {
  const { chromium } = await loadPlaywright();
  ok('photo de test présente', fs.existsSync(PHOTO), PHOTO);
  const base = await demarrerServeur();
  const sante = await attendreSante(base);
  ok('/health annonce le moteur de placement V1', sante.placementEngine === 'v1', sante);
  /* PPAI_CHECK_CHANNEL=chrome : utiliser le Chrome installé quand les navigateurs Playwright ne sont pas téléchargés. */
  const browser = await chromium.launch({ headless: true, ...(process.env.PPAI_CHECK_CHANNEL ? { channel: process.env.PPAI_CHECK_CHANNEL } : {}), args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  try {
    /* 1. AUTO réel : rendu posé, pas de barre, [Ajuster le sol] (menu) en « Ajouter du parquet » (UI 04), 0 ré-analyse au changement de produit. */
    const reelle = await session(browser, base, 'AUTO', {}, async ({ page, capture, analyses }) => {
      const e = await capture('import');
      ok('AUTO : moteur V1 connu de la page', e.moteur);
      ok('AUTO : parquet posé sans barre', e.ps?.posee && !e.ps.brouillon && !e.ps.nonPrisEnCharge && e.bar === null, e);
      const n = await changerProduits(page, 3);
      const p = await capture('produits');
      ok('AUTO : changement de produit sans ré-analyse', n > 0 && analyses() === 1, { n, analyses: analyses() });
      ok('AUTO : rendu toujours posé après changement de produit', p.ps?.posee && p.rendered, p);
      await page.evaluate(() => window.__concept.floorEditStart());
      await page.waitForFunction(() => document.body.classList.contains('floor-editing'), null, { timeout: 30000 });
      const o = await capture('pinceau');
      ok('AUTO : le pinceau s’ouvre en « Ajouter du parquet » (UI 04)', o.brush === 'add', o.brush);
      ok('AUTO : consigne du pinceau affichée (P0-3)', /Peignez les zones où il manque/.test(o.consigne || ''), o.consigne);
      await echap(page);
      const s = await capture('echap');
      ok('AUTO : Échap sans trait n’est pas une correction', s.ps && !s.ps.userAdjusted, s.ps);
    });
    ok('AUTO : réponse réelle récupérée', Boolean(reelle?.experimental?.floor?.sceneData?.floorPlacement));
    if (!reelle?.experimental?.floor?.sceneData?.floorPlacement) return;
    ok('AUTO : décision réelle CURRENT_AUTO/AUTO (photo de test adaptée)', /AUTO/.test(reelle.experimental.floor.sceneData.floorPlacement.selectedPath || ''), reelle.experimental.floor.sceneData.floorPlacement.selectedPath);

    /* 2. Brouillon : barre « Proposition à vérifier » [C’est bon][Corriger], pinceau « Ajouter du parquet » (UI 04) ; trait + retour + Échap ne fait rien (RT-F1) ; trait + Terminé = « Sol ajusté ». */
    await session(browser, base, 'BROUILLON', { reponse: variante(reelle, 'MANUAL_RECOMMENDED') }, async ({ page, capture, analyses }) => {
      const e = await capture('import');
      ok('BROUILLON : barre « Proposition à vérifier » [C’est bon][Corriger]', e.bar === 'Proposition à vérifier' && e.barActions.join() === 'garder,floor', e);
      ok('BROUILLON : pastille « Proposition à vérifier »', /Proposition à vérifier/.test(e.pastille || ''), e.pastille);
      await ouvrirDepuisBarre(page, 'floor');
      const o = await capture('pinceau');
      ok('BROUILLON : pinceau ouvert en « Ajouter du parquet » (UI 04)', o.editing && o.brush === 'add', o);
      await trait(page, 'remove'); await annulerTrait(page); await echap(page);
      const s = await capture('trait-retour-echap');
      ok('BROUILLON (RT-F1) : trait + retour + Échap garde le brouillon', s.bar === 'Proposition à vérifier' && !s.ps.userAdjusted && s.ps.traits === 0, s);
      await ouvrirDepuisBarre(page, 'floor');
      await trait(page, 'remove'); await termine(page);
      const t = await capture('trait-termine');
      ok('BROUILLON : trait + Terminé = retouche appliquée, barre levée', t.ps.userAdjusted && t.bar === null, t);
      ok('BROUILLON : pastille après retouche = libellé de retouche (plus « Proposition »)', (t.pastille || '').includes(libelleRetouche(t)), { pastille: t.pastille, geometrie: t.geometrie });
      await changerProduits(page, 2);
      ok('BROUILLON : changement de produit sans ré-analyse', analyses() === 1, analyses());
    });

    /* 3. [Garder] : « Proposition gardée », puis une retouche bascule sur « Sol ajusté ». */
    await session(browser, base, 'GARDER', { reponse: variante(reelle, 'MANUAL_RECOMMENDED') }, async ({ page, capture, analyses }) => {
      await page.locator('#noscene [data-open="garder"]').dblclick(); await sleep(600);
      const g = await capture('garder');
      ok('GARDER : barre levée, pastille « Proposition gardée »', g.bar === null && /Proposition gardée/.test(g.pastille || ''), g);
      await changerProduits(page, 2);
      ok('GARDER : changement de produit sans ré-analyse', analyses() === 1, analyses());
      await page.evaluate(() => window.__concept.floorEditStart());
      await page.waitForFunction(() => document.body.classList.contains('floor-editing'), null, { timeout: 30000 });
      await trait(page, 'remove'); await termine(page);
      const r = await capture('retouche');
      ok('GARDER : retouche après [Garder] ne dit plus « Proposition gardée »', (r.pastille || '').includes(libelleRetouche(r)), { pastille: r.pastille, geometrie: r.geometrie });
    });

    /* 4. UNSUPPORTED (extérieur, 01/12/2026) : le parquet est posé, TOUJOURS en brouillon
       « Proposition à vérifier » avec la mention extérieur — jamais présenté comme fiable. */
    await session(browser, base, 'UNSUPPORTED', { reponse: variante(reelle, 'UNSUPPORTED') }, async ({ page, capture, analyses }) => {
      const e = await capture('import');
      ok('UNSUPPORTED : parquet posé en brouillon « Proposition à vérifier » [C’est bon][Corriger]', e.ps.posee && e.ps.brouillon && e.bar === 'Proposition à vérifier' && e.barActions.join() === 'garder,floor', e);
      ok('UNSUPPORTED : message « Extérieur détecté »', /Extérieur détecté/.test(await page.locator('#noscene').innerText()), null);
      ok('UNSUPPORTED : pastille « Proposition à vérifier » (jamais « Sol détecté »)', /Proposition à vérifier/.test(e.pastille || ''), e.pastille);
      await ouvrirDepuisBarre(page, 'floor');
      const o = await capture('corriger');
      ok('UNSUPPORTED : [Corriger] ouvre le pinceau en « Ajouter du parquet »', o.editing && o.brush === 'add', o);
      await echap(page);
      await changerProduits(page, 2);
      const p = await capture('produits');
      ok('UNSUPPORTED : changement de produit sans ré-analyse', p.ps.posee && analyses() === 1, { analyses: analyses() });
    });

    /* 5. NO_FLOOR : même règle que l'échec — tracé vierge, et Échap laisse une barre « Sol à tracer » [Tracer]. */
    await session(browser, base, 'NO_FLOOR', { reponse: variante(reelle, 'NO_FLOOR') }, async ({ page, capture }) => {
      const e = await capture('import');
      ok('NO_FLOOR : barre « Sol non détecté » [Tracer]', e.bar === 'Sol non détecté' && e.barActions.join() === 'floor', e);
      await ouvrirDepuisBarre(page, 'floor');
      const o = await capture('tracer');
      ok('NO_FLOOR : tracé vierge (moteur V1), jamais le trapèze par défaut', o.ps.vierge && o.brush === 'add', o);
      await echap(page);
      const s = await capture('echap');
      ok('NO_FLOOR : Échap → barre « Sol à tracer » [Tracer], sans [Réessayer]', s.bar === 'Sol à tracer' && s.barActions.join() === 'floor', s);
      ok('NO_FLOOR : pastille « Sol à tracer »', /Sol à tracer/.test(s.pastille || ''), s.pastille);
    });

    /* 6. Échec d'analyse (500) : RT-F2 — après Tracer puis Échap, la barre garde [Réessayer][Tracer]. Puis un vrai tracé pose le parquet. */
    await session(browser, base, 'ECHEC', { echec: true }, async ({ page, capture, analyses }) => {
      const e = await capture('import');
      ok('ECHEC : barre d’échec [Réessayer][Tracer]', e.barActions.join() === 'retry,floor', e);
      ok('ECHEC : moteur V1 connu malgré l’échec (via /health)', e.moteur);
      await ouvrirDepuisBarre(page, 'floor');
      const o = await capture('tracer');
      ok('ECHEC : tracé vierge', o.ps.vierge && o.brush === 'add', o);
      await echap(page);
      const s = await capture('echap');
      ok('ECHEC (RT-F2) : Échap → barre « Sol à tracer » [Réessayer][Tracer]', s.bar === 'Sol à tracer' && s.barActions.join() === 'retry,floor', s);
      await ouvrirDepuisBarre(page, 'floor'); await trait(page, 'add'); await termine(page);
      const t = await capture('ajouter-termine');
      ok('ECHEC : un trait « Ajouter » pose le parquet, barre levée', t.ps.traceAjoute && t.bar === null, t);
      ok('ECHEC : pastille « Sol tracé à la main »', /Sol tracé à la main/.test(t.pastille || ''), t.pastille);
      await changerProduits(page, 2);
      ok('ECHEC : changement de produit sans ré-analyse', analyses() === 1, analyses());
    });

    /* 7. Mobile 390 : le bouton « Ajuster la perspective » ne chevauche pas la pastille. */
    await session(browser, base, 'MOBILE390', { reponse: reelle, mobile: true }, async ({ page, capture }) => {
      await sleep(1500);
      const e = await capture('import');
      const chevauche = e.adjustBox && e.statusBox && !(e.adjustBox.top >= e.statusBox.bottom || e.adjustBox.bottom <= e.statusBox.top
        || e.adjustBox.left >= e.statusBox.right || e.adjustBox.right <= e.statusBox.left);
      ok('MOBILE390 : parquet posé', e.ps?.posee, e.ps);
      ok('MOBILE390 : « Ajuster la perspective » ne chevauche pas la pastille', !chevauche, { adjust: e.adjustBox, status: e.statusBox });
    });
  } finally {
    await browser.close();
  }
}

try {
  await main();
} catch (error) {
  ok('le contrôle s’exécute jusqu’au bout', false, error.stack || String(error));
} finally {
  if (enfant && enfant.exitCode === null) {
    /* Attendre la VRAIE sortie (le port doit être libre pour le suivant). */
    const fin = new Promise((res) => enfant.once('exit', res));
    enfant.kill('SIGTERM');
    if (await Promise.race([fin.then(() => true), sleep(15000).then(() => false)]) === false) { enfant.kill('SIGKILL'); await fin; }
  }
  if (OUT) fs.writeFileSync(path.join(OUT, 'report.json'), JSON.stringify(rapport, null, 1));
  console.log(echecs ? `\n${echecs} ECHEC(S)` : '\nassisted-mode checks: ok');
  process.exitCode = echecs ? 1 : 0;
}
