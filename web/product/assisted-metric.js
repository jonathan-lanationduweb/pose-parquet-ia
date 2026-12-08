/**
 * A10 — ASSISTED SUCCESS RATE, local instrumentation only.
 *
 * One episode per imported photo. It starts when the first decision is SHOWN
 * (proposal, render, refusal, failure) and records every user action of the
 * assisted mode (open brush, stroke, mode switch, undo, [Garder], Done) and
 * the latest validation. Nothing leaves the page: no network, no storage.
 * The page cannot know whether the floor is right — a test harness (or a
 * study) compares the final mask with a reference and combines it with
 * `actions` / `userMs` (budget: <= 6 actions, <= 30 s).
 */
const ACTIONS = {
  'correction:debut': 'open', 'correction:trait': 'stroke', 'correction:mode': 'mode',
  'correction:retour': 'undo', 'correction:fin': 'close', 'scene:brouillon-garde': 'keep',
};
export const BUDGET = Object.freeze({ actions: 6, userMs: 30000 });
export function installAssistedMetric(getConcept) {
  const episodes = [];
  let cur = null;
  const now = () => Math.round(performance.now());
  const decision = (c) => {
    const ps = c.state.photoScene, a = c.state.roomAnalysis || {};
    if (ps?.nonPrisEnCharge) return 'UNSUPPORTED';
    if (ps?.status === 'no_floor') return 'NO_FLOOR';
    if (ps?.brouillon) return 'MANUAL';
    if (ps?.posee && !ps.manuelle) return 'AUTO';
    if (['error', 'timeout', 'unavailable', 'rejected'].includes(a.status)) return 'FAILED';
    return ps?.status || 'UNKNOWN';
  };
  const publish = () => { try { window.dispatchEvent(new CustomEvent('pp:assisted', { detail: { ...cur, log: undefined } })); } catch { /* never blocks */ } };
  window.addEventListener('pp:journey', (e) => {
    const c = getConcept(); const name = e.detail?.name;
    if (!c || !name) return;
    if (name === 'photo:choisie') { cur = { startedAt: now(), shownAt: null, decision: null, actions: 0, strokes: 0, modeSwitches: 0, undos: 0, validated: null, validatedAt: null, userMs: null, withinBudget: null, log: [] }; episodes.push(cur); return; }
    if (!cur) return;
    const shownNow = ['scene:posee', 'scene:non-prise-en-charge', 'analyse:echec', 'scene:refusee'].includes(name)
      || (name === 'analyse:fin' && c.state.photoScene && !['auto_render', 'approximate_render'].includes(c.state.photoScene.status));
    /* NO_FLOOR / refusal: the scene object is written just AFTER 'analyse:fin' — look again on the next tick. */
    if (name === 'analyse:fin' && !shownNow) { const ep = cur; setTimeout(() => { const ps = c.state.photoScene; if (ep.shownAt === null && ps && !ps.posee && !['auto_render', 'approximate_render'].includes(ps.status)) { ep.shownAt = now(); ep.decision = decision(c); publish(); } }, 0); }
    if (shownNow && cur.shownAt === null) { cur.shownAt = now(); cur.decision = decision(c); if (cur.decision === 'AUTO') { cur.validated = 'auto'; cur.validatedAt = cur.shownAt; cur.userMs = 0; cur.withinBudget = true; } publish(); }
    if (cur.shownAt !== null && cur.decision === 'UNKNOWN') cur.decision = decision(c);
    const kind = ACTIONS[name];
    if (kind && !(kind === 'close' && cur.log.at(-1) === 'keep')) {
      cur.actions += 1; cur.log.push(kind);
      if (kind === 'stroke') cur.strokes += 1; if (kind === 'mode') cur.modeSwitches += 1; if (kind === 'undo') cur.undos += 1;
    }
    if (name === 'scene:brouillon-garde' || name === 'correction:appliquee') {
      cur.validated = name === 'scene:brouillon-garde' ? 'kept' : 'edited'; cur.validatedAt = now();
      cur.userMs = cur.shownAt === null ? null : cur.validatedAt - cur.shownAt;
      cur.withinBudget = cur.userMs !== null && cur.actions <= BUDGET.actions && cur.userMs <= BUDGET.userMs;
      publish();
    }
  });
  window.__ppAssisted = { episodes, get current() { return cur; }, BUDGET };
}
