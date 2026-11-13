'use client';
// T-3527 (owner 14 Nov 2026, multi-leg strategies Phase 2): Trades > Strategies. The trades service's workbench read
// (hooks/useStrategyWorkbench): the groupings suggested for you to confirm, your strategies, and every open leg as its
// own one-leg strategy, each a card in the page's vertical columns (StrategyCard). Owner only (the Trades page shows
// anyone else one private line). Decision support only: nothing here places, modifies or cancels an order.
import {useState} from 'react';
import {PageLayout} from '@/components/ui';
import {useStrategyWorkbench} from '@/hooks/useStrategyWorkbench';
import {strategyCards} from './StrategyCard';
import styles from './Strategies.module.css';

/** The view for a given workbench answer (pure apart from its handlers; tests render it with a fixed answer). */
export function StrategiesBoard({data, loading = false, error = '', onConfirm = null, onDissolve = null, busyId = null, errors = {}}) {
  const label = 'Trades · Strategies';
  const cards = data ? strategyCards(data, {onConfirm, onDissolve, busyId, errors}) : [];
  const head = <p className={styles.dim} data-testid="strategies-label">{data?.label ||
    'Your strategies with their payoff at expiry, Greeks, stress and margin. Information only: no orders are placed.'}</p>;
  let body = null;
  if (!data && loading) body = <p className={styles.dim} data-testid="strategies-loading">Reading your strategies…</p>;
  else if (!data && error) body = <p className={styles.dim} role="alert" data-testid="strategies-unreadable">Your strategies could not be read: {error}</p>;
  else if (data && !cards.length) body = <p className={styles.dim} data-testid="strategies-empty">No open legs and no strategies yet.</p>;
  return <main className={styles.scope} data-testid="strategies-page">
    <h1 className="ui-sr">{label}</h1>
    <PageLayout label={label} top={head} cards={cards.length ? cards : undefined} fill>{body}</PageLayout>
  </main>;
}

export default function StrategiesView() {
  const {data, loading, error, confirm, dissolve} = useStrategyWorkbench(true);
  const [busyId, setBusyId] = useState(null);
  const [errors, setErrors] = useState({});
  const run = async (id, fn) => {
    setBusyId(id);
    setErrors(e => ({...e, [id]: ''}));
    try { await fn(); } catch (e) { setErrors(x => ({...x, [id]: `Not done: ${e?.message || 'no answer'}`})); }
    finally { setBusyId(null); }
  };
  return <StrategiesBoard data={data} loading={loading} error={error} busyId={busyId} errors={errors}
    onConfirm={(s, id) => run(id, () => confirm(s))}
    onDissolve={(s, id) => {
      if (typeof window !== 'undefined' && !window.confirm('Ungroup this strategy? Its legs stay as they are at Kite.')) return;
      run(id, () => dissolve(s.strategy_id));
    }} />;
}
