'use client';
// T-3266 (owner 8 Nov 2026: "the side menu of all 3 pages is one such potential target"): ONE section of the left menu
// (components/ui/SideNav) for the Desk, Trades and Charts. Each page used to draw its own copy (a head, the fold, the
// rows box); now this is the one section: the head (title, count, newest time folded: SideHead) and, open, its rows.
// Owner 10 Nov 2026 (restore the old list look): the section and its rows keep the old Desk lane spacing (ui.css
// .ui-side-section / .ui-side-rows), so the three pages' lists read as before.
// The page keeps its own fold state (persisted or not) and its own row content. Presentation only.
import type {ReactNode} from 'react';
import {SideHead} from './SideNav';

export interface SideSectionProps {
  title: string;
  open: boolean;
  onToggle: () => void;
  children?: ReactNode;
  /** the section's count (folded, the fold summary says it unless foldCount is null) */
  count?: ReactNode;
  foldCount?: number | null;
  newest?: number | null;
  /** the rows box's id (aria-controls of the head); without it the rows are drawn straight into the section */
  rowsId?: string;
  /** the section element: a group box (Trades, Desk) or a <section> (Charts) */
  as?: 'div' | 'section';
  testid?: string;
  headTestid?: string;
  className?: string;
  /** a short title while folded */
  foldedTitle?: string;
  /** anything after the count in the head */
  extra?: ReactNode;
  [data: `data-${string}`]: string | undefined;
}

export function SideSection({title, open, onToggle, children = null, count = null, foldCount, newest = null, rowsId,
  as = 'div', testid, headTestid, className, foldedTitle, extra, ...data}: SideSectionProps) {
  const Box = as;
  const role = as === 'div' ? 'group' : undefined;
  return (
    <Box className={`ui-side-section${className ? ` ${className}` : ''}`} role={role} aria-label={title} data-testid={testid} data-folded={open ? undefined : true} {...data}>
      <SideHead open={open} onToggle={onToggle} title={title} count={count} foldCount={foldCount} newest={newest}
        controls={rowsId} testid={headTestid} foldedTitle={foldedTitle} extra={extra} />
      {!open ? null : rowsId ? <div id={rowsId} className="ui-side-rows">{children}</div> : children}
    </Box>
  );
}

export default SideSection;
