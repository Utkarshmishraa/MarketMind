'use client';
// T-3273 (owner 8 Nov 2026): Backtest › Research rules: the nightly research rule library (patterns, oscillators, crossovers,
// the owner's setups), each line's grade (Proven / Small edge / No edge, graded on its edge over plain buying where the
// library has a no-signal control: T-3256), the cells by market type at the signal (T-3249), and where the rules fired
// today. One prepared read: GET /api/ideas/backtest/view/research-rules (the library's latest.json, the server's view).
// The rows' words are ./research-rules (T-3231). RESEARCH, not certified: no idea, alert or order comes from a rule.
import {Chip, PageLayout} from '@/components/ui';
import GlanceRows from '@/components/ui/GlanceRows';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';
import {researchRulesModel} from './research-rules';
import {marketCellRows, waitingCount} from './research-cells';
import {useBacktestView} from './use-backtest-view';
import {RunHeader} from './RunHeader';
import own from './BacktestScreens.module.css';

export const RESEARCH_HELP = Object.freeze({
  library: 'Every research rule runs each night on past sessions and on new ones as they arrive; graded after costs, against plain buying where possible.',
  market: 'Each rule split by the market type at its signal (NIFTY trending up, range, trending down): the same grading per cell.',
  fired: 'Where a research rule fired in the latest session. Research only: never an idea or an alert.',
});
const FACE_ROWS = 12;

function CellTable({rows}) {
  return <div className={own.tableWrap}><table className={`${own.table} ${own.wide}`} data-testid="research-cells">
    <thead><tr><th scope="col">Rule</th><th scope="col">Grade</th><th scope="col">Timeframe</th><th scope="col">Side</th><th scope="col">Market</th>
      <th scope="col">Trades</th><th scope="col">Win %</th><th scope="col">A trade after costs</th><th scope="col">Over plain buying</th></tr></thead>
    <tbody>{rows.map(r => <tr key={r.key} data-testid="research-cell" data-grade={r.grade || 'NONE'}>
      <th scope="row" title={r.title}>{r.name}</th><td><span className="ui-chip" data-tone={r.badge.tone}>{r.badge.word}</span></td>
      <td>{r.timeframe}</td><td>{r.side}</td><td>{r.market}</td><td>{r.trades}</td><td>{r.win}</td>
      <td><span className={own.fig} data-tone={r.tone}>{r.mean}</span></td><td>{r.edge}</td>
    </tr>)}</tbody>
  </table></div>;
}

export default function ResearchRulesTab() {
  const q = useBacktestView('research-rules');
  const view = q.data;
  const body = view?.research_rules;
  const v = q.isError ? {state: 'na', reason: `Could not be read: ${q.error.message}`} : researchRulesModel(body ? {research_rules: body} : null);
  const label = provenanceLabel(body?.label || 'RESEARCH', 'backtest');
  let cards;
  if (v.state === 'loading') cards = [{id: 'library', title: 'Research rules', body: <p className="ui-state" role="status">Loading…</p>}];
  else if (v.state === 'na') cards = [{id: 'library', title: 'Research rules', state: 'na', reason: v.reason.startsWith('Could not') ? v.reason : `Could not be read: ${v.reason}`}];
  else {
    const waiting = waitingCount(body);
    const night = waiting ? [v.night, {key: 'rr-waiting', testId: 'research-rules-waiting', label: 'Waiting', value: `${waiting} rules`, level: 'info',
      sentence: `${waiting} rules did not fit tonight's time budget: they run first next night and keep their last result.`}] : [v.night];
    const cells = marketCellRows(body);
    cards = [
      {id: 'library', title: 'Research rules', w: 2, urgency: v.edge ? 'watch' : 'info', count: v.rows.length, provenance: label, help: RESEARCH_HELP.library,
        chip: <Chip tone="info">Research</Chip>,
        body: <div data-testid="research-rules"><GlanceRows scope="research" label="Research rules" testId="research-rules-lines" rows={[...night, ...v.rows.slice(0, FACE_ROWS)]} /></div>,
        full: v.rows.length > FACE_ROWS ? <GlanceRows scope="research-more" label="More research rules" rows={v.rows.slice(FACE_ROWS)} /> : undefined,
        footer: 'Nightly · not certified · never an alert'},
      {id: 'market', title: 'By market type', w: 2, urgency: 'info', count: cells.length, provenance: label, help: RESEARCH_HELP.market,
        body: cells.length ? <CellTable rows={cells} /> : <p className={own.line} data-testid="research-cells-none">No market-type cells scored yet</p>},
      {id: 'fired', title: 'Fired today', urgency: 'info', count: v.fired.length, provenance: label, help: RESEARCH_HELP.fired,
        body: <GlanceRows scope="research-fired" label="Fired today" testId="research-rules-fired" rows={v.firedFace} />},
    ];
  }
  return <main className={own.screen} data-page="backtest-research-rules">
    <h1 className="ui-sr">Backtest · Research rules</h1>
    <PageLayout label="Backtest · Research rules" top={<RunHeader view={view} error={q.error?.message} />} cards={cards} fill />
  </main>;
}
