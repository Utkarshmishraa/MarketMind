// Owner 12 Nov 2026 ("the side menu ... must follow the KPI layout, not plain text"): the one layout of a detail popup:
// KPI tiles first (label, big value, small source / age line), then one short "why it matters" line, then the details
// in a compact table (label | value rows, or a table with column heads). Presentation only: everything arrives formatted.
import type {ReactNode} from 'react';
import FactTiles, {type FactTile} from './FactTiles';

export interface DetailRow { key?: string; label: ReactNode; value: ReactNode }
export interface DetailTable { head: ReactNode[]; rows: Array<{key: string; cells: ReactNode[]}> }

export default function DetailPanel({tiles = [], why, rows = [], table, label = 'Details', testId, children}: {
  tiles?: FactTile[]; why?: ReactNode; rows?: DetailRow[]; table?: DetailTable; label?: string; testId?: string; children?: ReactNode;
}) {
  const shown = rows.filter((r) => r.value !== null && r.value !== undefined && r.value !== '');
  return (
    <div className="ui-detail" data-detail-panel="" data-testid={testId}>
      <FactTiles tiles={tiles} label={`${label}: figures`} testId="detail-tiles" />
      {why ? <p className="ui-detail-why" data-detail-why="">{why}</p> : null}
      {shown.length ? <table className="ui-detail-table" data-detail-table="" aria-label={label}><tbody>
        {shown.map((r, i) => <tr key={r.key || i}><th scope="row">{r.label}</th><td>{r.value}</td></tr>)}
      </tbody></table> : null}
      {table && table.rows.length ? <table className="ui-detail-table" data-detail-table="" aria-label={label}>
        <thead><tr>{table.head.map((h, i) => <th key={i} scope="col">{h}</th>)}</tr></thead>
        <tbody>{table.rows.map((r) => <tr key={r.key}>{r.cells.map((c, i) => <td key={i}>{c}</td>)}</tr>)}</tbody>
      </table> : null}
      {children}
    </div>
  );
}
