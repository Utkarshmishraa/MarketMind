'use client';
// Owner 11 Nov 2026 ("Trades used to show more information"): the old Trades list's tools and lines, back on Today's list:
// the two red chips (Rule broken / No stop, each with its count; pressed again shows every row), the day's advisory lines
// (give-back from today's best, re-entry after a losing exit, the entries count against your advisory limit) and the
// after-exit card (your own re-entry record on the same underlying for a while after an exit). Every figure is the
// trades service's view (parts.notes, the rows). Advisory only: nothing here blocks or orders.
import {RED_CHIPS, afterExitWords} from './trades-extras';
import styles from './Trades.module.css';

export function RedChips({counts, filter, onFilter}) {
  return <span className={styles.syncLine} role="group" aria-label="Filters" data-testid="red-chips">
    {RED_CHIPS.map(([k, label]) => <button key={k} type="button" className={styles.pill} data-tone="crit" data-filter={k}
      aria-pressed={filter === k} onClick={() => onFilter?.(filter === k ? 'all' : k)}>{label} {counts[k] ?? 0}</button>)}
  </span>;
}

/** True when DayNotes draws anything (an advisory line, the entries line or the after-exit card). */
export function hasDayNotes(notes, now) {
  if (!notes || notes.state !== 'ok') return false;
  if (Array.isArray(notes.accounts)) return notes.accounts.some(b => hasDayNotes({state: 'ok', ...b}, now));
  return Boolean((notes.advisories || []).length || notes.entries || afterExitWords(notes.after_exit, now));
}

export function DayNotes({notes, now}) {
  if (!notes || notes.state !== 'ok') return null;
  // T-3432: under Both each Kite account's own lines, named (its own best, its own legs), one after the other
  if (Array.isArray(notes.accounts)) {
    return <>{notes.accounts.map(block => <div key={block.account?.id} data-account={block.account?.letter || block.account?.id}>
      <DayNotes notes={{state: 'ok', ...block, advisories: (block.advisories || []).map(l => `${block.account?.label || ''}: ${l}`)}} now={now} />
    </div>)}</>;
  }
  const after = afterExitWords(notes.after_exit, now);
  const lines = [...(notes.advisories || []), ...(notes.entries ? [notes.entries] : [])];
  if (!lines.length && !after) return null;
  return <div className={styles.listBlock} data-testid="day-notes">
    {lines.map(l => <p key={l} className="ui-state" data-tone="act" data-testid="advisory-line">{l}</p>)}
    {after ? <section role="status" aria-label="After your exit" data-testid="after-exit-card">
      <b>{after.title}</b><p className="ui-state">{after.record}</p><p className="ui-state">{after.note}</p></section> : null}
  </div>;
}
