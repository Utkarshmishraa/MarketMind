'use client';
import type {ReactNode, UIEvent} from 'react';
import {useMemo, useState} from 'react';
import styles from './ui.module.css';

// T-1212: the one table. Columns say how to show a cell (`render`) and what to sort by (`sortValue`, a field read,
// not a calculation). Above `virtualizeAbove` rows (default 200) only the visible window is rendered, with spacer rows
// keeping the scroll height; no virtualisation library is added for this.
export interface Column<Row> {
  key: string;
  header: ReactNode;
  render?: (row: Row) => ReactNode;
  /** Value to sort by; a column without it is not sortable. */
  sortValue?: (row: Row) => string | number | null | undefined;
  align?: 'start' | 'end' | 'center';
  width?: string;
}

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

export default function DataTable<Row>({columns, rows, rowKey, label, initialSort, empty, onSortChange, virtualizeAbove = 200, height = 480}: DataTableProps<Row>) {
  const [sort, setSort] = useState<SortState | undefined>(initialSort);
  const [scrollTop, setScrollTop] = useState(0);
  const sorted = useMemo(
    () => sortRows(rows || [], columns.find((c) => c.key === sort?.key), sort?.dir || 'asc'),
    [rows, columns, sort],
  );
  if (!sorted.length) return <>{empty ?? null}</>;

  const virtual = sorted.length > virtualizeAbove;
  const {start, end} = virtual ? visibleWindow(sorted.length, scrollTop, height) : {start: 0, end: sorted.length};
  const toggle = (key: string) => {
    const next = sort?.key === key ? {key, dir: sort.dir === 'asc' ? 'desc' as const : 'asc' as const} : {key, dir: 'asc' as const};
    setSort(next);
    onSortChange?.(next);
  };
  const onScroll = virtual ? (event: UIEvent<HTMLDivElement>) => setScrollTop(event.currentTarget.scrollTop) : undefined;

  return (
    <div className={styles.tableWrap} data-ui="data-table" data-virtual={virtual ? 'true' : undefined}
      style={virtual ? {maxHeight: height, overflowY: 'auto'} : undefined} onScroll={onScroll}>
      <table className={styles.table} aria-label={label} aria-rowcount={sorted.length + 1}>
        <thead>
          <tr>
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
          {start > 0 ? <tr aria-hidden="true" data-spacer="top" style={{height: start * ROW_HEIGHT}} /> : null}
          {sorted.slice(start, end).map((row, i) => (
            <tr key={rowKey(row)} aria-rowindex={start + i + 2} style={virtual ? {height: ROW_HEIGHT} : undefined}>
              {columns.map((c) => (
                <td key={c.key} data-align={c.align}>{c.render ? c.render(row) : String((row as Record<string, unknown>)[c.key] ?? '')}</td>
              ))}
            </tr>
          ))}
          {end < sorted.length ? <tr aria-hidden="true" data-spacer="bottom" style={{height: (sorted.length - end) * ROW_HEIGHT}} /> : null}
        </tbody>
      </table>
    </div>
  );
}
