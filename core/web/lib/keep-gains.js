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
 * T-2691 (2 Nov 2026: best +39,918 at 12:16, closed +11,839): Trades › Today's advisory lines, the trades service's
 * words (core/trades/keep_gains.py advisories, served as day.keep_advisories): today's P&L has given back more than your
 * give-back line of its best; you re-entered an underlying within your cool-down minutes of a losing exit. Words only:
 * nothing is blocked (D-006). -> [{key, text}] (empty when the service sent none).
 */
export function keepAdvisoryLines(day) {
  const list = Array.isArray(obj(day)?.keep_advisories) ? day.keep_advisories : [];
  return list.filter(a => obj(a) && typeof a.text === 'string' && a.text)
    .map((a, i) => ({key: `${a.kind || 'advisory'}-${i}`, kind: a.kind || '', text: a.text}));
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

const LOSING_NAMES = {THIN: 'Thin contracts', OWN_CALL: 'Own calls'};

/**
 * T-993 part 3, Trades › History › Performance: the trade types that lost you money over the lookback, one checklist
 * line each, from the analytics read's `losing_types` (core/trades/analytics.py losing_types; only types with a net
 * below zero are sent): "Own calls: 45 of 123 won, net −₹4,580 (60 days)". Facts about your own trades, never advice.
 * -> {lines: [{key, text, unpriced}], empty, notes: [..], unavailable}
 */
export function losingTypeLines(losingTypes) {
  const l = obj(losingTypes);
  if (!l) return {lines: [], empty: '', notes: [], unavailable: 'Not available: the trades service did not send the trade-type record.'};
  if (l.state !== 'OK') return {lines: [], empty: '', notes: [], unavailable: `Not available: ${l.reason || 'the trade-type record is not known'}.`};
  const days = num(l.lookback_days);
  const lines = (Array.isArray(l.rows) ? l.rows : []).filter(obj).map(r => ({key: r.type,
    text: `${LOSING_NAMES[r.type] || 'Other trades'}: ${num(r.wins) ?? 0} of ${num(r.trades) ?? 0} won, net ${sentenceMoney(num(r.net_pnl), {sign: true})} (${days} days)`,
    unpriced: num(r.n_unpriced) ? `${plural(r.n_unpriced, 'trade', 'trades')} without a known result left out of the net` : ''}));
  const notes = [];
  const unknownBand = num(l.band_unknown), notChecked = num(l.not_checked);
  if (unknownBand) notes.push(`${plural(unknownBand, 'trade has', 'trades have')} no recorded contract volume, so ${unknownBand === 1 ? 'it is' : 'they are'} not counted as thin.`);
  if (notChecked) notes.push(`${plural(notChecked, 'trade is', 'trades are')} not matched to the ideas yet, so not counted as own calls.`);
  if ((Array.isArray(l.not_told) ? l.not_told : []).some(n => obj(n)?.type === 'BEFORE_TRIGGER')) {
    notes.push('Ideas taken before they triggered are not listed: the stored trades cannot tell them apart, so they count as own calls.');
  }
  return {lines, empty: `No losing trade type in the last ${days} days.`, notes, unavailable: ''};
}
