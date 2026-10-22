'use client';
// Owner 22 Oct 2026: how each rule is being improved. The family's rule-version changes, newest first, from
// config/rule_changelog.yaml (served by the strategy register). Display only; the references stay in the tooltip.
import styles from './Settings.module.css';

export default function ImprovementLog({entries = [], missing = false}) {
  return (
    <details className={styles.improve} data-testid="improvement-log">
      <summary>Rule changes ({entries.length}){missing ? ' · current version not recorded' : ''}</summary>
      {entries.length ? (
        <ol className={styles.improveList}>
          {entries.map(e => (
            <li key={e.key} title={e.title} data-version={e.to}>
              <div><b>{e.date}</b> <span className={styles.mu}>{e.from ? 'changed' : 'first recorded'}</span></div>
              <div>{e.what}</div>
              <div className={styles.mu}>Why: {e.why}</div>
              <div className={styles.mu}>Approved: {e.approval}</div>
            </li>
          ))}
        </ol>
      ) : <p className={styles.note}>No rule change recorded.</p>}
    </details>
  );
}
