'use client';
import {useMonitorFeed} from '../alerts-global/monitor-feed';
import {tradeAlertsView} from './trade-alerts';
import styles from './PersonalTrades.module.css';

export default function TradeAlertsPanel({now}) {
  const v = tradeAlertsView(useMonitorFeed(), now);
  return <section className={styles.alerts} aria-label="Alerts on your trades today" data-testid="pt-alerts" data-state={v.state}>
    <h3 className={styles.laneHead}>Alerts on your trades today</h3>
    {v.state === 'loading' ? <p className={styles.dim}>Reading alerts…</p>
      : v.state === 'unavailable' ? <p className={styles.crit} role="alert">Alerts on your trades: not available ({v.reason}). Never read this as "no alert".</p>
        : !v.rows.length ? <p className={styles.dim} data-testid="pt-alerts-empty">No alert on your trades today.</p>
          : <ul className={styles.alertList}>{v.rows.map(r => <li key={r.id} data-testid="pt-alert" data-tone={r.tone}>
            <span className="num">{r.time}</span><strong>{r.name}</strong><span>{r.what}</span></li>)}</ul>}
    {v.more ? <p className={styles.dim}>+{v.more} earlier today</p> : null}
    {v.reason && v.state === 'ok' ? <p className={styles.dim}>{v.reason}</p> : null}
    <p className={styles.dim}>Acknowledge in the Alert box at the top. Alerts about MIA&apos;s ideas stay on the Desk.</p>
  </section>;
}
