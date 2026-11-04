'use client';
// Owner 4 Nov 2026: Backtest > Tuning's "Tuning so far" card: nights run, variants tried per idea type with the best one's
// test-year stability, the owner's decisions, what reached live cards (nothing yet), and the offline studies with their
// verdicts. One read, shared with the Research loop card (same query key: GET /api/ideas/research-loop, its `tuning`
// block). Presentation only (./tuning-progress). RESEARCH / SIMULATED: nothing here changes a live value.
import {useQuery} from '@tanstack/react-query';
import GlanceRows from '@/components/ui/GlanceRows';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';
import {RESEARCH_LOOP_PATH} from './research-loop';
import {tuningModel} from './tuning-progress';
import own from './BacktestScreens.module.css';

const SLOW = {staleTime: 60_000, refetchInterval: 300_000, retry: false, refetchOnWindowFocus: false};
export const TUNING_HELP = 'What tuning has tried so far: nightly searches, offline studies and your decisions. A change reaches live cards only after you approve it.';

const withLines = rows => rows.map(x => (x.timeframes ? {...x, detail: <TimeframeTable tf={x.timeframes} />} : x.lines?.length ? {...x, detail: <>
  <p className={own.line}>{x.sentence}</p>
  <ul className={own.list}>{x.lines.map(l => <li key={l} className={own.line}>{l}</li>)}</ul></>} : x));

/** T-2770: the by-timeframe rows (MODELLED / RESEARCH) with their timeframe column; shared with Paper > Performance. */
export function TimeframeTable({tf}) {
  if (!tf) return null;
  return <section aria-label="By timeframe" data-testid="timeframe-table">
    <p className={own.line}><b>By timeframe</b> · {tf.label}: {tf.counts.join('; ')}</p>
    <ul className={own.rows}>
      <li className={`${own.head} ${own.tfrow}`} aria-hidden="true"><span>Timeframe</span><span>Idea</span><span>Earlier years</span><span>Newest years</span><span>Verdict</span></li>
      {tf.rows.map(x => <li key={x.key} className={`${own.row} ${own.tfrow}`} data-testid="timeframe-row" data-timeframe={x.timeframe} title={x.sentence}>
        <span className={own.num}>{x.timeframe}</span><span className={own.name}>{x.what}</span>
        <span className={own.fig}>{x.earlier}</span><span className={own.fig}>{x.newest}</span><span className={own.dim}>{x.status}</span>
      </li>)}
    </ul>
    <p className={own.line}>{tf.note}</p>
  </section>;
}

export function useTuningSoFarCard() {
  const q = useQuery({queryKey: ['orchestrator', RESEARCH_LOOP_PATH],
    queryFn: () => getJson(`${orchestratorBaseUrl()}${RESEARCH_LOOP_PATH}`, 15_000), ...SLOW});
  const v = tuningModel(q?.data, Boolean(q?.isError));
  const base = {id: 'tuning-so-far', title: 'Tuning so far', help: TUNING_HELP};
  if (v.state === 'loading') return {...base, body: <p className="ui-state" role="status">Loading…</p>};
  if (v.state === 'na') return {...base, state: 'na', reason: v.reason};
  const rows = withLines(v.rows);
  return {...base, urgency: v.waiting ? 'watch' : 'info', count: v.rows.length,
    provenance: provenanceLabel(v.label || 'RESEARCH / SIMULATED', 'backtest'),
    body: <GlanceRows scope="tuning" label="Tuning so far" testId="tuning-so-far" rows={rows} />,
    footer: 'Research only · you approve',
    detail: <div data-testid="tuning-so-far-detail">
      {rows.map(x => <section key={x.key}><p className={own.line}><b>{x.label}</b>: {x.sentence}</p>
        {x.lines?.length ? <ul className={own.list}>{x.lines.map(l => <li key={l} className={own.line}>{l}</li>)}</ul> : null}</section>)}
      <TimeframeTable tf={v.timeframes} />
    </div>};
}
