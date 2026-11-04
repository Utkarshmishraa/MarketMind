'use client';
// T-2642 (owner mandate Part 4.3 + 6): Backtest › Paper "Performance" section on the one layout: the performance matrix
// by idea type (a row opens its alerts, each with its chart link), what each check adds over the base trigger, and the
// daily / weekly research summary. Formatting only (./performance-model): every figure comes from the server. Faces are
// glance rows (T-2532); the sentences are the row's tooltip and drawer. PAPER / SIMULATED; replay and the modelled
// backtest are their own lines, never mixed into a paper row.
import {useEffect, useState} from 'react';
import {Chip, useDrawer} from '@/components/ui';
import {istStamp} from '@/lib/ist-format';
import {usePerformance, useResearchSummary} from '@/hooks/usePerformance';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';
import {confirmationRows, fetchOutcomeRecords, otherBlocks, recordItems, summaryLines, typeRows} from './performance-model';
import own from '@/components/backtesting/BacktestScreens.module.css';
import {TimeframeTable} from '@/components/backtesting/TuningProgress';
import {timeframeModel} from '@/components/backtesting/tuning-progress';

const ROWS_IN_CARD = 6;
// T-2642 Part 8: the one vocabulary's label (lib/ui-core/provenance.js), on each card and in each row drawer
const PAPER = provenanceLabel('PAPER_LIVE', 'paper');
const paperChip = () => <Chip tone="dec">{PAPER}</Chip>;

/** The outcome records behind one matrix row (the drawer), each with its chart link. */
function RowRecords({params, row}) {
  const [body, setBody] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let live = true;
    fetchOutcomeRecords(fetch, params).then(b => { if (live) setBody(b); }).catch(e => { if (live) setError(e?.message || 'Request failed'); });
    return () => { live = false; };
  }, [params]);
  const items = recordItems(body);
  return <div data-testid="performance-row-records">
    {row ? <>
      <p className={own.line}>{row.counts}</p>
      <p className={own.line}><span className={own.fig} data-tone={row.tone}>{row.result}</span>{row.range ? ` · ${row.range}` : ''}{row.winRate ? ` · ${row.winRate}` : ''}</p>
      {row.extra ? <p className={own.line}>{row.extra}</p> : null}
      {row.regimes?.length ? <p className={own.line}>By market type: {row.regimes.join(' · ')}</p> : null}
    </> : null}
    {error ? <p className={own.said} data-ok="no" role="alert">Alerts unavailable: {error}</p> : null}
    {!body && !error ? <p className="ui-state" role="status">Loading alerts…</p> : null}
    {body ? <ul className={own.rows}>{items.map(i => <li key={i.key} className={`${own.row} ${own.srow}`} data-testid="performance-record">
      <span className={own.name}>{i.title}</span>
      <span className={own.fig} data-tone={i.tone}>{i.result || i.state}</span>
      <span className={own.dim}>{i.state} · {i.provenance}{i.when ? ` · ${istStamp(i.when) || ''}` : ''}{i.reasons ? ` · ${i.reasons}` : ''}
        {i.chartHref ? <> · <a href={i.chartHref} data-testid="performance-record-chart">chart</a></> : null}</span>
    </li>)}</ul> : null}
    {body && !items.length ? <p className={own.line}>No alerts recorded for this row.</p> : null}
  </div>;
}

// owner 4 Nov 2026 ("what matrix is there?"): the matrix columns in words (each part a few words: T-2532), and each
// card's one-line help ("?" in its head)
export const MATRIX_LEGEND = Object.freeze([
  ['Closed', 'triggered ideas that ended'],
  ['After costs', 'average per idea (R = risk)'],
  ['Won', 'share ending positive after costs'],
]);
export const PERFORMANCE_HELP = Object.freeze({
  performance: 'Every MarketMind idea on paper, by idea type: how many closed and what they made after costs; a row opens its alerts.',
  checks: 'For each confirmation check: ideas that passed it against all ideas, so you see whether the check adds anything.',
  summary: 'The research summary built after the close: what worked, what did not, and what changed, by day or week.',
});
export function MatrixLegend() {
  return <dl className={own.legend} data-testid="performance-legend">{MATRIX_LEGEND.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>;
}

function TypeRows({rows}) {
  const drawer = useDrawer();
  return <ul className={own.rows} data-testid="performance-types">
    <li className={`${own.head} ${own.prow}`} aria-hidden="true"><span>Idea type</span><span>Closed</span><span>After costs</span><span>Won</span></li>
    {rows.map(r => <li key={r.key}>
      <button type="button" className={`${own.row} ${own.prow}`} data-testid="performance-type-row" data-type={r.key}
        title={`${r.title}: ${r.counts} · ${r.result} · open its alerts`}
        onClick={() => drawer.open({id: `performance:${r.key}`, title: r.title, state: paperChip(), body: <RowRecords params={r.params} row={r} />})}>
        <span className={own.name}>{r.title}</span>
        <span className={own.num}>{r.closed}<span className={own.sr}> closed</span></span>
        <span className={own.fig} data-tone={r.tone}>{r.face}</span>
        <span className={own.dim}>{r.faceRate}</span>
      </button>
    </li>)}
  </ul>;
}

function ConfirmationRows({rows}) {
  const drawer = useDrawer();
  if (!rows.length) return <p className={own.line}>No check recorded yet.</p>;
  return <ul className={own.rows} data-testid="performance-confirmations">{rows.map(r => <li key={r.key}>
    <button type="button" className={`${own.row} ${own.srow}`} data-testid="performance-confirmation-row"
      title={`${r.title}: ${r.change}; all ${r.base}, ${r.passed}, ${r.failed}`}
      onClick={() => drawer.open({id: `performance:check:${r.key}`, title: r.title, state: paperChip(),
        body: <><p className={own.line}>{r.change}</p><p className={own.line}>All {r.base} · {r.passed} · {r.failed}</p>
          <RowRecords params={r.params} row={null} /></>})}>
      <span className={own.name}>{r.title}</span>
      <span className={own.fig} data-tone={r.tone}>{r.face}</span>
      <span className={own.dim}>{r.faceCounts}</span>
    </button>
  </li>)}</ul>;
}

function SummaryFace({kind, setKind, view, error}) {
  return <section aria-label="Research summary" data-testid="performance-summary">
    <span className={own.seg} role="group" aria-label="Summary period">
      <button className="ui-btn" type="button" aria-pressed={kind === 'daily'} onClick={() => setKind('daily')}>Day</button>
      <button className="ui-btn" type="button" aria-pressed={kind === 'weekly'} onClick={() => setKind('weekly')}>Week</button>
    </span>
    {error ? <p className={own.said} data-ok="no" role="alert" title={error.message || ''}>Summary unavailable</p> : null}
    {view.empty && !error ? <p className={own.line} title={view.why || ''}>{view.empty}</p> : null}
    {view.title ? <h3 className={own.sub}>{view.title}</h3> : null}
    {view.face.map(l => <p key={l.key} className={own.line}>{l.text}</p>)}
  </section>;
}

function SummaryDetail({view}) {
  if (!view.title) return <p className={own.line}>{view.why || view.empty}</p>;
  return <div data-testid="performance-summary-detail">
    <h3 className={own.sub}>{view.title}</h3>
    {view.lines.map(l => <p key={l.key} className={own.line}><strong>{l.head}:</strong> {l.text}</p>)}
  </div>;
}

/** The Performance cards for the Paper page's PageLayout. */
export function usePerformanceCards() {
  const [kind, setKind] = useState('daily');
  const matrix = usePerformance();
  const summary = useResearchSummary(kind);
  const ok = matrix.data?.status === 'OK';
  const rows = ok ? typeRows(matrix.data) : [];
  const checks = ok ? confirmationRows(matrix.data) : [];
  const others = ok ? otherBlocks(matrix.data) : [];
  const view = summaryLines(summary.data);
  const matrixCard = matrix.error ? {id: 'performance', title: 'Performance by idea type', help: PERFORMANCE_HELP.performance, state: 'na', reason: `Performance unavailable: ${matrix.error?.message || 'Request failed'}`}
    : matrix.data?.status === 'UNAVAILABLE' ? {id: 'performance', title: 'Performance by idea type', help: PERFORMANCE_HELP.performance, state: 'na', reason: matrix.data.reason || 'No outcome records yet.'}
      : {id: 'performance', title: 'Performance by idea type', w: 2, provenance: PAPER, help: PERFORMANCE_HELP.performance, count: rows.length || null, urgency: 'info',
        body: matrix.isPending && !matrix.data ? <p className="ui-state" role="status">Loading performance…</p>
          : rows.length ? <><TypeRows rows={rows.slice(0, ROWS_IN_CARD)} /><MatrixLegend /></> : <p className={own.line}>No idea recorded yet.</p>,
        full: rows.length > ROWS_IN_CARD ? <TypeRows rows={rows.slice(ROWS_IN_CARD)} /> : undefined,
        footer: 'After costs, 1 lot',
        detail: <>{rows.length ? <><TypeRows rows={rows} /><MatrixLegend /></> : null}
          {others.map(o => <p key={o.key} className={own.line} data-testid={`performance-${o.key}`}><Chip tone="info">{o.label}</Chip> {o.text}</p>)}
          <TimeframeTable tf={ok ? timeframeModel(matrix.data.by_timeframe) : null} />
          <p className={own.line}>{matrix.data?.note}</p></>};
  const checkCard = {id: 'performance-checks', title: 'What each check adds', provenance: PAPER, urgency: 'info', help: PERFORMANCE_HELP.checks,
    body: ok ? <ConfirmationRows rows={checks} /> : <p className={own.line}>{matrix.isPending ? 'Loading…' : 'No check recorded yet.'}</p>,
    footer: 'Passed vs all, same ideas'};
  const summaryCard = {id: 'research-summary', title: 'Research summary', provenance: PAPER, urgency: 'info', help: PERFORMANCE_HELP.summary,
    body: <SummaryFace kind={kind} setKind={setKind} view={view} error={summary.error} />,
    footer: 'Built after the close', detail: <SummaryDetail view={view} />};
  return [matrixCard, checkCard, summaryCard];
}
