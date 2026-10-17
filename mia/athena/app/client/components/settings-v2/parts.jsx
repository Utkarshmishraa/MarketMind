'use client';
// T-397: small shared pieces. State is always a WORD (chip text), never colour alone (tokens v1.1).
import {useState} from 'react';
import {plainWords, refsTitle} from './model';
import styles from './SettingsV2.module.css';

export function Tag({tone = 'mute', children, title}) {
  return <span className={`${styles.tag} ${styles[`t_${tone}`] || ''}`} title={title}>{children}</span>;
}

export function Chip({chip}) {
  if (!chip) return null;
  return <span className={`${styles.tag} ${styles[`t_${chip.tone}`] || ''}`} title={chip.help} data-chip={chip.code}>{chip.label}</span>;
}

/** "why?" disclosure: opens on click, Esc closes; never covers an action. */
export function Why({label = 'why?', children}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className={styles.why} aria-expanded={open} onClick={() => setOpen(v => !v)}
        onKeyDown={e => { if (e.key === 'Escape') setOpen(false); }}>{label}</button>
      {open ? <p className={styles.whytext} role="note">{children}</p> : null}
    </>
  );
}

/** One explanation line per section; the space is reserved so turning Learn on never moves a row. */
export function LearnLine({on, children}) {
  return <p className={styles.learnline} hidden={!on} aria-hidden={!on}>{children}</p>;
}

export function Banner({tone = 'info', word, children}) {
  return (
    <div className={`${styles.banner} ${styles[`b_${tone}`] || ''}`} role={tone === 'crit' ? 'alert' : 'status'}>
      {word ? <strong>{word}</strong> : null}
      <span className={styles.grow}>{children}</span>
    </div>
  );
}

export function Glossary({items}) {
  return (
    <details className={styles.card}>
      <summary className={styles.h3}>Glossary for this page</summary>
      <dl className={styles.gloss}>
        {items.map(([term, plain, product, source]) => {
          // owner R-105: no ticket / decision ids in visible text; they stay in the tooltip
          const p = plainWords(product), s = plainWords(source);
          const refs = refsTitle([...p.refs, ...s.refs]);
          return (
            <div key={term} data-term={term}>
              <dt>{term}</dt>
              <dd title={refs || undefined}>{plain} <span className={styles.mu}>In MarketMind: {p.text}</span> <span className={styles.src}>Source: {s.text}</span></dd>
            </div>
          );
        })}
      </dl>
    </details>
  );
}
