'use client';
// Backtest › Run a test (T-1227: container only; T-1403 P6: on the one-layout template). hooks/useBacktest (React
// Query, one key per endpoint) -> components/backtesting/model.js (words and formatted numbers) -> cards: the daily
// engine's run form and result, its saved runs, Replay a day (the alert check over a recorded day) and My strategies.
// The nightly family results are the Idea families tab, the paper ledger the Paper tab. Nothing here approves a trade.
import { useEffect, useState } from 'react';
import { istStamp } from '@/lib/ist-format';
import { useBacktestRuns, useOpenBacktestRun, useRunBacktest } from '@/hooks/useBacktest';
import { EmptyState, ErrorState, Loading, PageLayout, StatTile } from './ui';
import ReplayDay from './backtesting/ReplayDay';
import MyStrategies from './backtesting/MyStrategies';
import { resultView, runList, runRequest, savedRun } from './backtesting/model';
import styles from './ResearchWorkspace.module.css';
import own from './backtesting/BacktestScreens.module.css';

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

  const typed = Boolean(symbol.trim());
  const runs = typed ? runList(history.data).map((r, i) => savedRun(r, i, istStamp)) : [];
  const historyLoading = typed && (asked !== symbol || history.isFetching);
  const historyError = typed && history.isError ? message(history.error, 'Failed to load saved runs') : '';
  const running = run.isPending;
  const opening = open.isPending ? open.variables : null;
  const runError = formError || (run.isError ? message(run.error, 'Failed to run backtest') : '') || (open.isError ? message(open.error, 'Failed to open saved run') : '');
  const shown = resultView(result);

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

  const cards = [
    {id: 'run', title: 'Run a backtest', w: 2, h: 2, chip: <span className="ui-chip" data-tone="info">Historical simulation</span>, body: <div className={styles.workspace}>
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
                <p className={styles.hint}>The strategy label names the saved run. The existing engine uses daily candles; the run settings take a holding period in days and the signal settings.</p>
                <label>Configuration (JSON)<textarea rows={3} value={configText} spellCheck={false} onChange={event => setConfigText(event.target.value)} /></label>
              </details>
              <div className={styles.actions}><button className={styles.primary} type="submit">{running ? 'Running…' : 'Run backtest'}</button></div>
            </fieldset>
            <p className={styles.hint}>Inspect sample coverage and costs before interpreting results. This run does not approve a trade.
              What the AI knows is <a href="/news?tab=knowledge">News › Knowledge</a>.</p>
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
    </div>},
    {id: 'saved', title: 'Saved runs', h: 2, body: <div className={styles.workspace}>
          <section aria-label="Saved runs" className={styles.block}>
            <div className={styles.row}><span className={styles.hint}>Daily engine runs of the typed symbol</span><button type="button" disabled={historyLoading || running} onClick={() => history.refetch()}>Refresh runs</button></div>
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
    </div>},
    {id: 'replay', title: 'Replay a day', w: 2, h: 2, body: <ReplayDay />},
    {id: 'mine', title: 'My strategies', h: 2, chip: <span className="ui-chip" data-tone="info">RESEARCH / USER</span>, body: <MyStrategies />},
  ];
  return <main className={own.screen} data-page="backtest-run">
    <h1 className="ui-sr">Backtest · Run a test</h1>
    <PageLayout label="Backtest · Run a test" cards={cards} />
  </main>;
}
