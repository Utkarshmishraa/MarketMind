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

// 6 Oct (layered header): the page NAME is shown once, in the app header's status strip; the clock and the refresh
// control live there too. So the <h1> here is for screen readers only, and the visible part is one slim toolbar line
// (meta, status, actions) that is left out entirely when a page has none. `purpose` (the plain-words line on what the
// page is for) folds into an "About" disclosure on that line instead of taking a full-width row.
// Backward compatible: same props as before; nothing a page passes is dropped.
/** @param {{title: import('react').ReactNode, meta?: import('react').ReactNode, status?: import('react').ReactNode, actions?: import('react').ReactNode, children?: import('react').ReactNode, purpose?: import('react').ReactNode}} props */
export default function PageHeader({title, meta, status, actions, children, purpose}) {
  const about = purpose ? <PageAbout>{purpose}</PageAbout> : null;
  const visible = meta || status || actions || children || about;
  if (!visible) return <h1 className={styles.srTitle}>{title}</h1>;
  return (
    <header className={styles.pageHeader}>
      <div className={styles.headingGroup}>
        <h1 className={styles.srTitle}>{title}</h1>
        {meta && <span className={styles.meta}>{meta}</span>}
        {children}
        {about}
      </div>
      {(status || actions) && (
        <div className={styles.headerSide}>
          {status}
          {actions && <div className={styles.actions}>{actions}</div>}
        </div>
      )}
    </header>
  );
}

/** The page's "About" disclosure on its own (PageFrame puts it at the end of the tab line). */
export function PageAbout({children}) {
  return (
    <details className={styles.about}>
      <summary title="What this page is for"><Icon name="info" size={14} /><span>About</span></summary>
      <p className={`page-purpose ${styles.aboutText}`}>{children}</p>
    </details>
  );
}

export function StatusPill({tone = 'neutral', children, title}) {
  return <span className={styles.pill} data-tone={tone} title={title}>{children}</span>;
}
