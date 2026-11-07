// T-2691 (2 Nov 2026: best +39,918 at 12:16, closed +11,839 after 10 more trades): Trades › Today's advisory lines,
// worded by the trades service (core/trades/keep_gains.py advisories, lib/keep-gains.js keepAdvisoryLines). Words only:
// nothing is blocked, gated or sized (D-006). Nothing is drawn when there is no line.
// T-3185 (owner 7 Nov: the advisory took 95 px above the positions): each line folds to its first clause, which wraps and is
// never cut; the rest of the server's words open under it. Only words of the server's line are drawn, in its order.
import {keepAdvisoryLines} from '@/lib/keep-gains';
import styles from './PersonalTrades.module.css';

/** {head, rest}: the line up to its first bracket or full stop, and the words after it; head + rest = the line. Pure. */
export function advisoryParts(text) {
  const line = String(text ?? '');
  const at = line.search(/ \(|\. /);
  return at > 0 ? {head: line.slice(0, at), rest: line.slice(at)} : {head: line, rest: ''};
}

export default function KeepAdvisories({day}) {
  const lines = keepAdvisoryLines(day);
  if (!lines.length) return null;
  return <div className={styles.advisories} data-testid="keep-advisories">
    {lines.map(l => {
      const {head, rest} = advisoryParts(l.text);
      return <details key={l.key} className={styles.advisory} data-testid="keep-advisory" data-kind={l.kind} data-tone="act" title={l.text}>
        <summary>{head}</summary>{rest}
      </details>;
    })}
  </div>;
}
