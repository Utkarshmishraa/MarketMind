'use client';
// The Backtest page (T-1227: container only). hooks/useBacktest (React Query, one key per endpoint) ->
// components/backtesting/model.js (words and formatted numbers) -> components/ui. Columns: the nightly results and the
// user's strategies, the daily engine's runs, and the AIAD knowledge publish. Nothing here approves a trade.
import { useEffect, useState } from 'react';
import { istStamp } from '@/lib/ist-format';
import { useBacktestRuns, useKnowledgeSync, useOpenBacktestRun, useRunBacktest } from '@/hooks/useBacktest';
import { EmptyState, ErrorState, Loading, StatTile } from './ui';
import PageHeader from './ui/PageHeader';
import NightlyResults from './backtesting/NightlyResults';
import ReplayDay from './backtesting/ReplayDay';
import TestReplayReport from './backtesting/TestReplayReport';
import BacktestTabs from './backtesting/BacktestTabs';
import { publishLine, resultView, runList, runRequest, savedRun } from './backtesting/model';
import styles from './ResearchWorkspace.module.css';

const message = (error, fallback) => error instanceof Error ? error.message : fallback;

function Metrics({ metrics }) {
  return <div className={styles.metrics}>{metrics.map(m => <StatTile key={m.key} label={m.label} value={m.value} />)}</div>;
}

// T-470 (T-399 MF1, MF3): what this engine can and cannot say, on every result. The daily engine works on daily candles
// (cached Kite candles, else Yahoo Finance via yfinance; the run does not report which), gross % per trade, no costs
// and no lot sizes, so no edge can be claimed from it. The certified option evidence lives in the Orchestrator.
export const ENGINE_LABEL = 'Daily engine · gross % per trade · no costs, no lots · NO EDGE CLAIM POSSIBLE · data: cached Kite daily candles, else Yahoo Finance (yfinance); this run does not report which';

export default function ResearchWorkspace() {
  const [symbol, setSymbol] = useState('');   // T-427: no prefilled symbol (dummy-data audit item 16)
  const [strategy, setStrategy] = useState('default');
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [configText, setConfigText] = useState('{}');
  const [limit, setLimit] = useState(10);
  const [result, setResult] = useState(null);
  const [formError, setFormError] = useState('');
  // T-427: no runs request until a symbol is typed (the hook is disabled for an empty symbol); typing settles for 250 ms
  const [asked, setAsked] = useState('');
  useEffect(() => { const timer = setTimeout(() => setAsked(symbol), 250); return () => clearTimeout(timer); }, [symbol]);
  const history = useBacktestRuns(asked, limit);
  const run = useRunBacktest();
  const open = useOpenBacktestRun();
  const sync = useKnowledgeSync();

  const typed = Boolean(symbol.trim());
  const runs = typed ? runList(history.data).map((r, i) => savedRun(r, i, istStamp)) : [];
  const historyLoading = typed && (asked !== symbol || history.isFetching);
  const historyError = typed && history.isError ? message(history.error, 'Failed to load saved runs') : '';
  const running = run.isPending;
  const opening = open.isPending ? open.variables : null;
  const runError = formError || (run.isError ? message(run.error, 'Failed to run backtest') : '') || (open.isError ? message(open.error, 'Failed to open saved run') : '');
  const shown = resultView(result);
  const publish = publishLine(sync.response);

  function handleRun(event) {
    event.preventDefault();
    setFormError('');
    open.reset();
    const checked = runRequest({ symbol, strategy, startDate, endDate, configText });
    if (checked.error) { setFormError(checked.error); return; }
    run.mutate(checked.request, { onSuccess: output => setResult({ data: output, request: checked.request, title: 'Latest run' }) });
  }

  function openRun(saved) {
    setFormError('');
    run.reset();
    open.mutate(saved.id, { onSuccess: data => setResult({ data, title: `Saved run ${saved.id}` }) });
  }

  return <main className={styles.workspace}>
    <PageHeader title="Backtest" purpose="Test a strategy on past prices before trusting it. Check the result summary first; the detail tables are secondary." meta="Backtests here; evidence and knowledge under AI"
      actions={<a className={styles.primary} href="/ai/news">News &amp; knowledge</a>} />
    <div className={styles.panes}>
      <div className={styles.resultsPane}><BacktestTabs nightly={<><NightlyResults /><ReplayDay /><TestReplayReport /></>} /></div>
      <section id="backtesting-pane" className={styles.pane} data-active aria-label="Backtesting">
        <header className={styles.paneHeading}><h2>Backtesting</h2><span>Historical simulation</span></header>
        <div className={styles.scroll}>
          <form aria-label="Run a backtest" onSubmit={handleRun} className={styles.block}>
            <fieldset disabled={running || opening !== null}>
              <div className={styles.fields}>
                <label>Backtest symbol<input required maxLength={40} value={symbol} placeholder="e.g. RELIANCE" onChange={event => setSymbol(event.target.value)} /></label>
                <label>Strategy label<input value={strategy} onChange={event => setStrategy(event.target.value)} /></label>
                <label>Start date<input required type="date" value={startDate} onChange={event => setStartDate(event.target.value)} /></label>
                <label>End date<input required type="date" min={startDate || undefined} value={endDate} onChange={event => setEndDate(event.target.value)} /></label>
              </div>
              <details className={styles.details}>
                <summary>Run configuration</summary>
                <p className={styles.hint}>The strategy label names the saved run. The existing engine uses daily candles; configuration accepts horizon_days and signal_params.</p>
                <label>Configuration (JSON)<textarea rows={3} value={configText} spellCheck={false} onChange={event => setConfigText(event.target.value)} /></label>
              </details>
              <div className={styles.actions}><button className={styles.primary} type="submit">{running ? 'Running…' : 'Run backtest'}</button></div>
            </fieldset>
            <p className={styles.hint}>Inspect sample coverage and costs before interpreting results. This run does not approve a trade.</p>
          </form>
          {runError && <p role="alert" className={styles.error}>{runError}</p>}
          {shown && <section className={styles.block} aria-label="Backtest result">
            <div className={styles.row}><h3>{shown.title}</h3><span>{shown.symbol}</span></div>
            <p className={styles.hint}>{shown.span}</p>
            <Metrics metrics={shown.metrics} />
            <p className={styles.hint} data-testid="engine-label">{ENGINE_LABEL}</p>
            <details className={styles.details}><summary>Full result & trades</summary><pre>{shown.full}</pre></details>
            <details className={styles.details}><summary>Run settings</summary><pre>{shown.settings}</pre></details>
          </section>}
          <section aria-label="Saved runs" className={styles.block}>
            <div className={styles.row}><h3>Saved runs</h3><button type="button" disabled={historyLoading || running} onClick={() => history.refetch()}>Refresh runs</button></div>
            <label className={styles.limit}>History limit<input type="number" min="1" max="100" value={limit} disabled={running} onChange={event => setLimit(Math.min(100, Math.max(1, Number(event.target.value) || 10)))} /></label>
            {historyLoading && <Loading label="Loading saved runs…" lines={2} />}
            {historyError && <ErrorState title="Saved runs unavailable" message={historyError} />}
            {!typed && <p className={styles.hint}>Type a symbol to see its runs.</p>}
            {typed && !historyLoading && !historyError && runs.length === 0 && <EmptyState title="No backtest runs returned yet." />}
            {runs.map(saved => <article className={styles.savedRun} key={saved.key}>
              <div className={styles.row}><strong>{saved.symbol}</strong><span>{saved.strategy}</span></div>
              <small>{saved.span}</small>
              {saved.note && <p>{saved.note}</p>}
              {saved.metrics && <Metrics metrics={saved.metrics} />}
              {saved.id != null && <button type="button" disabled={opening !== null || running} onClick={() => openRun(saved)}>{opening === saved.id ? 'Opening…' : `Open run ${saved.id}`}</button>}
            </article>)}
          </section>
        </div>
      </section>
      <section className={styles.pane} data-active aria-label="Knowledge publishing">
        <header className={styles.paneHeading}><h2>Knowledge</h2><span>Managed by AIAD</span></header>
        <div className={styles.scroll}>
          <section className={styles.block}>
            <p className={styles.hint}>MIA publishes its news, market events, ticker snapshots, research documents and Orchestrator evidence to AIAD, which stores and searches them (with point-in-time cut-offs). Browse what it holds under AI · News &amp; knowledge.</p>
            <div className={styles.actions}>
              <a className={styles.primary} href="/ai/news">Open News &amp; knowledge</a>
              <button type="button" onClick={sync.publish} disabled={sync.syncing}>{sync.syncing ? 'Publishing…' : 'Publish MIA data to AIAD now'}</button>
            </div>
            {sync.error && <ErrorState title="Publishing to AIAD failed" message={sync.error} />}
            {publish && <p role="status" className={styles.hint}>{publish}</p>}
          </section>
        </div>
      </section>
    </div>
  </main>;
}
