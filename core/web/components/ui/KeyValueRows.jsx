import styles from './ui.module.css';

// T-385 (user 7 Oct): long settings text is shown as label / value rows that wrap, never as a cell or line that runs
// off the screen. A <dl>: the label column keeps a readable width, the value takes the rest and breaks long words
// (paths, ids, URLs) instead of overflowing. On a phone each row stacks (label above value). Nothing is truncated.
/** @param {{rows: Array<{key?: string, label: import('react').ReactNode, value: import('react').ReactNode, mono?: boolean, title?: string}>, className?: string, label?: string}} props */
export default function KeyValueRows({ rows, className, label }) {
  const list = (rows || []).filter((row) => row && row.value !== undefined && row.value !== null && row.value !== '');
  if (!list.length) return null;
  return (
    <dl className={`${styles.kv}${className ? ` ${className}` : ''}`} aria-label={label}>
      {list.map((row, index) => (
        <div key={row.key || (typeof row.label === 'string' ? row.label : index)} className={styles.kvRow}>
          <dt className={styles.kvLabel}>{row.label}</dt>
          <dd className={styles.kvValue} data-mono={row.mono ? 'true' : undefined} title={row.title}>{row.value}</dd>
        </div>
      ))}
    </dl>
  );
}
