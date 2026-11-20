'use client';
// T-3527 (owner 14 Nov 2026, multi-leg strategies Phase 2): Trades > Strategies. The trades service's workbench read
// (hooks/useStrategyWorkbench): the groupings suggested for you to confirm, your strategies, and every open leg as its
// own one-leg strategy, each a card in the page's vertical columns (StrategyCard). Owner only (the Trades page shows
// anyone else one private line). Decision support only: nothing here places, modifies or cancels an order.
import {useState} from 'react';
import {PageLayout} from '@/components/ui';
import {useStrategyWorkbench} from '@/hooks/useStrategyWorkbench';
import {strategyCards} from './StrategyCard';
import {usePortfolioRisk} from '../PortfolioRisk';
import {kpiMoney} from '@/lib/ui-core/money.js';
import AccountSelector from '@/components/ui/AccountSelector';

const isNum = v => typeof v === 'number' && Number.isFinite(v);
// UI spec TS5 (16 Nov: the page had no summary): a KPI strip of the trades service's own figures, nothing summed here:
// strategies and legs (counts), suggestions waiting for you, the book's 1 % move and worst modelled change (the
// portfolio-risk read), and the margin now of the one account it is read for (two accounts are never added).
export function strategyKpis(workbench, risk, {loading = false} = {}) {
  const n = k => (Array.isArray(workbench?.[k]) ? workbench[k].length : 0);
  // T-3811 (live 17 Nov: "If the index moves 1 %: Not available" with no reason while the cards had figures): the
  // underlyings the book total could not include are named; never a partial sum here
  const gaps = (risk?.greeks?.by_underlying || []).filter(u => !isNum(u.delta_rupees_1pct)).map(u => u.underlying);
  const why = risk ? (gaps.length ? `Not modelled for ${gaps.join(', ')} (no usable price), so no total` : undefined) : 'Portfolio risk not read yet';
  // T-3931 (live 17 Nov: under Both "Margin now ₹1.55 L" was Account B's alone, unnamed): with more than one account
  // the tile names the account whose margin it shows and says the others beside it (their own figure, or not read);
  // accounts are never added together
  const accounts = Object.entries(risk?.margin || {});
  const margins = accounts.filter(([, m]) => m?.state === 'ok' && isNum(m.margin));
  const accountName = ([id, m]) => m?.account?.label || id;
  const others = margins.length ? accounts.filter(([id]) => id !== margins[0][0])
    .map(a => `${accountName(a)}: ${a[1]?.state === 'ok' && isNum(a[1].margin) ? kpiMoney(a[1].margin) : a[1]?.word || 'not read'}`) : [];
  // T-3931 (live 17 Nov: "4 · 0 grouped · 4 single legs" over two hedged pairs): the tile counts what the page draws:
  // your grouped strategies, the groupings suggested to you (the hedged pairs of the Open tab) and the legs on no
  // card of their own (strategyCards' rule: a leg on a grouping is not a single leg again)
  const onCard = new Set([...(workbench?.suggestions || []), ...(workbench?.strategies || [])]
    .flatMap(s => (s?.legs || []).map(l => l?.leg_key)).filter(Boolean));
  const single = (workbench?.single_legs || []).filter(s => !(s?.legs || []).length || !(s.legs || []).every(l => onCard.has(l?.leg_key))).length;
  const count = (k, one, many) => (k ? `${k} ${k === 1 ? one : many}` : '');
  const worst = risk?.stress?.worst;
  const delta = risk?.greeks?.total?.delta_rupees_1pct;
  return [
    {id: 'strategies', label: 'Strategies', loading: loading && !workbench, value: workbench ? String(n('strategies') + n('suggestions') + single) : null,
      change: workbench ? [count(n('strategies'), 'grouped', 'grouped'), count(n('suggestions'), 'suggested grouping', 'suggested groupings'),
        `${single} single leg${single === 1 ? '' : 's'}`].filter(Boolean).join(' · ') : '',
      help: 'Your grouped strategies, the groupings suggested to you (such as a hedged pair) and each open leg on its own.'},
    {id: 'waiting', label: 'Waiting for you', loading: loading && !workbench, value: workbench ? String(n('suggestions')) : null,
      change: 'suggested groupings', help: 'Groupings MarketMind suggests; you confirm or leave them. Nothing is sent to Kite.'},
    {id: 'delta', label: 'If the index moves 1 %', value: isNum(delta) ? kpiMoney(delta, {sign: true}) : null, reason: isNum(delta) ? undefined : why || 'Not known',
      help: 'All open legs together, modelled (the portfolio risk read).'},
    {id: 'worst', label: 'Worst modelled change', value: isNum(worst?.change) ? kpiMoney(worst.change, {sign: true}) : null,
      change: worst?.what || '', reason: isNum(worst?.change) ? undefined : why || 'Not modelled yet', help: 'The worst stress scenario of the open legs, modelled; not a forecast.'},
    {id: 'margin', label: margins.length && accounts.length > 1 ? `Margin now · ${accountName(margins[0])}` : 'Margin now', value: margins.length ? kpiMoney(margins[0][1].margin) : null,
      change: others.join(' · '),
      reason: margins.length ? undefined : why || 'Margin not read', help: 'Kite’s margin for the open legs of one account at the market price now; a card’s own Margin prices each leg at its entry price, so the two differ by the premium’s move since entry. Accounts are never added together.'},
  ];
}
import styles from './Strategies.module.css';

/** The view for a given workbench answer (pure apart from its handlers; tests render it with a fixed answer). */
export function StrategiesBoard({data, risk = null, loading = false, error = '', onConfirm = null, onDissolve = null, busyId = null, errors = {}}) {
  const label = 'Trades · Strategies';
  const cards = data ? strategyCards(data, {onConfirm, onDissolve, busyId, errors}) : [];
  // UI spec TS7: no intro sentence above the grid; every card's footer says "Information only · no orders"
  let body = null;
  if (!data && loading) body = <p className={styles.dim} data-testid="strategies-loading">Reading your strategies…</p>;
  else if (!data && error) body = <p className={styles.dim} role="alert" data-testid="strategies-unreadable">Your strategies could not be read: {error}</p>;
  else if (data && !cards.length) body = <p className={styles.dim} data-testid="strategies-empty">No open legs and no strategies yet.</p>;
  return <main className={styles.scope} data-testid="strategies-page">
    <h1 className="ui-sr">{label}</h1>
    <PageLayout label={label} kpis={strategyKpis(data, risk, {loading})} cards={cards.length ? cards : undefined}
      top={(data?.account_choices || []).length > 1 ? <AccountSelector choices={data.account_choices} /> : null}>{body}</PageLayout>
  </main>;
}

export default function StrategiesView() {
  const {data, loading, error, confirm, dissolve} = useStrategyWorkbench(true);
  const risk = usePortfolioRisk().data ?? null;
  const [busyId, setBusyId] = useState(null);
  const [errors, setErrors] = useState({});
  const run = async (id, fn) => {
    setBusyId(id);
    setErrors(e => ({...e, [id]: ''}));
    try { await fn(); } catch (e) { setErrors(x => ({...x, [id]: `Not done: ${e?.message || 'no answer'}`})); }
    finally { setBusyId(null); }
  };
  return <StrategiesBoard data={data} risk={risk} loading={loading} error={error} busyId={busyId} errors={errors}
    onConfirm={(s, id) => run(id, () => confirm(s))}
    onDissolve={(s, id) => {
      if (typeof window !== 'undefined' && !window.confirm('Ungroup this strategy? Its legs stay as they are at Kite.')) return;
      run(id, () => dissolve(s.strategy_id));
    }} />;
}
