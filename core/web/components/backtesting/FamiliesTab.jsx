'use client';
// T-3273 (owner 8 Nov 2026): Backtest › Idea types (the owner's Families; on screen the one word "idea type", the plain-words
// guard). ONE table: idea type, evidence grade (Proven / Small edge / No edge yet,
// the server's, graded over the plain-buying control where the research library has one), trades, win %, after-cost
// result a trade, last run. A row opens that family's detail (rules, equity curve, live against backtest) in the drawer;
// ?family=<FAMILY-SIDE> opens it on load. One read: GET /api/ideas/backtest/view/families.
import {useEffect, useRef} from 'react';
import {Chip, PageLayout, useDrawer} from '@/components/ui';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';
import {familyRows, gradeCounts} from './view-model';
import {useBacktestView} from './use-backtest-view';
import {RunHeader} from './RunHeader';
import FamilyDetail from './FamilyDetail';
import own from './BacktestScreens.module.css';

export const FAMILIES_HELP = 'Every idea type replayed on past data each night, graded on its result after costs; a row opens its rules, equity curve and live record.';
const MODELLED = provenanceLabel('MODELLED_BACKTEST', 'backtest');

const openFamily = (drawer, row, view) => drawer.open({id: `family:${row.key}`, title: row.name, size: 'wide',
  state: <Chip tone={row.badge.tone}>{row.badge.word}</Chip>, body: <FamilyDetail row={row} view={view} />});

/** The table; a family's name opens its detail. */
export function FamiliesTable({rows, view}) {
  const drawer = useDrawer();
  return <div className={own.tableWrap}><table className={`${own.table} ${own.wide}`} data-testid="families-table">
    <thead><tr><th scope="col">Idea type</th><th scope="col">Grade</th><th scope="col">Trades</th><th scope="col">Win %</th>
      <th scope="col">A trade after costs</th><th scope="col">Last run</th></tr></thead>
    <tbody>{rows.map(r => <tr key={r.key} data-testid="family-row" data-family-key={r.key} data-grade={r.grade || 'NONE'}>
      <th scope="row"><button type="button" className={own.open} data-testid="backtest-family-row" aria-haspopup="dialog" onClick={() => openFamily(drawer, r, view)}>{r.name}</button></th>
      <td><span className="ui-chip" data-tone={r.badge.tone} title={[r.why, ...r.missing.map(m => `missing: ${m}`)].filter(Boolean).join('; ') || undefined}>{r.badge.word}</span></td>
      <td>{r.trades}</td><td>{r.win}</td><td><span className={own.fig} data-tone={r.tone}>{r.result}</span></td><td>{r.lastRun}</td>
    </tr>)}</tbody>
  </table></div>;
}

function OpenOnLoad({openKey, rows, view}) {
  const drawer = useDrawer();
  const done = useRef(false);
  useEffect(() => {
    if (done.current || !openKey) return;
    const row = rows.find(r => r.key === openKey);
    if (row) { done.current = true; openFamily(drawer, row, view); }
  }, [openKey, rows, view, drawer]);
  return null;
}

/** Backtest › Families. */
export default function FamiliesTab({openKey = null}) {
  const q = useBacktestView('families');
  const view = q.data;
  const fam = view?.families;
  const rows = familyRows(fam, view?.run?.backtest?.finished_at);
  const edges = rows.filter(r => r.grade === 'PROVEN' || r.grade === 'SMALL EDGE').length;
  const card = q.isPending ? {id: 'families', title: 'Idea types', body: <p className="ui-state" role="status">Loading…</p>}
    : q.isError ? {id: 'families', title: 'Idea types', state: 'na', reason: `Could not be read: ${q.error.message}`}
      : fam?.state === 'UNAVAILABLE' && !rows.length ? {id: 'families', title: 'Idea types', state: 'na', reason: `Could not be read: ${fam.reason || 'no reason given'}`}
        : {id: 'families', title: 'Idea types', w: 3, urgency: 'info', count: rows.length, provenance: MODELLED, help: FAMILIES_HELP,
          chip: <span className="ui-chip" data-tone={edges ? 'ok' : 'info'} title={gradeCounts(rows).map(c => `${c.label} ${c.value}`).join(' · ')}>{edges ? `${edges} with an edge` : 'No edge yet'}</span>,
          body: rows.length ? <FamiliesTable rows={rows} view={view} /> : <p className="ui-state">No idea type in the latest run</p>,
          footer: 'After costs · advisory'};
  return <main className={own.screen} data-page="backtest-families" data-testid="backtest-families">
    <h1 className="ui-sr">Backtest · Idea types</h1>
    <PageLayout label="Backtest · Idea types" top={<><RunHeader view={view} error={q.error?.message} /><OpenOnLoad openKey={openKey} rows={rows} view={view} /></>}
      cards={[card]} fill />
  </main>;
}
