"use strict";
// T-2507 wave 1 (audit M7): the ONE reading of levels. Pure: no DOM, fetch, storage or clock. Decision support only.
//   levelsOfItem   a queue card's levels (entry, stop, targets, trigger, spot, reward:risk as served). T-2383 (owner
//                  30 Oct 07:08: "phone: glance AND decide"): moved out of desk-rows.js so the shell's Alert box shows a new
//                  idea's levels without the whole Desk row model.
//   positionLevels an open position's levels from the Tracker's one level block (level_sources, T-1311 / T-1529), built on
//                  the stop in force (lib/stop-in-force.js, T-2050: your plan > your GTT > core's rule stop); a tighter core
//                  trail rides along as its own labelled fact, never as the stop. Was desk-rows.js positionLevels.
//                  T-2507 B2: no Desk reader any more (the trades lane moved to Trades).
(function () {
  const {num} = require('./desk-logic/fmt-core.js');
  const {sourceWord, stopInForce} = require('./stop-in-force.js');
  const {fixed, sentenceMoney} = require('./ui-core/money.js');

  function levelsOfItem(item, idea) {
    const pay = (item && item.payload) || {};
    const c = pay.contract || idea?.contract || null;
    const d = pay.detail || {};
    // T-863: an APPROACHING idea has no entry or stop yet (staged.py stores 0.0): a level <= 0 is unset, never "0.00",
    // and the event's price is then the SPOT, never an entry
    const approaching = /^APPROACHING$/i.test(String(pay.event_type || idea?.status || ''));
    const set = v => (num(v) && v > 0 ? v : null);
    const entry = approaching ? null : set(idea?.entry ?? pay.price);
    // owner 19 Nov 2026: ONE stop per idea, the stop in force now (the server's stop_pair, core ideas/ideas/level_check.py);
    // the event's own stop (d.stop) is the stop at entry, read only when the card carries no pair
    const stop = approaching ? null : set(item?.stop_pair?.stop_now ?? d.stop ?? idea?.stop);
    const targets = d.targets ?? idea?.targets ?? [];
    // T-349 / T-1522: the server's reward_risk on the gate's basis, as served (the router attaches it on every path);
    // no reward:risk is worked out in the browser
    const rr = num(item?.reward_risk) ? item.reward_risk : null;
    return {pay, c, d, entry, stop, targets, rr, approaching, trigger: set(d.level), spot: set(d.spot ?? (approaching ? pay.price : null)), rrUsed: rr !== null ? (item?.rr_used || 'gate basis') : null};
  }
  // T-2111: the server's risk for one lot of a card (desk_action.py risk_1_lot.text, "Risk 1 lot: ₹2,380 (...)"), or ''
  const riskText = item => (item && item.risk_1_lot && typeof item.risk_1_lot.text === 'string' ? item.risk_1_lot.text : '');

  // T-3153 (owner 6 Nov 2026): the server's [rupees, share %, sessions] of an idea (desk_action.py plan_cost) in plain words, or ''
  const ideaCostText = cost => {
    if (!Array.isArray(cost) || cost.length !== 3 || !cost.every(v => Number.isFinite(v))) return '';
    const [rupees, share, sessions] = cost;
    return `Round trip ${sentenceMoney(rupees)} for 1 lot, ${share}% of the gain to target 1 (measured, from Kite quotes, ${sessions} sessions; charges in)`;
  };

  // T-1311 rule (owner 22 Oct ~14:50: "system should keep its own sl and mine for reference"): SL and targets are core's
  // own levels and the stop in force; the owner's GTT triggers and own stop ride along as "your GTT", for reference only.
  // T-1529: the Tracker always sends level_sources; a row without it has NO known core levels (`unavailable`: no targets),
  // shown as "levels UNAVAILABLE", never "NO STOP" and never the broker GTT triggers read as core's levels. T-2507 B2: the
  // Desk's trades lane is gone; this is the registry's reader of an owned trade's levels (lib/fact-homes.json
  // trade-levels): Trades reads every open leg's stop, trail and targets here (T-2513).
  // The stop is the Tracker's ONE answer (lib/stop-in-force.js: level_sources.in_force, else risk_now / risk_stop, the
  // same answer); a row with none of them keeps core's stop. `word` names its source; `status` is core's level status.
  function positionLevels(r) {
    const ls = r && r.level_sources && typeof r.level_sources === 'object' ? r.level_sources : null;
    const mia = ls && ls.mia && typeof ls.mia === 'object' ? ls.mia : null;
    const yours = ls && ls.yours && typeof ls.yours === 'object' ? ls.yours : {};
    const answer = stopInForce(r);
    const force = answer.known ? answer : null;
    const stop = force ? force.stop : mia && num(mia.stop) ? mia.stop : null;
    const source = force ? force.source : stop === null ? null : 'MIA_RULE';
    const word = force ? force.word : sourceWord(source);
    const targets = ((mia && mia.targets) || []).filter(num);
    const gtt = {stop: num(yours.gtt_stop) ? yours.gtt_stop : null, target: num(yours.gtt_target) ? yours.gtt_target : null, ownStop: num(yours.own_stop) ? yours.own_stop : null};
    // the stop in force is said once (as SL); the reference list leaves it out
    const gttStopRef = num(gtt.stop) && !(source === 'BROKER_GTT' && gtt.stop === stop) ? gtt.stop : null;
    const ownStopRef = num(gtt.ownStop) && !(source === 'USER_PLAN' && gtt.ownStop === stop) ? gtt.ownStop : null;
    const gttParts = [num(gttStopRef) ? `SL ${fixed(gttStopRef)}` : '', num(gtt.target) ? `T ${fixed(gtt.target)}` : ''].filter(Boolean);
    const yoursText = [gttParts.length ? `your GTT ${gttParts.join(' / ')}` : '', num(ownStopRef) ? `your stop ${fixed(ownStopRef)}` : ''].filter(Boolean).join(' · ');
    const sourceText = force && force.word && source !== 'MIA_RULE' ? ` (${force.word})` : '';
    const trail = force ? force.trail : null;
    const trailText = trail ? `${trail.word} ${fixed(trail.stop)}` : '';
    return {stop, source, word, sourceText, trail, trailText, targets, yours: gtt, yoursText, unavailable: !mia, status: mia ? mia.status ?? null : null};
  }

  module.exports = Object.freeze({levelsOfItem, riskText, ideaCostText, positionLevels});
})();
