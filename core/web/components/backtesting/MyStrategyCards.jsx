'use client';
// T-3144 (owner decision 6 Nov 2026): Backtest > My strategies: one card per live setup, what it is, how it is doing going forward and
// the research figure beside it. The server counts every figure (GET /api/ideas/my-strategies: the paper ledger after each close, real
// quotes only); nothing is computed here. Owner only. Nothing here approves or orders anything.
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {POLL_DEFAULTS} from '@/hooks/query-core';

const signedR = v => (typeof v === 'number' ? `${v >= 0 ? '+' : ''}${v.toFixed(3)} R` : 'not yet');
const rupees = v => (typeof v === 'number' ? `${v >= 0 ? '+' : '-'}₹${Math.abs(v).toLocaleString('en-IN')}` : 'not yet');
const WHO = {all: 'stocks and indexes', stock: 'stocks', index: 'indexes', other_index: 'other indexes', NIFTY: 'NIFTY', BANKNIFTY: 'BANKNIFTY'};

/** The lines of one setup's card, each a plain sentence. */
export function strategyLines(s) {
  const f = s.forward;
  const b = s.backtest || {};
  return [
    `${s.average} ${s.fast}/${s.slow}, ${s.timeframe_minutes} min ${s.direction}, on ${WHO[s.universe] || s.universe}.`,
    f && f.trades
      ? `Going forward: ${signedR(f.mean_net_r)} a trade on ${f.trades} trades over ${f.sessions} session${f.sessions === 1 ? '' : 's'}, ${f.win_pct} % wins, ${rupees(f.net_rupees)} after costs for one lot.`
      : 'Going forward: no finished trade with a recorded quote yet.',
    ...(f && f.unpriced ? [`${f.unpriced} more with no recorded quote, kept out of the result.`] : []),
    `Today: ${s.today} idea${s.today === 1 ? '' : 's'}.`,
    `The research figure: ${signedR(b.net_r)} on ${b.trades ?? '?'} trades${typeof b.win_pct === 'number' ? `, ${b.win_pct} % wins` : ''}.`,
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

export function useMyStrategyCards() {
  const q = useQuery({queryKey: ['my-strategies'], ...POLL_DEFAULTS, queryFn: ({signal}) => getJson('/api/ideas/my-strategies', {signal})});
  const data = q.data;
  if (!data || !Array.isArray(data.strategies)) return [];
  return data.strategies.map(s => strategyCard(s, data.line));
}
