import ErrorState from './ErrorState';

// T-2558 (owner 31 Oct): THE failed-read face of a card, shared by every page (Dashboard T-2556, Desk T-2558). It names
// what could not be read in plain words, the time of the last good data (the caller formats it: lib/read-failure.ts
// lastGoodText) and a Retry that re-runs that one read. Never an HTTP code, exception name or JSON: the raw reason, when
// shown at all, belongs in the card's drawer.
export interface ReadErrorProps {
  /** what could not be read, in plain words ("the margin for this idea") */
  what: string;
  /** "Last good data: 1 Nov 2026, 10:30 IST." or "No successful read yet." */
  lastGood: string;
  /** re-runs that read only */
  onRetry?: (() => unknown) | null;
}

export default function ReadError({what, lastGood, onRetry = null}: ReadErrorProps) {
  return <ErrorState title={`Could not read ${what}`} message={lastGood}
    action={onRetry ? <button type="button" className="ui-btn" data-control="retry" onClick={() => onRetry()}>Retry</button> : null} />;
}
