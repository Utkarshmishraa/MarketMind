"use strict";
// T-389 teaching pattern 3, restored 9 Nov 2026 (owner: "refactor, not change"): the Desk's first-run tour. Non-modal and
// never blocking a click: a small card beside the part it explains (no overlay, no focus trap), Skip on every step,
// replayable from the ? sheet. Offered once per tour version, and only outside the market session: while the session runs
// (the shell's session phase, never a clock literal here) it waits as a "Tour" button the user may still press.
// State: localStorage (try/catch), a UI preference only. The steps name the Desk as it is now (Act now / Watch / Info).
(function () {
  const VERSION = 'desk-tour-2';
  const STORE = 'mia.desk.tour';
  // `part` = what the step explains (components/desk/case/DeskKeys.jsx maps a part to its element)
  const STEPS = Object.freeze([
    {part: 'kpis', title: 'Key figures', text: 'Ideas ready, alerts today and the NIFTY and BANK NIFTY prices, as numbers only.'},
    {part: 'list', title: 'Ideas still to take', text: 'Act now first: ideas Ready - verified, and a held position at its stop. Watch: the index levels and today\'s picks before they fire, and ideas not ready yet with their one reason. Info: quiet rows. Your open trades are on Trades.'},
    {part: 'case', title: 'One case file', text: 'Selecting an idea opens its case: Decision and Money needed per lot first, then Trade levels, Against the plan and Past results, then the option strike, its alerts, the AI note and your process note. Press 1-9 to bring a card into view, Esc to clear it.'},
    {part: 'case', title: 'Your decision, your order', text: 'Nothing is approved or ordered here. "Open Kite" opens Kite, where any order is yours. Charts are reference only: press F.'},
    {part: 'help', title: 'The ? sheet', text: 'Keys, sound, the glossary and this tour again. Done.'},
  ]);
  const SESSION_PHASES = new Set(['opening', 'live', 'last']);
  // 'start' = offer now (outside the session, not seen); 'chip' = wait as a button; 'none' = seen this version
  // Owner 10 Nov 2026 (the tour popped up by itself after the rebuild changed its version): a viewer who has seen ANY
  // version of the tour is never shown it by itself again; it stays one press away on the ? sheet.
  function decide({seenVersion, phaseId}) {
    if (seenVersion) return 'none';
    if (!phaseId || phaseId === 'unknown' || SESSION_PHASES.has(phaseId)) return 'chip';
    return 'start';
  }
  module.exports = {VERSION, STORE, STEPS, decide, SESSION_PHASES};
})();
