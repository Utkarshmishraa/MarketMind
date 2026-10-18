'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { backendFetch, getBacktestRuns, runBacktest, syncKnowledge, getKnowledgeSyncStatus } from '@/lib/api-client';
import { aiadKnowledgeUrl } from '@/lib/aiad';
import { useOnThisPc } from '@/lib/app-access';
import styles from './ResearchWorkspace.module.css';
import PageHeader from './ui/PageHeader';
import { istStamp } from '@/lib/ist-format';
import BacktestFamilies from './BacktestFamilies';
import ReplayDayCheck from './ReplayDayCheck';

const message = (error, fallback) => error instanceof Error ? error.message : fallback;
const list = value => Array.isArray(value) ? value : [];
const present = value => value == null ? 'Unavailable' : typeof value === 'object' ? JSON.stringify(value) : String(value);
const numeric = value => typeof value === 'number' && Number.isFinite(value);

function Metrics({ run }) {
  const metrics = run?.metrics || {};
  // The actual API defines win_rate as a fraction. Legacy winRate is a percent.
  const winRate = numeric(metrics.win_rate) ? `${(metrics.win_rate * 100).toFixed(1)}%`
    : numeric(run?.winRate) ? `${run.winRate}%` : 'Unavailable';
  const trades = metrics.total_trades ?? (Array.isArray(run?.trades) ? run.trades.length : run?.trades ?? run?.count);
  const factor = metrics.profit_factor ?? run?.profitFactor;
  return <dl className={styles.metrics}>
    <div><dt>Win rate</dt><dd>{winRate}</dd></div>
    <div><dt>Trades</dt><dd>{present(trades)}</dd></div>
    <div><dt>Profit factor</dt><dd>{numeric(factor) ? factor.toFixed(2) : 'Unavailable'}</dd></div>
  </dl>;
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
  const [runs, setRuns] = useState([]);
  const [result, setResult] = useState(null);
  const [running, setRunning] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [runError, setRunError] = useState('');
  const [historyError, setHistoryError] = useState('');
  const [opening, setOpening] = useState(null);
  const historyRequest = useRef(0);
  const [syncing, setSyncing] = useState(false);
  const [syncResponse, setSyncResponse] = useState(null);
  const [syncError, setSyncError] = useState('');
  // AIAD (:3100) is a separate service port and is not routed through the Tailscale Serve client entry point.
  const aiadHere = useOnThisPc();

  const loadHistory = useCallback(async () => {
    const request = ++historyRequest.current;
    setHistoryLoading(true);
    setHistoryError('');
    setRuns([]);
    try {
      const data = await getBacktestRuns({ symbol: symbol.trim(), limit });
      if (request === historyRequest.current) setRuns(list(data?.runs ?? data?.items));
    } catch (error) {
      if (request === historyRequest.current) setHistoryError(message(error, 'Failed to load saved runs'));
    } finally {
      if (request === historyRequest.current) setHistoryLoading(false);
    }
  }, [symbol, limit]);

  useEffect(() => {
    setRuns([]);
    if (!symbol.trim()) { setHistoryLoading(false); setHistoryError(''); return undefined; }   // T-427: nothing to ask for yet
    setHistoryLoading(true);
    const timer = setTimeout(loadHistory, 250);
    return () => { clearTimeout(timer); historyRequest.current += 1; };
  }, [loadHistory, symbol]);

  async function handleRun(event) {
    event.preventDefault();
    setRunError('');
    let config;
    try {
      config = JSON.parse(configText);
      if (!config || Array.isArray(config) || typeof config !== 'object') throw new Error('Configuration must be a JSON object.');
      if (!symbol.trim() || !startDate || !endDate || startDate > endDate) throw new Error('Choose a symbol and a valid start/end date range.');
    } catch (error) { setRunError(message(error, 'Check the run configuration')); return; }
    const request = { symbol: symbol.trim().toUpperCase(), start_date: startDate, end_date: endDate,
      config: { ...config, strategy_name: strategy.trim() || 'default' } };
    setRunning(true);
    try {
      const output = await runBacktest(request);
      setResult({ data: output, request, title: 'Latest run' });
      await loadHistory();
    } catch (error) { setRunError(message(error, 'Failed to run backtest')); }
    finally { setRunning(false); }
  }

  async function openRun(run) {
    setOpening(run.id);
    setRunError('');
    try {
      const response = await backendFetch(`/api/backtest/runs/${encodeURIComponent(run.id)}`, { cache: 'no-store' });
      if (!response.ok) throw new Error('Saved run details are unavailable.');
      setResult({ data: await response.json(), title: `Saved run ${run.id}` });
    } catch (error) { setRunError(message(error, 'Failed to open saved run')); }
    finally { setOpening(null); }
  }

  async function requestSync() {
    setSyncing(true);
    setSyncError('');
    setSyncResponse(null);
    try {
      const started = await syncKnowledge();
      setSyncResponse({...started, status: 'publishing'});
      // The publish runs in the background: poll until it finishes so the counts are real, not "Unavailable".
      for (let i = 0; i < 90; i += 1) {
        await new Promise(resolve => setTimeout(resolve, 2000));
        const state = await getKnowledgeSyncStatus();
        if (!state.running) { setSyncResponse(state); break; }
      }
    }
    catch (error) { setSyncError(message(error, 'Publishing to AIAD failed')); }
    finally { setSyncing(false); }
  }

  return <main className={styles.workspace}>
    <PageHeader title="Backtest" purpose="Test a strategy on past prices before trusting it. Check the result summary first; the detail tables are secondary." meta="Backtests here; evidence search and AI in AIAD"
      actions={aiadHere ? <a className={styles.primary} href={aiadKnowledgeUrl(symbol)} target="_blank" rel="noopener noreferrer">Evidence in AIAD ↗</a> : null} />
    <div className={styles.panes}>
      <div className={styles.resultsPane}><BacktestFamilies /><ReplayDayCheck /></div>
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
              <div className={styles.actions}><button className={styles.primary} type="submit">{running ? 'Running…' : 'Run backtest'}</button>{aiadHere && <a href={aiadKnowledgeUrl(symbol.trim())} target="_blank" rel="noopener noreferrer">Research this symbol in AIAD ↗</a>}</div>
            </fieldset>
            <p className={styles.hint}>Inspect sample coverage and costs before interpreting results. This run does not approve a trade.</p>
          </form>
          {runError && <p role="alert" className={styles.error}>{runError}</p>}
          {result && <section className={styles.block} aria-label="Backtest result">
            <div className={styles.row}><h3>{result.title}</h3><span>{result.data.symbol || result.request?.symbol || 'Symbol unavailable'}</span></div>
            <p className={styles.hint}>{result.request ? `${result.request.start_date} → ${result.request.end_date} · ${result.request.config.strategy_name}` : `${result.data.startDate || 'Start unavailable'} → ${result.data.endDate || 'End unavailable'}`}</p>
            <Metrics run={result.data} />
            <p className={styles.hint} data-testid="engine-label">{ENGINE_LABEL}</p>
            <details className={styles.details}><summary>Full result & trades</summary><pre>{JSON.stringify(result.data, null, 2)}</pre></details>
            <details className={styles.details}><summary>Run settings</summary><pre>{JSON.stringify(result.request || result.data.config || {}, null, 2)}</pre></details>
          </section>}
          <section aria-label="Saved runs" className={styles.block}>
            <div className={styles.row}><h3>Saved runs</h3><button type="button" disabled={historyLoading || running} onClick={loadHistory}>Refresh runs</button></div>
            <label className={styles.limit}>History limit<input type="number" min="1" max="100" value={limit} disabled={running} onChange={event => setLimit(Math.min(100, Math.max(1, Number(event.target.value) || 10)))} /></label>
            {historyLoading && <p role="status" className={styles.hint}>Loading saved runs…</p>}
            {historyError && <p role="alert" className={styles.error}>{historyError}</p>}
            {!symbol.trim() && <p className={styles.hint}>Type a symbol to see its runs.</p>}
            {symbol.trim() && !historyLoading && !historyError && runs.length === 0 && <p className={styles.hint}>No backtest runs returned yet.</p>}
            {runs.map((run, index) => <article className={styles.savedRun} key={run.id ?? index}>
              <div className={styles.row}><strong>{run.symbol || 'Symbol unavailable'}</strong><span>{run.strategyName || run.strategy || 'Strategy unavailable'}</span></div>
              <small>{run.startDate || 'Start unavailable'} → {run.endDate || 'End unavailable'} · Saved {istStamp(run.runTime) || 'time unavailable'}</small>
              {(run.summary || run.note) && <p>{run.summary || run.note}</p>}
              {(run.metrics || run.winRate != null || run.trades != null || run.profitFactor != null) && <Metrics run={run} />}
              {run.id != null && <button type="button" disabled={opening !== null || running} onClick={() => openRun(run)}>{opening === run.id ? 'Opening…' : `Open run ${run.id}`}</button>}
            </article>)}
          </section>
        </div>
      </section>
      <section className={styles.pane} data-active aria-label="Knowledge publishing">
        <header className={styles.paneHeading}><h2>Knowledge</h2><span>Managed by AIAD</span></header>
        <div className={styles.scroll}>
          <section className={styles.block}>
            <p className={styles.hint}>MIA publishes its news, market events, ticker snapshots, research documents and Orchestrator evidence to AIAD, which stores and searches them (with point-in-time cut-offs). Ask questions and browse evidence in AIAD.</p>
            <div className={styles.actions}>
              {aiadHere ? <a className={styles.primary} href={aiadKnowledgeUrl(symbol)} target="_blank" rel="noopener noreferrer">Open AIAD Knowledge ↗</a>
                : aiadHere === false && <span className={styles.hint}>AIAD Knowledge is on a separate local service and is not exposed through Tailscale Serve.</span>}
              <button type="button" onClick={requestSync} disabled={syncing}>{syncing ? 'Publishing…' : 'Publish MIA data to AIAD now'}</button>
            </div>
            {syncError && <p role="alert" className={styles.error}>{syncError}</p>}
            {syncResponse && <p role="status" className={styles.hint}>{syncResponse.status === 'publishing' ? 'Publishing to AIAD…' : <>Publish: {syncResponse.status || 'unknown'} · accepted {present(syncResponse.published)} · rejected {present(syncResponse.rejected)}{syncResponse.detail ? ` · ${syncResponse.detail}` : ''}. AIAD indexes them for search.</>}</p>}
          </section>
        </div>
      </section>
    </div>
  </main>;
}
