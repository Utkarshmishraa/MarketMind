import styles from './ui.module.css';
import Icon from './Icon';

// T-1212: the one empty state lives in EmptyState.tsx; re-exported so existing imports keep working.
export {EmptyState} from './EmptyState';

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

