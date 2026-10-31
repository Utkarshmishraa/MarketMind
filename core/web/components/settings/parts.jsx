'use client';
// T-397: small shared pieces. State is always a WORD (chip text), never colour alone (tokens v1.1).
import {useState} from 'react';
import styles from './Settings.module.css';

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

export function Banner({tone = 'info', word, children}) {
  return (
    <div className={`${styles.banner} ${styles[`b_${tone}`] || ''}`} role={tone === 'crit' ? 'alert' : 'status'}>
      {word ? <strong>{word}</strong> : null}
      <span className={styles.grow}>{children}</span>
    </div>
  );
}
