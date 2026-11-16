'use client';
// Owner 12 Nov 2026: Backtest > Paper's "Lane alerts: session scorecard" card, one compact table: alerts, T1, stopped,
// time exit + / -, still open, the paper result and the base and stress results after costs; the face shows all alerts
// and the NIFTY-trend split, the drawer every split. Words: ./scorecard; figures: the server (GET
// /api/ideas/paper-scorecard, the nightly file). SIMULATED / PAPER, no order placed.
import {Chip} from '@/components/ui';
import {usePaperScorecard} from '@/hooks/usePaperLedger';
import {scorecardView, SCORECARD_TITLE} from './scorecard';
import own from '@/components/backtesting/BacktestScreens.module.css';

const HELP = 'The options lane\'s last-session alerts: what each did, at paper, base and stress prices';
// UI spec RP2 (16 Nov: a 10-column table scrolled sideways inside the 441 px card, "Base ₹" and "Stress ₹" cut): the
// card's face shows four columns (Alerts · Target 1 · Stopped · Paper ₹); the drawer keeps every column.
// WP-1: use the shared DataTable "face columns" prop (X4) once it lands.
export const COLUMNS = Object.freeze([
  {key: 'alerts', head: 'Alerts', face: true}, {key: 't1', head: 'Target 1', face: true}, {key: 'stopped', head: 'Stopped', face: true},
  {key: 'timeUp', head: 'Time +'}, {key: 'timeDown', head: 'Time −'}, {key: 'open', head: 'Open'},
  {key: 'paper', head: 'Paper ₹', tone: 'paperTone', face: true}, {key: 'base', head: 'Base ₹', tone: 'baseTone'},
  {key: 'stress', head: 'Stress ₹', tone: 'stressTone'}]);

function Table({rows, label, testid, face = false}) {
  const cols = face ? COLUMNS.filter(c => c.face) : COLUMNS;
  return <table className={own.table} aria-label={label} data-testid={testid} data-face={face ? 'true' : undefined}>
    <thead><tr><th scope="col" />{cols.map(c => <th key={c.key} scope="col">{c.head}</th>)}</tr></thead>
    <tbody>{rows.map(r => <tr key={r.name} data-testid="scorecard-row">
      <th scope="row">{r.name}</th>
      {cols.map(c => <td key={c.key} className={c.tone ? own.fig : undefined} data-tone={c.tone ? r[c.tone] : undefined}>{r[c.key]}</td>)}
    </tr>)}</tbody>
  </table>;
}

/** The card for the page's PageLayout. */
export function usePaperScorecardCard() {
  const read = usePaperScorecard();
  if (read.error && !read.data) return {id: 'lane-scorecard', title: SCORECARD_TITLE, state: 'na', reason: `Scorecard unavailable: ${read.error?.message || 'Request failed'}`};
  if (!read.data) return {id: 'lane-scorecard', title: SCORECARD_TITLE, w: 2, urgency: 'info', calm: true, help: HELP, body: <p className="ui-state" role="status">Loading the scorecard…</p>};
  const view = scorecardView(read.data);
  if (view.state === 'na') return {id: 'lane-scorecard', title: SCORECARD_TITLE, state: 'na', reason: `Scorecard unavailable: ${view.reason}`};
  if (view.state === 'empty') return {id: 'lane-scorecard', title: SCORECARD_TITLE, w: 2, urgency: 'info', calm: true, help: HELP,
    body: <p className={own.line} data-testid="scorecard-empty">{view.text}</p>};
  const trend = view.splits.find(s => s.key === 'regime');
  return {id: 'lane-scorecard', title: view.title, w: 2, urgency: 'info', calm: true, help: HELP, closed: true,
    body: <div data-testid="scorecard-card">
      <p className={own.line}><Chip tone="dec">{view.note}</Chip> {view.headline}</p>
      <Table rows={[view.total, ...(trend ? trend.rows : [])]} label="All alerts and by NIFTY trend" testid="scorecard-table" face />
    </div>,
    footer: 'One lot each, after costs',
    detail: <div>
      <Table rows={[view.total]} label="All alerts" />
      {view.splits.map(s => <section key={s.key} aria-label={s.label}><h3 className={own.sub}>{s.label}</h3>
        <Table rows={s.rows} label={s.label} /></section>)}
      <p className={own.line}>{view.basis}</p>
    </div>};
}
