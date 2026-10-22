import type {ReactNode} from 'react';
import Icon from './Icon';
import styles from './ui.module.css';

// One empty/closed state for every page: icon + what is missing + why, so a blank panel never has to be guessed at.
// kind: 'closed' (market closed), 'disconnected' (Kite/source not connected), 'nodata' (nothing yet), 'portfolio'.
// T-1212: moved here from PageHeader.jsx (which re-exports it), so there is one empty state, not two.
const EMPTY_ICON: Record<string, string> = {closed: 'clock', disconnected: 'plug', nodata: 'inbox', portfolio: 'bars'};

export interface EmptyStateProps {
  kind?: 'closed' | 'disconnected' | 'nodata' | 'portfolio';
  title: ReactNode;
  children?: ReactNode;
  /** Optional next step, e.g. a link or button. */
  action?: ReactNode;
}

export function EmptyState({kind = 'nodata', title, children, action}: EmptyStateProps) {
  return (
    <div className="empty-state" data-kind={kind} role="status">
      <Icon name={EMPTY_ICON[kind] || 'inbox'} size={20} />
      <div><strong>{title}</strong>{children}{action ? <div className={styles.stateAction}>{action}</div> : null}</div>
    </div>
  );
}

export default EmptyState;
