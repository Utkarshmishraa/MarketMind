'use client';
// T-2114 (owner 28 Oct, docs/reviews/2026-10-28-ui-rethink.md B5): the ONE fold header of the app. Every lane, list
// section and card group folds and opens with it; a folded one still says how many items it holds and the time of the
// newest (IST), so folding never hides that something new arrived. State lives in the caller (useFold: a fold-out,
// remembered per viewer; a card's own fold is CardGrid's, for the visit only). Styles: lib/ui-core/ui.css .ui-fold-*.
import type {ReactNode} from 'react';
import {foldSummary} from '@/lib/ui-core/viewer-prefs.js';

export interface FoldHeadProps {
  open: boolean;
  onToggle: () => void;
  /** the title (and anything the page draws beside it while open, e.g. a count) */
  children: ReactNode;
  /** items inside; shown while folded (null = not a counted list) */
  count?: number | null;
  /** epoch ms of the newest item; shown as HH:MM while folded */
  newest?: number | null;
  /** the region this header folds (aria-controls) */
  controls?: string;
  className?: string;
  label?: string;
  testid?: string;
}

export default function FoldHead({open, onToggle, children, count = null, newest = null, controls, className, label, testid}: FoldHeadProps) {
  const sum = open ? '' : foldSummary(count, newest);
  return (
    <button type="button" className={`ui-fold-head${className ? ` ${className}` : ''}`} aria-expanded={open} aria-controls={controls}
      aria-label={label ? `${label}${sum ? `, ${sum}` : ''}${open ? '' : ', folded'}` : undefined} data-fold-head="" data-testid={testid}
      onClick={onToggle}>
      <span className="ui-fold-mark" aria-hidden="true" />
      {children}
      {sum ? <span className="ui-fold-sum" data-fold-summary="">{sum}</span> : null}
    </button>
  );
}

export {FoldHead, foldSummary};
