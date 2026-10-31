// T-993 (owner 17 Oct 2026; finding T-981 on his own trades: gains peak around 10:40 and are then given back, quick
// re-entries lose): the words of the three keep-the-gains facts. The trades service computes every figure
// (core/trades/keep_gains.py: kept_today, after_exit, gave_back_sessions, served in the positions `day` block); this file
// only words them. Facts about the owner's own trades, never buy or sell advice; nothing blocks, gates or sizes a trade
// (D-006). Pure: the clock comes in as `now` (the page's shared clock).
import {kpiMoney, sentenceMoney} from './ui-core/money.js';
import {istClock, istDate} from './ist-format.js';

const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const obj = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : null);
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

/**
 * Trades › Today, beside Net today: "Best today ₹8,200 at 10:41 · kept 62% · 3 trades since".
 * -> {state, line, value, givenBack, reason}: `value` is the amount given back for the KPI face ("₹3,116"), `line` the
 * Kept today line; `reason` says why there is no line (not recorded yet, no gain today, day net unknown).
 */
export function keptTodayLine(kept) {
  const k = obj(kept);
  if (!k) return {state: 'NOT_SERVED', line: '', value: null, givenBack: null, reason: 'the trades service did not send the day’s best point'};
  const best = num(k.best), given = num(k.given_back), since = num(k.trades_since), pct = num(k.kept_pct);
  const when = k.best_at ? istClock(k.best_at) : '';
  const bestWords = best === null ? '' : `Best today ${sentenceMoney(best)}${when ? ` at ${when}` : ''}`;
  const sinceWords = since === null ? '' : plural(since, 'trade since', 'trades since');
  if (k.state === 'OK') {
    return {state: 'OK', line: [bestWords, `kept ${pct}%`, sinceWords].filter(Boolean).join(' · '),
      value: kpiMoney(given), givenBack: given, reason: ''};
  }
  if (k.state === 'NO_GAIN') {
    return {state: 'NO_GAIN', line: ['No gain to keep yet today', sinceWords].filter(Boolean).join(' · '), value: kpiMoney(0), givenBack: 0,
      reason: ''};
  }
  if (k.state === 'UNKNOWN') return {state: 'UNKNOWN', line: bestWords, value: null, givenBack: null, reason: `Not known now: ${k.reason || 'the day net is not known'}`};
  return {state: 'NOT_RECORDED', line: '', value: null, givenBack: null, reason: `Best point not recorded yet: ${k.reason || 'recording starts at the first live pass of the session'}`};
}

/**
 * The Desk's after-exit card, shown from a personal exit until `show_until` on the page's clock, then gone:
 * "Re-entries within 5 min: 1 of 7 won, net −₹3,400 (last 30 days)". -> null when there is nothing to show.
 */
export function afterExitCard(afterExit, now) {
  const a = obj(afterExit);
  const until = a && a.show_until ? Date.parse(a.show_until) : NaN;
  const exitAt = a && a.exit_at ? Date.parse(a.exit_at) : NaN;
  if (!a || !Number.isFinite(until) || !Number.isFinite(exitAt) || !(now >= exitAt && now < until)) return null;
  const mins = Math.max(0, Math.floor((now - exitAt) / 60000));
  const r = obj(a.record);
  const window = num(a.window_minutes), lookback = r ? num(r.lookback_days) : null;
  const n = r ? num(r.reentries) : null, won = r ? num(r.won) : null, net = r ? num(r.net) : null;
  const record = !r ? 'Your re-entry record is not available.'
    : n === 0 ? `No re-entries within ${window} min of an exit in the last ${lookback} days.`
      : `Re-entries within ${window} min: ${won} of ${n} won, net ${sentenceMoney(net, {sign: true})} (last ${lookback} days)`;
  const unknown = r && num(r.unknown) ? ` · ${plural(r.unknown, 're-entry', 're-entries')} with unknown P&L left out` : '';
  return {title: `You exited ${a.name || a.underlying || 'a trade'} ${mins < 1 ? 'less than 1 min' : plural(mins, 'min', 'min')} ago`,
    record: `${record}${unknown}`, underlying: a.underlying || null, until: a.show_until,
    note: 'Your own trades, same underlying, options, futures and equity alike. A fact, not advice; nothing is blocked.',
    basis: r?.basis || ''};
}

/**
 * Trades › History › Performance: the last sessions' best point, close and amount given back, newest first.
 * -> {rows: [{key, date, best, close, gaveBack}], empty, basis}
 */
export function gaveBackRows(record) {
  const g = obj(record);
  const rows = (Array.isArray(g?.rows) ? g.rows : []).filter(obj).map(r => ({key: r.session, date: istDate(`${r.session}T12:00:00+05:30`),
    best: r.recorded ? sentenceMoney(num(r.best)) : 'not recorded',
    close: num(r.close) === null ? 'not kept' : sentenceMoney(num(r.close), {sign: true}),
    gaveBack: r.recorded && num(r.given_back) !== null ? sentenceMoney(num(r.given_back)) : '—'}));
  return {rows, basis: g?.basis || '',
    empty: g ? 'No finished session recorded yet. The best point is recorded from the first live session after this change.'
      : 'The trades service did not send the per-session record.'};
}
