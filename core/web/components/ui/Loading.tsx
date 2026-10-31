import styles from './ui.module.css';

// T-1212: loading is a labelled placeholder with the card's rough shape, not a spinner over a blank panel.
export interface LoadingProps {
  /** What is loading, e.g. "Loading system status". */
  label?: string;
  /** Number of skeleton lines (default 3). */
  lines?: number;
}

export default function Loading({label = 'Loading', lines = 3}: LoadingProps) {
  const count = Math.max(1, Math.min(12, Math.floor(lines)));
  return (
    <div className={styles.loading} role="status" aria-busy="true" aria-live="polite" data-ui="loading">
      <span className={styles.srOnly}>{label}</span>
      {Array.from({length: count}, (_, i) => <span key={i} className={styles.skeleton} aria-hidden="true" />)}
    </div>
  );
}
