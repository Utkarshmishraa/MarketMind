// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
"use strict";

// T-2050 (live 26 Oct, NIFTY 22600 CE: the Desk said 150.60, Trades 120 and the Chart "to your stop" ~107.3 for ONE
// position): the ONE stop of an open leg every web reader shows. The Tracker decides it (trade_tracker/personal_trades.py
// stop_in_force, T-2003: your own plan stop > your broker GTT stop > MIA's rule stop with its trail) and sends it as
// level_sources.in_force; risk_now.stop (Tracker view) and risk_stop (the /monitor row) are the same answer. A trailed
// MIA stop that is TIGHTER than the stop in force is a second, labelled fact ("MIA trail 150.60"), never "the stop".
// Side-generic: a long's stop is below the price (tighter = higher), a short's above (tighter = lower). Pure.
const num = v => typeof v === 'number' && Number.isFinite(v);
const obj = v => (v && typeof v === 'object' ? v : null);

// Source words: the Tracker's STOP_PRECEDENCE names (USER / USER_AT_ENTRY are the older spellings of your own stop).
const SOURCE_WORD = Object.freeze({USER_PLAN: 'your plan', USER: 'your plan', USER_AT_ENTRY: 'your plan', BROKER_GTT: 'GTT', MIA_RULE: 'rule'});
const sourceWord = s => SOURCE_WORD[String(s || '').toUpperCase()] || null;
const isShort = row => String(row?.side || '').toUpperCase() === 'SELL';
const {fixed} = require('./ui-core/money.js');   // T-2507 audit M5: the one price format

/** {stop, source, word, known, trail, text}. `known` = the row carries an in-force answer at all (level_sources.in_force,
 *  risk_now or risk_stop); without one `stop` is null. `trail` = {stop, word} of MIA's stop when it is not the stop in
 *  force and lies tighter than it (or the only stop when none is in force is never a trail). */
function stopInForce(row) {
  const r = obj(row) || {};
  const ls = obj(r.level_sources);
  const force = obj(ls?.in_force);
  const risk = obj(r.risk_now);
  let stop = null, source = null, known = false;
  if (force) { known = true; stop = num(force.stop) ? force.stop : null; source = stop === null ? null : force.source || null; }
  else if (risk) { known = true; stop = num(risk.stop) ? risk.stop : null; source = stop === null ? null : risk.stop_source || null; }
  else if ('risk_stop' in r) { known = true; stop = num(r.risk_stop) ? r.risk_stop : null; source = stop === null ? null : r.risk_stop_source || null; }
  const mia = obj(ls?.mia);
  const miaStop = mia && num(mia.stop) ? mia.stop : null;
  const sign = isShort(r) ? -1 : 1;
  const tighter = miaStop !== null && stop !== null && String(source).toUpperCase() !== 'MIA_RULE' && sign * (miaStop - stop) > 0;
  const trail = tighter ? {stop: miaStop, word: mia.trailed ? 'Rule trail' : 'Rule stop'} : null;
  const word = sourceWord(source);
  const inForce = stop === null ? null : `${trail ? 'your stop in force ' : ''}${fixed(stop)}${word ? ` (${word})` : ''}`;
  const text = trail ? `${trail.word} ${fixed(trail.stop)} · ${inForce}` : inForce;
  return {stop, source, word, known, trail, text};
}

// T-2219 (live 29 Oct, NIFTY NOV 22700 CE: Trades "STOP REACHED" at LTP 507 over a stop of 400.65 because of a 28 Oct
// 09:15 STOP_HIT at 376; the Desk said HOLD): "stop reached" is the CURRENT state, the one rule every reader uses.
//  1. With a price and a stop in force: the price at or through that stop, side-generic (a long at or below it, a short
//     at or above it). A price back on the safe side is a recovery: not reached, whatever hit came before.
//  2. Without a price: a stop hit (STOP_HIT / TRAILING_STOP_HIT) from the current session (`sameSession(at)`, the Desk's
//     T-366 rule: an earlier day's stop never raises today's alarm) and newer than the latest stop change.
// `hit` = that latest stop hit after the latest stop change (its time is "since"), else null. Pure.
const HIT_TYPES = new Set(['STOP_HIT', 'TRAILING_STOP_HIT']);
const STOP_CHANGE_TYPES = new Set(['TRAIL_MOVED', 'STOP_TRAILED', 'STOP_TO_COST', 'USER_STOP_MOVED']);
const eventType = e => String((e && (e.type || e.event_type)) || '').toUpperCase();
const eventAt = e => Date.parse((e && (e.at || e.event_at)) || '');
function stopReachedNow(row, {sameSession} = {}) {
  const r = obj(row) || {};
  const stop = stopInForce(r).stop;
  const ltp = num(r.ltp) ? r.ltp : null;
  const events = (Array.isArray(r.events) ? r.events : []).filter(e => obj(e) && Number.isFinite(eventAt(e)));
  const lastChange = Math.max(-Infinity, ...events.filter(e => STOP_CHANGE_TYPES.has(eventType(e))).map(eventAt));
  const hit = events.filter(e => HIT_TYPES.has(eventType(e)) && eventAt(e) > lastChange).sort((a, b) => eventAt(b) - eventAt(a))[0] || null;
  if (stop !== null && ltp !== null) {
    const through = (isShort(r) ? -1 : 1) * (ltp - stop) <= 0;
    return {reached: through, stop, ltp, hit: through ? hit : null, basis: 'price'};
  }
  const fresh = hit && typeof sameSession === 'function' && sameSession(hit.at || hit.event_at) ? hit : null;
  return {reached: Boolean(fresh), stop, ltp, hit: fresh, basis: fresh ? 'event' : 'none'};
}

module.exports = {SOURCE_WORD, sourceWord, stopInForce, stopReachedNow};
