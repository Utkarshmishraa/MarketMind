'use client';
import type {ReactNode, UIEvent} from 'react';
import {useEffect, useMemo, useState} from 'react';
import styles from './ui.module.css';

// T-1212: the one table. Columns say how to show a cell (`render`) and what to sort by (`sortValue`, a field read,
// not a calculation). Above `virtualizeAbove` rows (default 200) only the visible window is rendered, with spacer rows
// keeping the scroll height; no virtualisation library is added for this.
// UI refinement X4 (review of 16 Nov 2026: tables scrolled sideways inside cards at 1366 and on a phone): `face` names
// the columns drawn in the table (the priority columns); every other column opens under its row with "More" as label /
// value pairs, so a table fits its card. On a phone (the one phone query) every row is stacked: one block per row, each
// cell with its column's label (data-label), so nothing scrolls sideways.
export interface Column<Row> {
  key: string;
  header: ReactNode;
  render?: (row: Row) => ReactNode;
  /** Value to sort by; a column without it is not sortable. */
  sortValue?: (row: Row) => string | number | null | undefined;
  align?: 'start' | 'end' | 'center';
  width?: string;
  /** plain text of the header (the stacked phone row's label and the More pairs); defaults to a string header */
  label?: string;
  /** a class for one cell of this column (a tint by the row's state, e.g. in-the-money) */
  cellClass?: (row: Row) => string | undefined;
  /** data attributes on every cell of this column (e.g. data-flow-view) */
  cellData?: Record<string, string>;
}

/** T-3793 column groups: a header row above the columns (Calls | Strike | Puts); on a phone the group's label leads each
 *  cell's label ("Calls · Price") so a stacked row still says which side a figure is. */
export interface ColumnGroup { label: string; keys: ReadonlyArray<string> }

export type SortDir = 'asc' | 'desc';
export interface SortState { key: string; dir: SortDir }

export interface DataTableProps<Row> {
  columns: ReadonlyArray<Column<Row>>;
  rows: ReadonlyArray<Row>;
  rowKey: (row: Row) => string;
  /** Accessible table name. */
  label: string;
  initialSort?: SortState;
  /** Shown instead of the table when there are no rows (usually an <EmptyState>). */
  empty?: ReactNode;
  /** Optional notification for a page-level sort summary; sorting remains owned by this primitive. */
  onSortChange?: (sort: SortState) => void;
  virtualizeAbove?: number;
  /** Scroll height of a virtualised table in px (default 480). */
  height?: number;
  /** UI refinement X4: the column keys on the face; the others open under the row ("More"). Default: every column. */
  face?: ReadonlyArray<string>;
  /** T-3793: column groups, drawn as a header row above the columns (consecutive face columns of one group share a cell). */
  groups?: ReadonlyArray<ColumnGroup>;
  /** T-3793: a row's class and data attributes (the at-the-money row, data-strike). */
  rowAttrs?: (row: Row) => Record<string, string | undefined>;
  /** data attributes of the wrap (data-chain-scroll, data-column-group). */
  wrapAttrs?: Record<string, string | undefined>;
  /** T-3800 (owner 17 Nov 2026: "long infinite list of scroll"): show this many rows, then "Show N more" in steps of it
   *  (never an inner scroll bar; virtualisation is off). The count resets when the number of rows changes (a filter). */
  pageSize?: number;
}

/** T-3800: the rows a paged table shows after `pages` steps of `pageSize` (all of them without a page size). */
export function pagedCount(total: number, pageSize: number | undefined, pages: number) {
  return pageSize && pageSize > 0 ? Math.min(total, pageSize * Math.max(1, pages)) : total;
}

/** The group header cells over the shown columns: {label, span} runs (a column in no group gets an empty cell). */
export function groupRuns<Row>(columns: ReadonlyArray<Column<Row>>, groups: ReadonlyArray<ColumnGroup>, lead = 0) {
  const of = (key: string) => groups.find((g) => g.keys.includes(key))?.label ?? '';
  const runs: {label: string; span: number}[] = lead ? [{label: '', span: lead}] : [];
  for (const c of columns) {
    const label = of(c.key);
    const last = runs[runs.length - 1];
    if (last && last.label === label && label && runs.length > (lead ? 1 : 0)) last.span += 1;
    else runs.push({label, span: 1});
  }
  return runs;
}

/** The plain label of a column (its `label`, a string header, else its key). Exported for tests. */
export const columnLabel = <Row,>(c: Column<Row>): string => c.label ?? (typeof c.header === 'string' ? c.header : c.key);

/** The face and the folded columns for a `face` list (unknown keys ignored; an empty face keeps every column). */
export function splitColumns<Row>(columns: ReadonlyArray<Column<Row>>, face?: ReadonlyArray<string>) {
  if (!face || !face.length) return {shown: columns.slice(), more: [] as Column<Row>[]};
  const keep = new Set(face);
  const shown = columns.filter((c) => keep.has(c.key));
  return shown.length ? {shown, more: columns.filter((c) => !keep.has(c.key))} : {shown: columns.slice(), more: [] as Column<Row>[]};
}

export const ROW_HEIGHT = 32;
const OVERSCAN = 8;

/** Stable sort; missing values always last, whichever direction. Exported for tests. */
export function sortRows<Row>(rows: ReadonlyArray<Row>, column: Column<Row> | undefined, dir: SortDir): Row[] {
  const list = rows.slice();
  if (!column?.sortValue) return list;
  const read = column.sortValue;
  return list
    .map((row, index) => ({row, index, value: read(row)}))
    .sort((a, b) => {
      const am = a.value === null || a.value === undefined || a.value === '';
      const bm = b.value === null || b.value === undefined || b.value === '';
      if (am || bm) return am === bm ? a.index - b.index : am ? 1 : -1;
      const cmp = typeof a.value === 'number' && typeof b.value === 'number'
        ? a.value - b.value
        : String(a.value).localeCompare(String(b.value), undefined, {numeric: true});
      return (dir === 'asc' ? cmp : -cmp) || a.index - b.index;
    })
    .map((item) => item.row);
}

/** First and last (exclusive) row index to render for a scroll offset. Exported for tests. */
export function visibleWindow(total: number, scrollTop: number, height: number, rowHeight = ROW_HEIGHT) {
  const start = Math.max(0, Math.floor(scrollTop / rowHeight) - OVERSCAN);
  const end = Math.min(total, Math.ceil((scrollTop + height) / rowHeight) + OVERSCAN);
  return {start, end};
}

export default function DataTable<Row>({columns: all, rows, rowKey, label, initialSort, empty, onSortChange, virtualizeAbove = 200, height = 480, face, groups, rowAttrs, wrapAttrs, pageSize}: DataTableProps<Row>) {
  const [pages, setPages] = useState(1);
  useEffect(() => { setPages(1); }, [rows?.length, pageSize]);
  const [sort, setSort] = useState<SortState | undefined>(initialSort);
  const [opened, setOpened] = useState<Record<string, boolean>>({});
  const {shown: columns, more} = useMemo(() => splitColumns(all, face), [all, face]);
  const cell = (c: Column<Row>, row: Row) => (c.render ? c.render(row) : String((row as Record<string, unknown>)[c.key] ?? ''));
  const groupOf = (key: string) => groups?.find((g) => g.keys.includes(key))?.label ?? '';
  // the stacked phone row's label: the group's word first when the column sits in a group of its own name
  const phoneLabel = (c: Column<Row>) => { const g = groupOf(c.key), l = columnLabel(c); return g && g !== l ? `${g} · ${l}` : l; };
  const [scrollTop, setScrollTop] = useState(0);
  const sorted = useMemo(
    () => sortRows(rows || [], all.find((c) => c.key === sort?.key), sort?.dir || 'asc'),
    [rows, all, sort],
  );
  if (!sorted.length) return <>{empty ?? null}</>;

  const paged = Boolean(pageSize && pageSize > 0);
  const shownCount = pagedCount(sorted.length, pageSize, pages);
  const virtual = !paged && sorted.length > virtualizeAbove;
  const {start, end} = virtual ? visibleWindow(sorted.length, scrollTop, height) : {start: 0, end: shownCount};
  const toggle = (key: string) => {
    const next = sort?.key === key ? {key, dir: sort.dir === 'asc' ? 'desc' as const : 'asc' as const} : {key, dir: 'asc' as const};
    setSort(next);
    onSortChange?.(next);
  };
  const onScroll = virtual ? (event: UIEvent<HTMLDivElement>) => setScrollTop(event.currentTarget.scrollTop) : undefined;

  const step = Math.min(pageSize || 0, sorted.length - shownCount);
  const pager = paged && sorted.length > (pageSize || 0) ? (
    <p className="ui-state" data-table-pager="" data-shown={shownCount} data-total={sorted.length}>
      <span>Showing {shownCount} of {sorted.length}</span>
      {step > 0 ? <> <button type="button" className="ui-btn" data-table-more="" onClick={() => setPages((n) => n + 1)}>Show {step} more</button></> : null}
      {shownCount > (pageSize || 0) ? <> <button type="button" className="ui-btn" data-table-less="" onClick={() => setPages(1)}>Show fewer</button></> : null}
    </p>
  ) : null;
  const table = (
    <div {...wrapAttrs} className={styles.tableWrap} data-ui="data-table" data-stack="phone" data-virtual={virtual ? 'true' : undefined}
      style={virtual ? {maxHeight: height, overflowY: 'auto'} : undefined} onScroll={onScroll}>
      <table className={styles.table} aria-label={label} aria-rowcount={sorted.length + 1} data-grouped={groups?.length ? 'true' : undefined}>
        <thead>
          {groups?.length ? <tr data-group-row="">
            {groupRuns(columns, groups, more.length ? 1 : 0).map((g, i) => <th key={i} scope="colgroup" colSpan={g.span} data-align="center">{g.label}</th>)}
          </tr> : null}
          <tr>
            {more.length ? <th scope="col" className={styles.moreCol}><span className="ui-sr">More</span></th> : null}
            {columns.map((c) => {
              const active = sort?.key === c.key;
              const ariaSort = active ? (sort.dir === 'asc' ? 'ascending' : 'descending') : c.sortValue ? 'none' : undefined;
              return (
                <th key={c.key} scope="col" aria-sort={ariaSort} data-align={c.align} style={c.width ? {width: c.width} : undefined}>
                  {c.sortValue ? (
                    <button type="button" className={styles.sortButton} onClick={() => toggle(c.key)}>
                      {c.header}<span aria-hidden="true" className={styles.sortMark}>{active ? (sort.dir === 'asc' ? '▲' : '▼') : '↕'}</span>
                    </button>
                  ) : c.header}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {virtual && start > 0 ? <tr aria-hidden="true" data-spacer="top" style={{height: start * ROW_HEIGHT}} /> : null}
          {sorted.slice(start, end).map((row, i) => {
            const key = rowKey(row);
            const open = Boolean(opened[key]);
            return [
              <tr key={key} {...rowAttrs?.(row)} aria-rowindex={start + i + 2} style={virtual ? {height: ROW_HEIGHT} : undefined}>
                {more.length ? <td className={styles.moreCol} data-label="">
                  <button type="button" className={styles.moreBtn} data-row-more={key} aria-expanded={open}
                    aria-label={`${open ? 'Less' : 'More'} about this row`} onClick={() => setOpened((o) => ({...o, [key]: !o[key]}))}>{open ? '−' : '+'}</button>
                </td> : null}
                {columns.map((c) => (
                  <td key={c.key} {...c.cellData} className={c.cellClass?.(row)} data-align={c.align} data-label={phoneLabel(c)}><div className={styles.cellValue}>{cell(c, row)}</div></td>
                ))}
              </tr>,
              open && more.length ? <tr key={`${key}:more`} data-row-detail={key}>
                <td colSpan={columns.length + 1}><dl className={styles.morePairs}>{more.map((c) => <div key={c.key}><dt>{columnLabel(c)}</dt><dd>{cell(c, row)}</dd></div>)}</dl></td>
              </tr> : null,
            ];
          })}
          {virtual && end < sorted.length ? <tr aria-hidden="true" data-spacer="bottom" style={{height: (sorted.length - end) * ROW_HEIGHT}} /> : null}
        </tbody>
      </table>
    </div>
  );
  return pager ? <>{table}{pager}</> : table;
}
