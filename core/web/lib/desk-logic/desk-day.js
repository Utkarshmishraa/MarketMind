"use strict";
// T-1323 / T-1833: the Day Review view (Trades' day-vs-ideas card reads dayReviewView through lib/desk-shared.ts).
// T-3266: the old Desk's carry, NIFTY card and warning facts and desk-model.js, which re-exported them, are deleted with
// the old Desk. Pure.
(function () {
  const {num} = require('./fmt-core.js');
  const {sentenceMoney} = require('../ui-core/money.js');   // T-2507: the shared money formats
  // T-1323: the evening review (GET /personal/day-review): your trades | core's paper ideas, the facts, the unavailable parts
  function dayReviewView(body) {
    if (!body || typeof body !== 'object') return {available: false, text: 'The day review could not be read.'};
    const unavailable = (Array.isArray(body.unavailable) ? body.unavailable : []).filter(u => u && typeof u === 'object')
      .map(u => ({part: String(u.part || 'part'), reason: String(u.reason || 'no reason given')}));
    const missing = re => unavailable.find(u => re.test(u.part)) || null;
    const n = v => (num(v) ? String(v) : '—');
    const y = body.yours && typeof body.yours === 'object' ? body.yours : null, m = body.mia && typeof body.mia === 'object' ? body.mia : null;
    const yours = {title: 'Your trades', tag: 'from your Kite fills',   // T-3811: words, not a caps tag
      unavailable: y ? null : (missing(/your|trade/i)?.reason || 'not reported'),
      rows: y ? [{k: 'Trades', v: n(y.trades)}, {k: 'Wins / losses', v: `${n(y.wins)} / ${n(y.losses)}`},
        {k: 'Net after costs', v: sentenceMoney(y.net, {sign: true}), tone: num(y.net) ? (y.net < 0 ? 'crit' : 'up') : ''},
        {k: 'Weak entries (reward:risk under the minimum)', v: n(y.weak_entries), tone: num(y.weak_entries) && y.weak_entries > 0 ? 'act' : ''},
        {k: 'Flips (opposite side soon after a loss)', v: n(y.flips), tone: num(y.flips) && y.flips > 0 ? 'act' : ''}] : [],
      byUnderlying: y && Array.isArray(y.by_underlying) ? y.by_underlying.filter(Boolean).map(u => ({k: String(u.underlying || '—'), v: `${n(u.trades)} trade${u.trades === 1 ? '' : 's'} · ${sentenceMoney(u.net, {sign: true})}`, tone: num(u.net) && u.net < 0 ? 'crit' : ''})) : []};
    const mia = {title: 'Paper ideas', tag: 'SIMULATED · PAPER', unavailable: m ? null : (missing(/mia|idea|paper/i)?.reason || 'not reported'),
      label: m ? [m.label, m.source].filter(Boolean).join(' · ') : '',
      rows: m ? [{k: 'Ideas alerted', v: n(m.ideas_alerted)}, {k: 'T1 before stop', v: n(m.t1_before_stop)}, {k: 'Stopped', v: n(m.stopped)}, {k: 'Still open', v: n(m.open)},
        {k: 'Net after costs (paper, 1 lot)', v: sentenceMoney(m.net_after_costs, {sign: true}), tone: num(m.net_after_costs) ? (m.net_after_costs < 0 ? 'crit' : 'up') : ''}] : []};
    const overlap = (Array.isArray(body.overlap) ? body.overlap : []).filter(Boolean)
      .map(o => (typeof o === 'string' ? o : String(o.text || [o.underlying || o.symbol || o.contract, o.note || o.outcome].filter(Boolean).join(' · ') || '—')));
    return {available: true, date: body.date || null, asOf: body.as_of || null, label: body.label || 'Facts, not advice', yours, mia, overlap,
      facts: (Array.isArray(body.facts) ? body.facts : []).filter(Boolean).map(String), unavailable};
  }

  module.exports = Object.freeze({dayReviewView});
})();
