'use client';
// T-3144 (owner decision 6 Nov 2026): Backtest > My strategies: one card per live setup, what it is, how it is doing going forward and
// the research figure beside it. The server counts every figure (GET /api/ideas/my-strategies: the paper ledger after each close, real
// quotes only); only a signal's move is worked out here, from its own entry and exit. Owner only. Nothing here approves or orders anything.
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {POLL_DEFAULTS} from '@/hooks/query-core';
import {fixed, sentenceMoney, signedNumber} from '@/lib/ui-core/money';
import {istClock} from '@/lib/ist-format';

const signedR = v => (typeof v === 'number' ? `${v >= 0 ? '+' : ''}${v.toFixed(3)} R` : 'not yet');
const moneyOrWait = v => (typeof v === 'number' ? sentenceMoney(v, {sign: true}) : 'not yet');
const WHO = {all: 'stocks and indexes', stock: 'stocks', index: 'indexes', other_index: 'other indexes', NIFTY: 'NIFTY', BANKNIFTY: 'BANKNIFTY'};

/** The lines of one setup's card, each a plain sentence. */
export function strategyLines(s) {
  const f = s.forward;
  const b = s.backtest || {};
  return [
    `${s.average} ${s.fast}/${s.slow}, ${s.timeframe_minutes} min ${s.direction}, on ${s.watchlist ? (s.watchlist.length ? s.watchlist.join(', ') : 'nothing: its watchlist is empty, so it fires nothing') : WHO[s.universe] || s.universe}.`,
    ...(s.watchlist && s.watchlist.length ? ['Watchlist chosen after seeing the backtest, so selection bias applies.'] : []),
    ...(s.grade_label ? [`${s.grade_label}.`] : []),        // T-3233: the grade with its record, read with the forward record
    ...(s.grade_forward ? [s.grade_forward] : []),
    ...(s.weight ? [`Weight: ${s.weight}.`] : []),
    ...(s.live_note ? [`${s.live_note}.`] : []),
    f && f.trades
      ? `Going forward: ${signedR(f.mean_net_r)} a trade on ${f.trades} trades over ${f.sessions} session${f.sessions === 1 ? '' : 's'}, ${f.win_pct} % wins, ${moneyOrWait(f.net_rupees)} after costs for one lot.`
      : 'Going forward: no finished trade with a recorded quote yet.',
    ...(f && f.unpriced ? [`${f.unpriced} more with no recorded quote, kept out of the result.`] : []),
    `Today: ${s.today} idea${s.today === 1 ? '' : 's'}.`,
    ...(typeof b.net_r === 'number' ? [`The research figure: ${signedR(b.net_r)} on ${b.trades ?? '?'} trades${typeof b.win_pct === 'number' ? `, ${b.win_pct} % wins` : ''}${typeof b.after_decay_r === 'number' ? `; after modelled time decay ${signedR(b.after_decay_r)}` : ''}.`] : []),
    s.evidence,
  ];
}

export function strategyCard(s, line) {
  return {
    id: `my-strategy-${s.id}`, title: s.name,
    chip: <span className="ui-chip" data-tone={s.enabled ? 'info' : 'mute'}>{s.enabled ? 'ALERTS ON' : 'OFF'}</span>,
    body: <div data-testid="my-strategy-card" data-family={s.family}>
      <p className="ui-small" data-testid="my-strategy-line"><strong>{line}</strong></p>
      {strategyLines(s).map(text => <p key={text} className="ui-small">{text}</p>)}
    </div>,
  };
}

const sideLine = (name, side) => (side
  ? `${name}: ${side.trades} trades, ${side.win_pct ?? 'no'} % wins, ${signedR(side.mean_net_r)}, ${moneyOrWait(side.net_rupees_1_lot ?? side.net_rupees)}${side.not_counted ? `, ${side.not_counted} with no recorded quote kept out` : ''}. ${side.label}.`
  : `${name}: not known.`);

/** Owner 7 Nov 2026: one signal's move against its call, in a sentence. The day card is the closed session's record, so this
 *  is the contract's own move from entry to exit, with the exit's time and the session named; it reads no quote. A bought
 *  CE or PE gains when the call is right. Only a contract names a side; anything else says no call. */
export function signalMoveLine(x, session) {
  const type = /(CE|PE)$/.exec(String(x.tradingsymbol || ''))?.[1];
  const call = type === 'CE' ? 'CE, bullish' : type === 'PE' ? 'PE, bearish' : '';
  const name = x.symbol || x.tradingsymbol;
  if (!call) return `${name}: no call.`;
  if (typeof x.entry !== 'number' || typeof x.exit !== 'number' || !x.entry) return `${name} · ${call} · no entry and exit recorded, so no figure.`;
  const pct = (x.exit - x.entry) / x.entry * 100;
  const word = Number(pct.toFixed(1)) === 0 ? 'no move' : pct > 0 ? 'with the call' : 'against the call';
  return `${name} · ${call} · ${signedNumber(pct, 1, ' %')} on the contract, entry ${fixed(x.entry)} to exit ${fixed(x.exit)} · ${word} · exit ${istClock(x.exit_at)}, ${session}.`;
}

/** The end-of-day card's lines, each a plain sentence: three sides of the session, then what each caught and each setup's signals. */
export function dayLines(day) {
  if (!day || !day.session) return ['The first comparison appears after the first session\'s close.'];
  const only = day.caught_only_by || {}, list = a => (a && a.length ? a.join(', ') : 'none');
  return [
    sideLine('My strategies', day.sides.my_strategies),
    sideLine('The system\'s paper trades', day.sides.system),
    day.sides.owner ? `Your trades: ${day.sides.owner.trades}, ${day.sides.owner.win_pct ?? 'no'} % wins, ${moneyOrWait(day.sides.owner.net_rupees)}. ${day.sides.owner.label}.` : `Your trades: not known (${day.tracker_reason || 'no answer'}).`,
    `Only My strategies caught: ${list(only.my_strategies)}. Only the system: ${list(only.system)}. Only you: ${list(only.owner)}.`,
    `On both My strategies and the system: ${list(day.overlap?.my_and_system)}. On My strategies and your trades: ${list(day.overlap?.my_and_owner)}.`,
    ...(day.strategies || []).filter(s => s.signals.length).map(s => `${s.name}: ${s.signals.length} signal${s.signals.length === 1 ? '' : 's'}, you took ${s.taken}, missed ${s.missed}.${s.signals.filter(x => x.taken).map(x => ` ${x.tradingsymbol}: entry ${x.owner[0].entry_diff ?? '?'} and exit ${x.owner[0].exit_diff ?? '?'} from the signal's, yours ${moneyOrWait(x.owner[0].net)}, the signal's ${moneyOrWait(x.net_rupees_1_lot)} a lot.`).join('')}`),
    ...(day.strategies || []).flatMap(s => s.signals.map(x => signalMoveLine(x, day.session))),
    ...((day.owner_not_signalled || []).length ? [`You took and no setup signalled: ${day.owner_not_signalled.map(t => t.tradingsymbol).join(', ')}.`] : []),
  ];
}

export function useMyStrategyCards() {
  const q = useQuery({queryKey: ['my-strategies'], ...POLL_DEFAULTS, queryFn: ({signal}) => getJson('/api/ideas/my-strategies', {signal})});
  const d = useQuery({queryKey: ['my-strategies-day'], ...POLL_DEFAULTS, queryFn: ({signal}) => getJson('/api/ideas/my-strategies/day', {signal})});
  const data = q.data;
  if (!data || !Array.isArray(data.strategies)) return [];
  return [{id: 'my-strategies-day', title: d.data?.session ? `The day against your trades, ${d.data.session}` : 'The day against your trades',
    chip: <span className="ui-chip" data-tone="mute">OWNER ONLY</span>,
    body: <div data-testid="my-strategies-day">{dayLines(d.data).map(text => <p key={text} className="ui-small">{text}</p>)}</div>},
  ...data.strategies.map(s => strategyCard(s, data.line))];
}
