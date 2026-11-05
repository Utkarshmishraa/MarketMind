// T-2691 (2 Nov 2026: best +39,918 at 12:16, closed +11,839 after 10 more trades): Trades › Today's advisory lines,
// worded by the trades service (core/trades/keep_gains.py advisories, lib/keep-gains.js keepAdvisoryLines). Words only:
// nothing is blocked, gated or sized (D-006). Nothing is drawn when there is no line.
import {keepAdvisoryLines} from '@/lib/keep-gains';
import styles from './PersonalTrades.module.css';

export default function KeepAdvisories({day}) {
  const lines = keepAdvisoryLines(day);
  if (!lines.length) return null;
  return <div data-testid="keep-advisories">
    {lines.map(l => <p key={l.key} className={styles.warn} data-testid="keep-advisory" data-kind={l.kind} data-tone="act">{l.text}</p>)}
  </div>;
}
