"use strict";
// T-2507 (design 8.1 / 8.2 Desk, owner 31 Oct 2026): "Against the plan", one Desk line placing the selected idea against
// the day's NIFTY plan ("Plan: calls above 24,350 · now 24,410 · agrees"). The plan itself (its levels, bias, status and
// history) lives on the Dashboard (components/dashboard/NiftyPlanCard.jsx); this reads the same GET /premarket-plan
// `session_plan.today.levels` and words its levels with the plan's own formatter (lib/ui-core/nifty-plan.js planLevel).
// Context only: it never moves a card between lanes, approves, sizes or orders anything. Segment-generic: a bought call,
// a sold put and a long stock all lean up; a bought put, a sold call and a short stock lean down.
(function () {
  const {planLevel} = require('../ui-core/nifty-plan.js');
  const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
  const root = s => String(s || '').toUpperCase().replace(/\s+/g, '');

  /** 'up' | 'down' | null: which way the idea needs the market to move. */
  function leanOf({optionType, side}) {
    const sell = String(side || '').toUpperCase() === 'SELL';
    const ot = String(optionType || '').toUpperCase();
    if (ot === 'CE') return sell ? 'down' : 'up';
    if (ot === 'PE') return sell ? 'up' : 'down';
    if (['BUY', 'SELL'].includes(String(side || '').toUpperCase())) return sell ? 'down' : 'up';
    return null;
  }

  /**
   * subject {underlying, optionType, side}; sessionPlan = GET /premarket-plan session_plan; nifty = NIFTY's price now
   * (number or null). -> {state: 'agrees' | 'not-yet' | 'no-price' | 'no-plan' | 'other' | 'no-side', text}
   */
  function againstPlan(subject, sessionPlan, nifty) {
    const s = subject || {};
    if (root(s.underlying) !== 'NIFTY') return {state: 'other', text: `The day's plan is for NIFTY; this idea is on ${s.underlying || 'another symbol'}`};
    const lean = leanOf(s);
    if (!lean) return {state: 'no-side', text: 'Side not known, so it cannot be placed against the plan'};
    const lv = sessionPlan && sessionPlan.today && sessionPlan.today.levels ? sessionPlan.today.levels : null;
    const level = lv ? num(lean === 'up' ? lv.bullish_above : lv.bearish_below) : null;
    if (level === null) return {state: 'no-plan', text: `No NIFTY ${lean === 'up' ? 'calls-above' : 'puts-below'} level in today's plan`};
    const head = `Plan: ${lean === 'up' ? 'calls above' : 'puts below'} ${planLevel(level)}`;
    const now = num(nifty);
    if (now === null) return {state: 'no-price', text: `${head} · NIFTY price not available`};
    const agrees = lean === 'up' ? now > level : now < level;
    return {state: agrees ? 'agrees' : 'not-yet', text: `${head} · now ${planLevel(now)} · ${agrees ? 'agrees' : 'not yet'}`};
  }

  module.exports = Object.freeze({againstPlan, leanOf});
})();
