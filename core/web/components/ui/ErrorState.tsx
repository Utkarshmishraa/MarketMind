import type {ReactNode} from 'react';
import {ist} from '@/lib/ui-core/age.js';
import styles from './ui.module.css';

// T-1212: a failed read says so in words (never an empty or green panel). The message comes from the hook's error.
// T-2560 / T-2564 (owner 31 Oct): THE failed-read state of a card. On the face: what could not be read in plain words,
// "Last good data: HH:MM IST" when an earlier answer exists, and a Retry that re-runs that card's read only (the card
// passes its own read's refetch, never a page-wide reload). The raw error (HTTP code, exception, JSON) never reaches the
// face: it sits folded under "Details", the card's drawer for it.
export interface ErrorStateProps {
  title?: ReactNode;
  /** plain words under the title (never a raw error: pass that as `detail`) */
  message?: ReactNode;
  /** what could not be read, in plain words ("your open positions"); the title then reads "Could not read <what>" */
  what?: string;
  /** when the last good answer arrived (epoch ms or an ISO stamp); omitted or 0 = never */
  lastGood?: string | number | null;
  /** re-runs this card's read only (its own query's refetch) */
  onRetry?: () => unknown;
  /** the raw error text, shown only when the trader opens Details */
  detail?: ReactNode;
  /** Optional retry control (the page wires it to the hook's refetch). */
  action?: ReactNode;
}

/** "HH:MM IST" of an epoch ms or ISO stamp, or '' when there is none. */
export function lastGoodText(lastGood: string | number | null | undefined): string {
  if (lastGood === null || lastGood === undefined || lastGood === '' || lastGood === 0) return '';
  const ms = typeof lastGood === 'number' ? lastGood : Date.parse(lastGood);
  return Number.isFinite(ms) && ms > 0 ? `${ist(ms)} IST` : '';
}

export default function ErrorState({title, message, what, lastGood, onRetry, detail, action}: ErrorStateProps) {
  const good = lastGoodText(lastGood);
  const head = title ?? (what ? `Could not read ${what}` : 'Could not load');
  const retry = onRetry ? <button type="button" className="ui-btn" data-testid="error-retry" onClick={() => { onRetry(); }}>Retry</button> : null;
  return (
    <div className={styles.errorState} role="alert" data-ui="error-state">
      <svg width="12" height="12" viewBox="0 0 10 10" aria-hidden="true" focusable="false"><rect x="1" y="1" width="8" height="8" rx="1" fill="currentColor" /></svg>
      <div>
        <strong>{head}</strong>
        {message ? <p className={styles.stateText}>{message}</p> : null}
        {lastGood !== undefined ? <p className={styles.stateText} data-part="last-good">{good ? `Last good data: ${good}` : 'No good data read yet.'}</p> : null}
        {retry || action ? <div className={styles.stateAction}>{retry}{action}</div> : null}
        {detail ? <details data-part="detail"><summary>Details</summary><p className={styles.stateText}>{detail}</p></details> : null}
      </div>
    </div>
  );
}
