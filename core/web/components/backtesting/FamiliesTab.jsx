'use client';
// T-3273 (owner 8 Nov 2026): Research › Results' "Idea types" card (the owner's Families; on screen the one word "idea
// type", the plain-words guard). ONE table: idea type, evidence grade (Proven / Small edge / No edge yet, the server's,
// graded over the plain-buying control where the research library has one), trades, first-target hit rate, after-cost
// result a trade, last run. A row opens that family's detail (rules, equity curve, live against backtest) in the drawer;
// ?family=<FAMILY-SIDE> opens it on load. One read: GET /api/ideas/backtest/view/families. T-3404: the page around it is
// ./ResultsTab; this module holds the Idea types and Winning now cards.
import Loading from '@/components/ui/Loading';
import {useEffect, useRef} from 'react';
import {Chip, DataTable, useDrawer} from '@/components/ui';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';
import {gradeCounts} from './view-model';
import FamilyDetail from './FamilyDetail';
import GlanceRows from '@/components/ui/GlanceRows';
import {winningNow} from './winning-now';
import own from './BacktestScreens.module.css';
import {LAYOUT} from '@/lib/ui-layout.js';

/** T-3800 (owner 17 Nov 2026: Idea types was 130 rows, each wrapping to five lines in a narrow column): the table shows
 *  this many rows, then "Show N more" in steps (the shared table's paging; graded rows first, the best result first). */
export const FAMILIES_FACE = 2 * LAYOUT.lists.groupRows;

export const FAMILIES_HELP = 'Every idea type replayed on past data each night, graded on its result after costs; a row opens its rules, equity curve and live record.';
const MODELLED = provenanceLabel('MODELLED_BACKTEST', 'backtest');
// T-3404: the served t1_rate is the first-target hit rate, not a win rate (core/ideas/certification_distance.py)
// UI spec RR1 (16 Nov: "3540%", "21214%", "—16 Nov": the trades, the hit rate and the date ran together): the trades and
// the hit rate are ONE labelled cell ("35 trades · 40% hit target 1"); an empty label cell is empty (no dash before the date)
// T-3800: the trades and the hit rate are two short number columns again (each with its word in the header, so a cell is
// one line), the result says its unit (rupees a trade after costs), the label and the run day fold under the row ("+")
export const FAMILY_COLUMNS = Object.freeze(['Idea type', 'Grade', 'Trades', 'Hit target 1', 'Net ₹ a trade', 'Label', 'Last run']);
const FAMILY_FACE = Object.freeze(['name', 'grade', 'trades', 'win', 'result']);

/** "35 trades · 40% hit target 1" (each figure with its own word; a missing one is left out, none at all is a dash). */
export function recordText(row) {
  const parts = [row.trades && row.trades !== '—' ? `${row.trades} ${row.trades === '1' ? 'trade' : 'trades'}` : '',
    row.win && row.win !== '—' ? `${row.win} hit target 1` : ''].filter(Boolean);
  return parts.length ? parts.join(' · ') : '—';
}

/** UI spec RR7: the idea types with no backtest in one short line (a glance row: their names in its tooltip), not one
 *  "Not tested — —" row each. {text, names} or null. */
export function untestedLine(rows) {
  const names = (rows || []).filter(r => r.kind === 'UNTESTED').map(r => r.name);
  return names.length ? {text: `${names.length} ${names.length === 1 ? 'type' : 'types'} not tested yet`, names: names.join(', ')} : null;
}

const openFamily = (drawer, row, view) => drawer.open({id: `family:${row.key}`, title: row.name, size: 'wide',
  state: <Chip tone={row.badge.tone}>{row.badge.word}</Chip>, body: <FamilyDetail row={row} view={view} />});

/** T-4313 (1): an estimate that shows a profit for a type whose trades never reached target 1 (the premium is modelled). */
export const modelledProfit = rows => rows.some(r => r.estimate && r.tone === 'gain' && r.raw?.t1_rate === 0);

/** The table; a family's name opens its detail. In a narrow card each row stacks as label and value. */
export function FamiliesTable({rows, view, face = FAMILY_FACE, pageSize}) {
  const drawer = useDrawer();
  const tested = rows.filter(r => r.kind !== 'UNTESTED');
  const untested = untestedLine(rows);
  // the one table (components/ui DataTable, stacked on a phone)
  const columns = [
    {key: 'name', header: FAMILY_COLUMNS[0], render: r => <span data-testid="family-row" data-family-key={r.key} data-grade={r.grade || 'NONE'}>
      <button type="button" className={own.open} data-testid="backtest-family-row" aria-haspopup="dialog" onClick={() => openFamily(drawer, r, view)}>{r.name}</button></span>},
    {key: 'grade', header: FAMILY_COLUMNS[1], render: r => <><Chip tone={r.badge.tone} title={[r.why, ...r.missing.map(m => `missing: ${m}`)].filter(Boolean).join('; ') || undefined}>{r.badge.word}</Chip>
      {r.earned ? <> <small data-testid="family-grade-layer" data-layer={r.earned.layer}>{r.earned.text}</small></> : null}</>},
    {key: 'trades', header: FAMILY_COLUMNS[2], align: 'end', render: r => <span data-testid="family-record" title={recordText(r)}>{r.trades}</span>},
    {key: 'win', header: FAMILY_COLUMNS[3], align: 'end'},
    // T-3547: a result that counts modelled trades is an estimate, marked beside it (its upper-bound words under the row)
    {key: 'result', header: FAMILY_COLUMNS[4], align: 'end', render: r => <span className={own.fig} data-tone={r.tone}>{r.result}{r.estimate && r.result !== '—' ? '*' : ''}</span>},
    // T-3635: the label is its own column, so every row says it in the same place
    {key: 'label', header: FAMILY_COLUMNS[5], render: r => (r.estimate && r.result !== '—' ? <Chip tone="mute" data-testid="family-estimate" title={r.raw?.upper_bound?.text || undefined}>estimate, an upper bound</Chip> : '—')},
    {key: 'lastRun', header: FAMILY_COLUMNS[6]},
  ];
  return <div>{tested.length ? <div data-testid="families-table"><DataTable columns={columns} face={face} rows={tested} rowKey={r => r.key} label="Idea types" pageSize={pageSize} /></div> : null}
    {tested.some(r => r.estimate && r.result !== '—') ? <p className="ui-state" data-testid="families-estimate-key">* an estimate (counts modelled trades): an upper bound{modelledProfit(tested) ? '. A profit beside 0% hit target 1 comes from modelled exit prices: no trade of that type reached its first target.' : ''}</p> : null}
    {untested ? <p className="ui-state" data-testid="families-untested" title={untested.names}>{untested.text}</p> : null}</div>;
}

/** ?family=<FAMILY-SIDE>: that idea type's detail opens once its row has arrived. */
export function OpenOnLoad({openKey, rows, view}) {
  const drawer = useDrawer();
  const done = useRef(false);
  useEffect(() => {
    if (done.current || !openKey) return;
    const row = rows.find(r => r.key === openKey);
    if (row) { done.current = true; openFamily(drawer, row, view); }
  }, [openKey, rows, view, drawer]);
  return null;
}

/** The Idea types card from the families read `q` and its rows (view-model familyRows). */
export function familiesCard(q, rows) {
  const fam = q.data?.families;
  const base = {id: 'families', title: 'Idea types', w: 3, help: FAMILIES_HELP};
  if (q.isPending) return {...base, body: <Loading label="Loading…" lines={1} />};
  if (q.isError) return {...base, state: 'na', reason: `Could not be read: ${q.error.message}`};
  if (fam?.state === 'UNAVAILABLE' && !rows.length) return {...base, state: 'na', reason: `Could not be read: ${fam.reason || 'no reason given'}`};
  const edges = rows.filter(r => r.grade === 'PROVEN' || r.grade === 'SMALL EDGE').length;
  return {...base, urgency: 'info', count: rows.length, provenance: MODELLED,
    chip: <Chip tone={edges ? 'ok' : 'info'} title={gradeCounts(rows).map(c => `${c.label} ${c.value}`).join(' · ')}>{edges ? `${edges} with an edge` : 'No edge yet'}</Chip>,
    // T-3800: one table, a page at a time (Show more), graded rows first; the run day once in the footer
    body: rows.length ? <FamiliesTable rows={rows} view={q.data} pageSize={FAMILIES_FACE} />
      : <p className="ui-state" data-testid="families-none">No idea type in the latest run: the nightly backtest after the close fills this table.</p>,
    footer: `After costs${rows.find(r => r.lastRun && r.lastRun !== '—') ? ` · run ${rows.find(r => r.lastRun && r.lastRun !== '—').lastRun}` : ' · advisory'}`};
}

export const WINNING_HELP = 'The rules that make money now, the options lane under the stress model (wider spreads, late fills) and what is still experimental. Modelled and research figures, never an alert.';

/** Owner 12 Nov 2026: the "Winning now" card (./winning-now.js), first on Results; null while the families load. */
export function winningCard({rows, strategies, strategiesFailed = '', loading = false}) {
  if (loading) return null;
  const w = winningNow({rows, strategies, strategiesFailed});
  return {id: 'winning-now', title: 'Winning now', w: 3, urgency: w.urgency, count: w.lines.length, provenance: MODELLED, help: WINNING_HELP,
    chip: <Chip tone={w.winning ? 'ok' : 'info'} data-testid="winning-chip">{w.chip}</Chip>,
    body: w.lines.length ? <GlanceRows scope="winning-now" label="Winning now" testId="winning-now" rows={w.lines} />
      : <p className="ui-state" data-testid="winning-none">No idea type with an edge yet, and no options lane result recorded: an idea type that earns an edge in the nightly backtest shows here first.</p>,
    footer: 'After costs · stress model · advisory'};
}
