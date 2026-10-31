// T-993 (owner 17 Oct 2026; finding T-981 on his own trades: quick re-entries lose): the Desk's after-exit card. For the
// window after a personal exit (guardrails.yaml after_exit_card_minutes, served as after_exit.show_until) it states his
// own re-entry record on the same underlying ("Re-entries within 5 min: 1 of 7 won, net −₹3,400 (last 30 days)") and
// then goes away. The record is the trades service's (core/trades/keep_gains.py after_exit, carried on GET /monitor
// closed_today.day); the time is the Desk's clock (`now`). A fact about his own trades, never advice; nothing is blocked.
import {afterExitCard} from '@/lib/keep-gains';
import styles from './Desk.module.css';

export default function AfterExitCard({afterExit, now}) {
  const card = afterExitCard(afterExit, now);
  if (!card) return null;
  return <section className={styles.stateline} data-tone="warn" role="status" aria-label="After your exit" data-testid="after-exit-card"
    title={card.basis || undefined}>
    <b>{card.title}</b>
    <p className={styles.notice}>{card.record}</p>
    <p className={styles.advisory}>{card.note}</p>
  </section>;
}
