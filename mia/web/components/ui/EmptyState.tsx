'use client';
import {createContext, useContext, type ReactNode} from 'react';
import {emptyWords} from '@/lib/ui-core/empty-words.js';
import Icon from './Icon';
import styles from './ui.module.css';

// T-1098 (owner 19 Oct: "empty and waiting states differ page to page"): THE empty / waiting state of every page, in three
// plain states, so a blank panel never has to be guessed at: waiting (what for, since when, when it can arrive),
// none (an honest empty) and unavailable (the plain reason). The words are lib/ui-core/empty-words.js (one-line callers
// such as a KPI reason use its emptyLine). The session words follow the shell's session/mode answer, handed down once by
// the shell through EmptySessionContext (components/shell/Shell.jsx; null before it is read = no session words).
// T-1212 + T-1098: the one empty state (the PageHeader re-export and the Insight `Empty` copy are deleted).

export type EmptyKind = 'waiting' | 'none' | 'unavailable';
export type EmptySession = Record<string, unknown> | null;

/** The shell's session/mode answer for every EmptyState below it (the shell provides lib/shell-session's answer). */
export const EmptySessionContext = createContext<EmptySession>(null);

const ICON: Record<EmptyKind, string> = {waiting: 'refresh', none: 'list', unavailable: 'info'};

export interface EmptyStateProps {
  /** waiting (data expected), none (an honest empty), unavailable (cannot be read). Default none. */
  state?: EmptyKind;
  /** the headline; waiting defaults to "Waiting for <what>", unavailable to "Not available", none to "Nothing today" */
  title?: ReactNode;
  /** waiting: what the panel waits for ("company prices") */
  what?: ReactNode;
  /** waiting: since when (an ISO stamp or epoch ms; shown as IST HH:MM) */
  since?: string | number | null;
  /** the plain reason (unavailable always has one) */
  reason?: ReactNode;
  /** none: the empty is about today's session (adds "Market opens at 09:15" / "Market closed"); waiting always does */
  today?: boolean;
  /** the session/mode answer; default the one the shell hands down */
  session?: EmptySession;
  children?: ReactNode;
  /** Optional next step, e.g. a link or button. */
  action?: ReactNode;
}

export function EmptyState({state = 'none', title, what, since, reason, today, session, children, action}: EmptyStateProps) {
  const shell = useContext(EmptySessionContext);
  const w = emptyWords({state, title, what, since, reason, today, session: session === undefined ? shell : session});
  return (
    <div className="empty-state" data-state={state} role="status" data-testid="empty-state">
      <Icon name={ICON[state] || 'list'} size={20} />
      <div><strong>{w.title ?? <>Waiting for {what}</>}</strong>
        {w.reason ? <span data-part="reason">{w.reason}</span> : null}
        {w.when ? <span data-part="when">{w.when}</span> : null}
        {children}{action ? <div className={styles.stateAction}>{action}</div> : null}</div>
    </div>
  );
}

export default EmptyState;
