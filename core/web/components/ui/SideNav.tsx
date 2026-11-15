'use client';
// Part 9 (owner 4 Nov 2026: "extract the Trades-page left menu into one reusable sidebar component"): THE left menu of
// every page that has one (the Ideas list, the Trades list, Backtest's day review, the Charts symbol rail). One source for
//  - its width: the page template's column / the Charts grid read --side-col (layout.json bp.*.side, ui-tokens.css);
//  - its spacing, section heads and active row: lib/ui-core/ui.css .ui-side, .ui-side-head, .ui-side-item[data-active];
//  - its labels: a section head is the section's title and its count (the shared FoldHead folds it and, folded, still
//    says how many and the newest time); a row says it is the active one with sideActive().
// Pages give it their own sections and rows (their row content stays theirs). Presentation only (component rule 1).
import {forwardRef, type HTMLAttributes, type ReactNode} from 'react';
import FoldHead from './FoldHead';

export interface SideNavProps extends Omit<HTMLAttributes<HTMLElement>, 'children' | 'className'> {
  /** the menu's accessible name ("Ideas list", "Trades list", "Symbols") */
  label: string;
  children: ReactNode;
  testid?: string;
  /** the page's own extra class (its own content styles); the layout is the shared one */
  className?: string;
  /** controls drawn first, right-aligned, above the first section (the Desk's Review / Watching / TEST data) */
  controls?: ReactNode;
  controlsLabel?: string;
  [data: `data-${string}`]: string | undefined;
}

export const SideNav = forwardRef<HTMLElement, SideNavProps>(function SideNav({label, children, testid, className, controls, controlsLabel, ...rest}, ref) {
  return (
    <nav ref={ref} className={`ui-side${className ? ` ${className}` : ''}`} aria-label={label} data-testid={testid} {...rest}>
      {controls ? <div className="ui-side-controls" role="group" aria-label={controlsLabel || `${label}: views`} data-testid="side-controls">{controls}</div> : null}
      {children}
    </nav>
  );
});

export interface SideHeadProps {
  open: boolean;
  onToggle: () => void;
  /** the section's title (its full words are also its title tooltip) */
  title: string;
  /** the section's count (folded, the fold summary says it, unless foldCount is null) */
  count?: ReactNode;
  /** the number FoldHead shows while folded (default: count when it is a number) */
  foldCount?: number | null;
  newest?: number | null;
  controls?: string;
  testid?: string;
  /** a short title while folded (the Desk's footer sections) */
  foldedTitle?: string;
  /** anything after the count (the Desk's "new since your last look") */
  extra?: ReactNode;
}

/** One section head of the left menu: the title, its count, the fold. */
export function SideHead({open, onToggle, title, count = null, foldCount, newest = null, controls, testid, foldedTitle, extra = null}: SideHeadProps) {
  const n = foldCount !== undefined ? foldCount : typeof count === 'number' ? count : null;
  return (
    <FoldHead open={open} onToggle={onToggle} className="ui-side-head" controls={controls} count={n} newest={open ? null : newest} testid={testid}>
      <span className="ui-side-title" title={title}>{open || !foldedTitle ? title : foldedTitle}</span>
      {/* folded, the fold summary says the count; a head without a summary count (foldCount null) keeps its own */}
      {(open || n === null) && count !== null && count !== '' ? <span className="ui-side-count" data-field="count">{count}</span> : null}
      {extra}
    </FoldHead>
  );
}

/** The active row's mark: aria-current (a menu row) or aria-selected (a listbox option), and the one data-active style. */
export function sideActive(active: boolean, kind: 'current' | 'selected' = 'current'): Record<string, string | boolean | undefined> {
  return kind === 'selected'
    ? {'aria-selected': active, 'data-active': active ? 'true' : undefined}
    : {'aria-current': active ? 'true' : undefined, 'data-active': active ? 'true' : undefined};
}

export default SideNav;
