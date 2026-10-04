import styles from './ui.module.css';

// One compact line per page: title, optional inline context, then status and icon actions on the right.
/** @param {{title: import('react').ReactNode, meta?: import('react').ReactNode, status?: import('react').ReactNode, actions?: import('react').ReactNode, children?: import('react').ReactNode}} props */
export default function PageHeader({title, meta, status, actions, children}) {
  return (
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
}

export function StatusPill({tone = 'neutral', children, title}) {
  return <span className={styles.pill} data-tone={tone} title={title}>{children}</span>;
}
