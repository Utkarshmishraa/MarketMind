'use client';
// Owner 22 Oct 2026: "We must list out rules and strategies on our settings page with their performance as in how well
// they are doing and how we are improving the system." Settings → Rules and strategies: one card per rule family or
// research strategy, in vertical columns (owner R-108), from GET /api/orchestrator/strategy-register. Details stay on
// their own pages (Backtest, Paper ledger): this section links there instead of repeating them. Read-only; decides
// nothing; never places, modifies or cancels an order.
import PageGrid from '@/components/ui/PageGrid';
import StatusChip from '@/components/ui/StatusChip';
import ErrorState from '@/components/ui/ErrorState';
import Loading from '@/components/ui/Loading';
import {EmptyState} from '@/components/ui/EmptyState';
import {registerView, stageChip, STAGE_WORDS} from '@/lib/strategy-register';
import StrategyRow from './StrategyRow';
import styles from './Settings.module.css';

export default function StrategiesSection({register = {}}) {
  const {data, error} = register;
  const view = data ? registerView(data) : null;
  return (
    <section className={styles.card} aria-labelledby="strategies-h" data-testid="strategies-section">
      <h2 id="strategies-h" className={styles.h2}>Rules and strategies
        <span className={styles.from}>how each one is doing and how its rules changed · {view?.paperLabel || 'PAPER / SIMULATED'} results, never an order</span></h2>
      <p className={styles.note}>
        Details: <a href="/backtesting">Backtest results</a> · <a href="/paper-ledger">Paper ledger</a>
      </p>
      {error ? <ErrorState title="Rules and strategies unavailable" message={error} /> : null}
      {!data && !error ? <Loading label="Loading rules and strategies" /> : null}
      {view ? (
        view.rows.length ? (
          <PageGrid label="Rules and strategies" column="md" strip={
            <div className={styles.strategyStrip} data-testid="stage-counts">
              {view.counts.map(([stage, n]) => (
                <span key={stage} title={STAGE_WORDS[stage]}><StatusChip {...stageChip(stage)} detail={String(n)} /></span>
              ))}
              {view.unavailable.length ? <span className={styles.mu}>Not readable now: {view.unavailable.join(', ')}</span> : null}
            </div>
          }>
            {view.rows.map(row => <StrategyRow key={row.id} row={row} />)}
          </PageGrid>
        ) : <EmptyState title="No rules or strategies declared">The register lists none.</EmptyState>
      ) : null}
      {view ? <p className={styles.note} title={view.trendBasis}>A change counts as better or worse only when the
        95% intervals of the two rule versions do not overlap{view.minN ? `, and only from ${view.minN} decided ideas per version` : ''}.</p> : null}
    </section>
  );
}
