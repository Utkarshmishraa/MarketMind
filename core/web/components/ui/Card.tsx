import type {ReactNode} from 'react';
import styles from './ui.module.css';

// T-1212: the one card. Slots, not flags: the page passes a StatusChip into `state`, IconButtons into `actions`, and a
// source/age line into `footer`. The card shows what it is given and computes nothing.
export interface CardProps {
  title: ReactNode;
  /** Freshness / state slot, usually a <StatusChip>. */
  state?: ReactNode;
  /** Short line under the title (what this card is for, or its unit). */
  meta?: ReactNode;
  actions?: ReactNode;
  footer?: ReactNode;
  children?: ReactNode;
  /** Optional id for deep links (#card-id). */
  id?: string;
}

export default function Card({title, state, meta, actions, footer, children, id}: CardProps) {
  return (
    <article className={styles.card} id={id} data-ui="card">
      <header className={styles.cardHead}>
        <div className={styles.cardTitleGroup}>
          <h3 className={styles.cardTitle}>{title}</h3>
          {state ? <span className={styles.cardState}>{state}</span> : null}
        </div>
        {actions ? <div className={styles.cardActions}>{actions}</div> : null}
      </header>
      {meta ? <p className={styles.cardMeta}>{meta}</p> : null}
      <div className={styles.cardBody}>{children}</div>
      {footer ? <footer className={styles.cardFooter}>{footer}</footer> : null}
    </article>
  );
}
