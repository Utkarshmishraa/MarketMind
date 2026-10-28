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
const SOURCE_WORD = Object.freeze({USER_PLAN: 'your plan', USER: 'your plan', USER_AT_ENTRY: 'your plan', BROKER_GTT: 'GTT', MIA_RULE: 'MIA rule'});
const sourceWord = s => SOURCE_WORD[String(s || '').toUpperCase()] || null;
const isShort = row => String(row?.side || '').toUpperCase() === 'SELL';
const fmt = v => (num(v) ? v.toFixed(2) : '—');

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
  const trail = tighter ? {stop: miaStop, word: mia.trailed ? 'MIA trail' : 'MIA rule stop'} : null;
  const word = sourceWord(source);
  const inForce = stop === null ? null : `${trail ? 'your stop in force ' : ''}${fmt(stop)}${word ? ` (${word})` : ''}`;
  const text = trail ? `${trail.word} ${fmt(trail.stop)} · ${inForce}` : inForce;
  return {stop, source, word, known, trail, text};
}

module.exports = {SOURCE_WORD, sourceWord, stopInForce};
