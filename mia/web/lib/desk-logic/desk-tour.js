"use strict";
// T-389 teaching pattern 3 (docs/designs/T-389-orchestrator-desk-redesign.md section 13; Teaching.dc.html): the first-run
// tour of desk v2. Non-modal and never blocking a click: a small card beside the part it explains (no overlay, no focus
// trap), Skip on every step, replayable from the ? menu. Offered once per tour version, and only outside the market
// session: while the session runs (phase from /session/mode, never a clock literal here) it waits as a strip chip
// "Tour after the close" that the user may still press. State: localStorage (try/catch), a UI preference only.
(function () {
  const VERSION = 'desk-v2-tour-1';
  const STORE = 'mia.desk.tour';
  // T-1607: `part` = what the step explains (both Desks share the steps; the React Desk maps a part to its own element)
  const STEPS = Object.freeze([
    {part: 'kpis', target: '.dv-kpis', title: 'Key figures', text: 'Open trades (red when one is at its stop), ideas to decide now, ideas waiting for their entry with the nearest, losing trades in a row, the NIFTY side and what is done today. Each says how old it is; a click opens its basis. Session, index prices, Kite, SHADOW and the open risk are in the Market panel on the right.'},
    {part: 'list', target: '.dv-listcol', title: 'Every idea at its stage', text: 'My trades first, then Ready to take (a plain Approve; a chip on each card says its phase: DECIDE, ENTRY REACHED, TRACKED; a stop already passed before entry is red and last), then Take with care (approving needs a written reason; the chip says why: HARD TO EXIT or BACKTEST SAYS THIS LOSES; these never chime), then Waiting for entry price with the nearest named, then Watch only. At the foot, folded: Finished (expired, target or stop). Every card reads the same: contract and side, the live price with its age, the distance to the entry, then E / SL / T1, and four coloured dots for the four questions. Nothing moves by itself. The shape is the tier: square critical, triangle action, diamond needs your decision, circle info.'},
    {part: 'case', target: '.dv-case', title: 'One case file', text: 'Selecting a row opens its ticket at the top: entry, stop, targets, the price now and its age, and Approve / Reject. Under it the fact cards show every step that applies as label and value; the ⓘ on a card holds its notes and sources. Press 1-7 to flash a card, Esc to clear it. Press "why?" for the rule behind a state.'},
    {part: 'case', target: '.dv-case', title: 'Your decision, your order', text: 'Monitor this idea and Reject are click-only and only record your decision: MarketMind then monitors the idea, nothing is ordered. "Open Kite" opens Kite, where any order is yours. Charts are reference only: press F.'},
    {part: 'review', target: '.dv-viewseg', title: 'Review', text: 'Session outcomes, your closed trades (what happened, what to learn), the alert history with CSV, day replay, Test a day, diagnostics and operations.'},
    {part: 'help', target: '.dv-help', title: 'The ? menu', text: 'Keys, the glossary, Learn mode, sound and the alert cap, and this tour again. Done.'},
  ]);
  const SESSION_PHASES = new Set(['opening', 'live', 'last']);
  // 'start' = offer now (outside the session, not seen); 'chip' = wait as a strip chip; 'none' = seen this version
  function decide({seenVersion, phaseId}) {
    if (seenVersion === VERSION) return 'none';
    if (!phaseId || phaseId === 'unknown' || SESSION_PHASES.has(phaseId)) return 'chip';
    return 'start';
  }
  module.exports = {VERSION, STORE, STEPS, decide, SESSION_PHASES};
})();
