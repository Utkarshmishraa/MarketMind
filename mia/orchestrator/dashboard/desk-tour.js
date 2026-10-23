"use strict";
// T-389 teaching pattern 3 (docs/designs/T-389-orchestrator-desk-redesign.md section 13; Teaching.dc.html): the first-run
// tour of desk v2. Non-modal and never blocking a click: a small card beside the part it explains (no overlay, no focus
// trap), Skip on every step, replayable from the ? menu. Offered once per tour version, and only outside the market
// session: while the session runs (phase from /session/mode, never a clock literal here) it waits as a strip chip
// "Tour after the close" that the user may still press. State: localStorage (try/catch), a UI preference only.
(function (root) {
  const VERSION = 'desk-v2-tour-1';
  const STORE = 'mia.desk.tour';
  // T-1607: `part` = what the step explains (both Desks share the steps; the React Desk maps a part to its own element)
  const STEPS = Object.freeze([
    {part: 'kpis', target: '.dv-kpis', title: 'Key figures', text: 'Open trades (red when one is at its stop), ideas to decide now, ideas waiting for their entry with the nearest, losing trades in a row, the NIFTY side and what is done today. Each says how old it is; a click opens its basis. Session, index prices, Kite, SHADOW and the open risk are in the Market panel on the right.'},
    {part: 'list', target: '.dv-listcol', title: 'Every idea at its stage', text: 'My trades first, then Ready to take (a plain Approve; a chip on each card says its phase: DECIDE, ENTRY REACHED, TRACKED; a stop already passed before entry is red and last), then Take with care (approving needs a written reason; the chip says why: HARD TO EXIT or BACKTEST SAYS THIS LOSES; these never chime), then Waiting for entry price with the nearest named, then Watch only. At the foot, folded: Finished (expired, target or stop). Every card reads the same: contract and side, the live price with its age, the distance to the entry, then E / SL / T1, and four coloured dots for the four questions. Nothing moves by itself. The shape is the tier: square critical, triangle action, diamond needs your decision, circle info.'},
    {part: 'case', target: '.dv-case', title: 'One case file', text: 'Selecting a row opens its ticket at the top: entry, stop, targets, the price now and its age, and Approve / Reject. Under it the fact cards show every step that applies as label and value; the ⓘ on a card holds its notes and sources. Press 1-7 to flash a card, Esc to clear it. Press "why?" for the rule behind a state.'},
    {part: 'case', target: '.dv-case', title: 'Your decision, your order', text: 'Track this trade and Reject are click-only and only record your decision. "Open Kite" opens Kite, where you place the order. Charts are reference only: press F.'},
    {part: 'review', target: '.dv-viewseg', title: 'Review', text: 'Session outcomes, your closed trades (what happened, what to learn), the alert history with CSV, day replay, TEST runs, diagnostics and operations.'},
    {part: 'help', target: '.dv-help', title: 'The ? menu', text: 'Keys, the glossary, Learn mode, sound and the alert cap, and this tour again. Done.'},
  ]);
  const SESSION_PHASES = new Set(['opening', 'live', 'last']);
  // 'start' = offer now (outside the session, not seen); 'chip' = wait as a strip chip; 'none' = seen this version
  function decide({seenVersion, phaseId}) {
    if (seenVersion === VERSION) return 'none';
    if (!phaseId || phaseId === 'unknown' || SESSION_PHASES.has(phaseId)) return 'chip';
    return 'start';
  }
  if (typeof module !== 'undefined' && module.exports) { module.exports = {VERSION, STORE, STEPS, decide, SESSION_PHASES}; return; }
  if (!root || !root.document) return;
  const read = () => { try { return root.localStorage.getItem(STORE); } catch { return null; } };
  const mark = () => { try { root.localStorage.setItem(STORE, VERSION); } catch { /* preference only */ } };
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  let card = null, step = -1, lit = null, chip = null;
  function place() {
    if (!card || step < 0) return;
    const s = STEPS[step], t = document.querySelector(s.target);
    if (lit && lit !== t) lit.classList.remove('dv-tour-target');
    lit = t; if (t) t.classList.add('dv-tour-target');
    const r = t ? t.getBoundingClientRect() : {left: 16, bottom: 60, top: 60, width: 0};
    const w = Math.min(360, innerWidth - 24), h = card.offsetHeight || 150;
    let left = Math.min(Math.max(12, r.left + 12), innerWidth - w - 12);
    let top = r.bottom + 8 + h > innerHeight ? Math.max(12, Math.min(innerHeight - h - 12, r.top + 12)) : r.bottom + 8;
    if (s.target === '.dv-case' || s.target === '.dv-listcol') { top = Math.max(12, Math.min(innerHeight - h - 12, r.top + 40)); left = Math.min(Math.max(12, r.right - w - 16), innerWidth - w - 12); }
    card.style.width = `${w}px`; card.style.left = `${left}px`; card.style.top = `${top}px`;
  }
  function render() {
    const s = STEPS[step];
    const back = el('button', 'dv-btn dv-btn-small', 'Back'); back.type = 'button'; back.disabled = step === 0; back.addEventListener('click', () => go(step - 1));
    const next = el('button', 'dv-btn dv-btn-pri dv-btn-small', step === STEPS.length - 1 ? 'Done' : 'Next'); next.type = 'button'; next.addEventListener('click', () => go(step + 1));
    const skip = el('button', 'dv-btn dv-btn-small', 'Skip'); skip.type = 'button'; skip.addEventListener('click', end);
    const acts = el('div', 'dv-touracts'); acts.append(back, next, skip);
    card.replaceChildren(el('strong', null, `Tour ${step + 1} of ${STEPS.length} · ${s.title}`), el('p', null, s.text), acts);
    place();
  }
  function go(i) { if (i >= STEPS.length) { end(); return; } step = Math.max(0, i); render(); }
  function start() {
    mark();
    if (chip) { chip.remove(); chip = null; }
    if (root.MIA_DESK_V2?.showView && root.MIA_DESK_V2.state?.view !== 'desk') root.MIA_DESK_V2.showView('desk');
    if (!card) {
      card = el('div', 'dv-tour'); card.setAttribute('role', 'dialog'); card.setAttribute('aria-modal', 'false'); card.setAttribute('aria-label', 'Desk tour');
      card.addEventListener('keydown', e => { if (e.key === 'Escape') { e.stopPropagation(); end(); } });
      document.body.appendChild(card);
    }
    card.hidden = false;
    go(0);
  }
  function end() {
    step = -1;
    if (card) card.hidden = true;
    if (lit) { lit.classList.remove('dv-tour-target'); lit = null; }
  }
  function offerChip(slot) {
    if (chip || !slot) return;
    chip = el('button', 'dv-btn dv-btn-small dv-tourchip', 'Tour'); chip.type = 'button';
    chip.title = 'Tour after the close: a six-step tour of the new desk. It never starts by itself during the session; press to take it now, or find it later in the ? menu.';
    chip.addEventListener('click', start);
    slot.appendChild(chip);
  }
  addEventListener('resize', place);
  // T-1607: `offer` = what the first-run check decided ('pending' until the session phase is known, then start / chip /
  // none), so a reader can wait for the tools strip to settle (the chip lands up to a few polls after the first paint)
  root.MIA_DESK_TOUR = {start, end, decide, STEPS, VERSION, offer: 'pending'};
  // first-run offer: wait for the session phase (from /session/mode via the desk model); unknown counts as "in session"
  const desk = root.MIA_DESK_V2;
  if (!desk || !desk.model) return;
  let tries = 0;
  const wait = setInterval(() => {
    tries += 1;
    const m = desk.model(), id = m?.phase?.id;
    if (id && id !== 'unknown' || tries > 20) {
      clearInterval(wait);
      const what = decide({seenVersion: read(), phaseId: id});
      root.MIA_DESK_TOUR.offer = what;
      if (what === 'start') start();
      else if (what === 'chip') offerChip(desk.api?.tourSlot);
    }
  }, 500);
})(typeof window !== 'undefined' ? window : null);
