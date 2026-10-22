import type {ReactNode} from 'react';
import styles from './ui.module.css';

// T-1212: one number that matters, then its unit, then its age (tokens.json type rule). The value and delta arrive
// already formatted; direction is given (up / down / flat), and shown with an arrow AND a tone, never colour alone.
export interface StatTileProps {
  label: ReactNode;
  /** Formatted value; null or undefined shows an em dash read as "unavailable". */
  value: ReactNode | null | undefined;
  unit?: ReactNode;
  delta?: {text: string; direction: 'up' | 'down' | 'flat'};
  /** Slot, usually a <Sparkline>. */
  sparkline?: ReactNode;
  /** Age or source line, e.g. "as of 10:42 IST". */
  footnote?: ReactNode;
  /** Slot, usually a <StatusChip>. */
  state?: ReactNode;
}

const ARROW = {up: '▲', down: '▼', flat: '·'} as const;

export default function StatTile({label, value, unit, delta, sparkline, footnote, state}: StatTileProps) {
  const missing = value === null || value === undefined || value === '';
  return (
    <div className={styles.stat} data-ui="stat-tile">
      <div className={styles.statHead}>
        <span className={styles.statLabel}>{label}</span>
        {state}
      </div>
      <div className={styles.statValueRow}>
        {missing
          ? <span className={styles.statValue} data-missing="true" aria-label="unavailable">—</span>
          : <span className={styles.statValue}>{value}</span>}
        {!missing && unit ? <span className={styles.statUnit}>{unit}</span> : null}
        {delta ? (
          <span className={styles.statDelta} data-direction={delta.direction}>
            <span aria-hidden="true">{ARROW[delta.direction]}</span> {delta.text}
          </span>
        ) : null}
      </div>
      {sparkline ? <div className={styles.statSpark}>{sparkline}</div> : null}
      {footnote ? <div className={styles.statFoot}>{footnote}</div> : null}
    </div>
  );
}
