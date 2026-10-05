import styles from './ui.module.css';
import Icon from './Icon';

const EMPTY_ICON = {closed: 'clock', disconnected: 'plug', nodata: 'inbox', portfolio: 'bars'};

// One empty/closed state for every page: icon + what is missing + why, so a blank panel never has to be guessed at.
// kind: 'closed' (market closed), 'disconnected' (Kite/source not connected), 'nodata' (nothing yet), 'portfolio'.
/** @param {{kind?: 'closed'|'disconnected'|'nodata'|'portfolio', title: import('react').ReactNode, children?: import('react').ReactNode}} props */
export function EmptyState({kind = 'nodata', title, children}) {
  return (
    <div className="empty-state" data-kind={kind} role="status">
      <Icon name={EMPTY_ICON[kind] || 'inbox'} size={20} />
      <div><strong>{title}</strong>{children}</div>
    </div>
  );
}

// Collapsed secondary detail: key numbers stay above, the rest opens on demand.
export function Details({summary = 'Details', children, open}) {
  return <details className="details-fold" open={open}><summary>{summary}</summary><div>{children}</div></details>;
}

// One compact line per page: title, optional inline context, then status and icon actions on the right.
// `purpose` is the one plain-words line under it: what the page is for and what to look at first.
/** @param {{title: import('react').ReactNode, meta?: import('react').ReactNode, status?: import('react').ReactNode, actions?: import('react').ReactNode, children?: import('react').ReactNode, purpose?: import('react').ReactNode}} props */
export default function PageHeader({title, meta, status, actions, children, purpose}) {
  const header = (
    <header className={styles.pageHeader}>
      <div className={styles.headingGroup}>
        <h1>{title}</h1>
        {meta && <span className={styles.meta}>{meta}</span>}
        {children}
      </div>
      {(status || actions) && (
        <div className={styles.headerSide}>
          {status}
          {actions && <div className={styles.actions}>{actions}</div>}
        </div>
      )}
    </header>
  );
  return purpose ? <>{header}<p className="page-purpose">{purpose}</p></> : header;
}

export function StatusPill({tone = 'neutral', children, title}) {
  return <span className={styles.pill} data-tone={tone} title={title}>{children}</span>;
}
