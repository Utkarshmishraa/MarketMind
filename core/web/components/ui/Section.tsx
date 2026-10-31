import type {ReactNode} from 'react';
import {useId} from 'react';
import styles from './ui.module.css';

// T-1212: a titled group of cards inside a page (e.g. "Systems", "AI"). The heading labels the region.
export interface SectionProps {
  title: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
}

export default function Section({title, meta, actions, children}: SectionProps) {
  const id = useId();
  return (
    <section className={styles.section} aria-labelledby={id} data-ui="section">
      <header className={styles.sectionHead}>
        <h2 id={id} className={styles.sectionTitle}>{title}</h2>
        {meta ? <span className={styles.sectionMeta}>{meta}</span> : null}
        {actions ? <div className={styles.cardActions}>{actions}</div> : null}
      </header>
      {children}
    </section>
  );
}
