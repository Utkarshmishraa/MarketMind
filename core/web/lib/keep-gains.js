// T-993 (owner 17 Oct 2026; finding T-981 on his own trades: gains peak around 10:40 and are then given back, quick
// re-entries lose): the words of the after-exit card. The trades service computes every figure
// (core/trades/keep_gains.py: kept_today, after_exit, gave_back_sessions, served in the positions `day` block); this file
// only words them. Facts about the owner's own trades, never buy or sell advice; nothing blocks, gates or sizes a trade
// (D-006). Pure: the clock comes in as `now` (the page's shared clock).
import {sentenceMoney} from './ui-core/money.js';

const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const obj = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : null);
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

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

