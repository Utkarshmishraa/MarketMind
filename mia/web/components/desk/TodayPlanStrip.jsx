'use client';
// T-2319: keep the Dashboard's read-only NIFTY plan visible above the Desk lanes all session and after the close.
import {useAgeNow} from '@/components/ui';
import {Bias, FactSource, Level} from '@/components/dashboard/MorningBrief';
import {niftyPlanView} from '@/components/dashboard/NiftyPlanCard';
import styles from '@/components/dashboard/MorningBrief.module.css';

export default function TodayPlanStrip({sessionPlan, error = ''}) {
  const plan = sessionPlan || (error ? {reason: error} : null);
  const view = niftyPlanView(plan, useAgeNow());
  return (
    <section className={styles.recap} data-testid="desk-today-plan" aria-label="Today's plan">
      <header className={styles.header}>
        <h2>Today's plan</h2>
        <FactSource source={plan?.source || 'Orchestrator inbox'} asOf={plan?.as_of || view.bias?.as_of} stale={plan?.bias?.stale} />
      </header>
      {view.available ? <div className={`${styles.recapMetrics} fit-grid`}>
        <div><Bias bias={view.bias} testid="desk-today-plan-bias" /></div>
        <div className={styles.levels} data-testid="desk-today-plan-levels">
          <h2>Levels to watch · NIFTY</h2>
          <Level value={view.above} />
          {view.upside.length ? <p>Then {view.upside.join(' → ')}</p> : null}
          <Level value={view.below} />
          {view.downside.length ? <p>Then {view.downside.join(' → ')}</p> : null}
        </div>
        <div className={styles.levels} data-testid="desk-today-plan-watch">
          <h2>Today's watch list</h2>
          {view.contracts.length ? view.contracts.map(item => <p key={item.side}>
            <strong>{item.side}:</strong> {item.label ? `${item.label}${item.lot ? ` (lot ${item.lot})` : ''}` : item.reason}
          </p>) : <p>Not available (no contracts to watch in today's plan)</p>}
          {view.status ? <p>{view.status}</p> : null}
        </div>
      </div> : <p data-testid="desk-today-plan-unavailable">Not available ({view.reason || 'no NIFTY plan recorded today'})</p>}
    </section>
  );
}
