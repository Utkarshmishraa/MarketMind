import type {ReactNode} from 'react';
import styles from './ui.module.css';

// T-1212 / R-108 (owner 17 Oct): cards stand in vertical columns; only a thin summary `strip` may span the width.
// Columns are CSS multi-columns, so cards of different heights pack without full-width rows.
export interface PageGridProps {
  children?: ReactNode;
  /** Thin summary strip across the top (the only full-width element allowed). */
  strip?: ReactNode;
  /** Minimum column width: sm 280 px, md 340 px (default), lg 420 px. */
  column?: 'sm' | 'md' | 'lg';
  label?: string;
}

export default function PageGrid({children, strip, column = 'md', label}: PageGridProps) {
  return (
    // A name needs a role: aria-label on a plain div is prohibited ARIA (axe aria-prohibited-attr), so a labelled grid is a group.
    <div className={styles.pageGrid} data-ui="page-grid" role={label ? 'group' : undefined} aria-label={label}>
      {strip ? <div className={styles.pageStrip}>{strip}</div> : null}
      <div className={styles.pageColumns} data-column={column}>{children}</div>
    </div>
  );
}
