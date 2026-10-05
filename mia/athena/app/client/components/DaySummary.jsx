import { dayFigures } from '@/lib/day-summary';
import styles from './DaySummary.module.css';

// The Trade Tracker's one day summary (T-256): used by Session control and anywhere else the day's result is shown.
// `day` is the server block ({trades, open_legs, entries_today, entries_limit, realised, unrealised, total, ...}).
export default function DaySummary({ day, title = 'Day summary' }) {
  const f = dayFigures(day);
  return <div className={styles.day} role="group" aria-label={title} data-known={f.known || undefined}>
    <span className={styles.item}><span className={styles.label}>Day P&amp;L</span><b data-tone={f.totalTone}>{f.total}</b></span>
    <span className={styles.item}><span className={styles.label}>Realised</span><b data-tone={f.realisedTone}>{f.realised}</b></span>
    <span className={styles.item}><span className={styles.label}>Open P&amp;L</span><b data-tone={f.unrealisedTone}>{f.unrealised}</b></span>
    <span className={styles.item}><span className={styles.label}>Trades</span><b>{f.counts}</b></span>
    <span className={styles.item}><span className={styles.label}>Entries</span><b>{f.entries}</b></span>
  </div>;
}
