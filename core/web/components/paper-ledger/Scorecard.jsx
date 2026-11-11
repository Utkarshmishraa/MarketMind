'use client';
// Owner 12 Nov 2026: Backtest > Paper's "Lane alerts: session scorecard" card, one compact table: alerts, T1, stopped,
// time exit + / -, still open, the paper result and the base and stress results after costs; the face shows all alerts
// and the NIFTY-trend split, the drawer every split. Words: ./scorecard; figures: the server (GET
// /api/ideas/paper-scorecard, the nightly file). SIMULATED / PAPER, no order placed.
import {Chip} from '@/components/ui';
import {usePaperScorecard} from '@/hooks/usePaperLedger';
import {scorecardView, SCORECARD_TITLE} from './scorecard';
import own from '@/components/backtesting/BacktestScreens.module.css';

const HELP = 'The options lane\'s alerts of the last session: what each did, and the result at the paper, base and stress prices';
const HEAD = ['', 'Alerts', 'T1', 'Stopped', 'Time +', 'Time −', 'Open', 'Paper ₹', 'Base ₹', 'Stress ₹'];

function Table({rows, label, testid}) {
  return <table className={own.table} aria-label={label} data-testid={testid}>
    <thead><tr>{HEAD.map(h => <th key={h} scope="col">{h}</th>)}</tr></thead>
    <tbody>{rows.map(r => <tr key={r.name} data-testid="scorecard-row">
      <th scope="row">{r.name}</th><td>{r.alerts}</td><td>{r.t1}</td><td>{r.stopped}</td><td>{r.timeUp}</td>
      <td>{r.timeDown}</td><td>{r.open}</td>
      <td className={own.fig} data-tone={r.paperTone}>{r.paper}</td>
      <td className={own.fig} data-tone={r.baseTone}>{r.base}</td>
      <td className={own.fig} data-tone={r.stressTone}>{r.stress}</td>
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
      <Table rows={[view.total, ...(trend ? trend.rows : [])]} label="All alerts and by NIFTY trend" testid="scorecard-table" />
    </div>,
    footer: 'One lot each, after costs',
    detail: <div>
      <Table rows={[view.total]} label="All alerts" />
      {view.splits.map(s => <section key={s.key} aria-label={s.label}><h3 className={own.sub}>{s.label}</h3>
        <Table rows={s.rows} label={s.label} /></section>)}
      <p className={own.line}>{view.basis}</p>
    </div>};
}
