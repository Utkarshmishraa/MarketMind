'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { askResearch, backendFetch, getBacktestRuns, getKnowledgeMetrics, runBacktest, syncKnowledge } from '@/lib/api-client';
import styles from './ResearchWorkspace.module.css';
import PageHeader from './ui/PageHeader';

const DEFAULT_QUERY = 'latest market catalysts and earnings updates';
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

function Citations({ citations }) {
  return list(citations).map((citation, index) => <div className={styles.citation} key={`${citation.chunkId || 'citation'}-${index}`}>
    {citation.excerpt && <p>{citation.excerpt}</p>}
    <small>{citation.sourceName || 'Indexed evidence'} · Published {citation.publishedAt || 'unknown'} · Indexed {citation.indexedAt || 'unknown'}</small>
    {/^https?:\/\//i.test(citation.url || '') && <a href={citation.url} target="_blank" rel="noopener noreferrer">Open source ↗</a>}
  </div>);
}

export default function ResearchWorkspace({ initialFocus = 'backtesting' }) {
  const [activePane, setActivePane] = useState(initialFocus);
  const [symbol, setSymbol] = useState('RELIANCE');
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
  const [query, setQuery] = useState(DEFAULT_QUERY);
  const [researchSymbol, setResearchSymbol] = useState('');
  const [sourceType, setSourceType] = useState('');
  const [asOf, setAsOf] = useState('');
  const [answer, setAnswer] = useState(null);
  const [asked, setAsked] = useState(null);
  const [searching, setSearching] = useState(false);
  const [researchError, setResearchError] = useState('');
  const [metrics, setMetrics] = useState(null);
  const [metricsError, setMetricsError] = useState('');
  const [metricsLoading, setMetricsLoading] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [syncResponse, setSyncResponse] = useState(null);
  const [syncError, setSyncError] = useState('');
  const researchRequest = useRef(0);
  const questionInput = useRef(null);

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
    setHistoryLoading(true);
    const timer = setTimeout(loadHistory, 250);
    return () => { clearTimeout(timer); historyRequest.current += 1; };
  }, [loadHistory]);

  async function refreshKnowledge() {
    setMetricsLoading(true);
    setMetricsError('');
    try { setMetrics(await getKnowledgeMetrics()); }
    catch (error) { setMetrics(null); setMetricsError(message(error, 'Knowledge status unavailable')); }
    finally { setMetricsLoading(false); }
  }

  async function search(question = query, ticker = researchSymbol) {
    const scope = { query: question.trim(), symbol: ticker.trim(), sourceType, asOf };
    if (!scope.query) return;
    const request = ++researchRequest.current;
    setSearching(true);
    setResearchError('');
    setAnswer(null);
    setAsked(scope);
    try {
      const data = await askResearch({ ...scope, asOf: scope.asOf ? new Date(scope.asOf).toISOString() : undefined });
      if (request === researchRequest.current) setAnswer(data);
    } catch (error) {
      if (request === researchRequest.current) setResearchError(message(error, 'Research source request failed'));
    } finally {
      if (request === researchRequest.current) setSearching(false);
    }
  }

  useEffect(() => {
    const seed = new URLSearchParams(window.location.search).get('symbol');
    const validSeed = seed && /^[A-Z0-9 .&_-]{1,40}$/.test(seed) ? seed : '';
    if (validSeed) {
      setSymbol(validSeed);
      setResearchSymbol(validSeed);
      setQuery(`Reported news and research for ${validSeed}`);
    }
    if (initialFocus === 'chat') search(validSeed ? `Reported news and research for ${validSeed}` : DEFAULT_QUERY, validSeed);
    refreshKnowledge();
    return () => { researchRequest.current += 1; };
    // Route seeds are read once. Editing either form never submits research.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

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
      setSyncResponse(await syncKnowledge());
      await refreshKnowledge();
      await search();
    } catch (error) { setSyncError(message(error, 'Knowledge sync request failed')); }
    finally { setSyncing(false); }
  }

  function researchTicker(ticker) {
    setResearchSymbol(ticker || '');
    setActivePane('chat');
    requestAnimationFrame(() => questionInput.current?.focus({ preventScroll: false }));
  }

  const items = list(answer?.results ?? answer?.items);
  return <main className={styles.workspace}>
    <PageHeader title="Research lab" meta="Backtests and cited evidence, side by side"
      actions={<nav className={styles.switcher} aria-label="Workspace panes">
        <button type="button" aria-pressed={activePane === 'backtesting'} aria-controls="backtesting-pane" onClick={() => setActivePane('backtesting')}>Backtesting</button>
        <button type="button" aria-pressed={activePane === 'chat'} aria-controls="research-pane" onClick={() => setActivePane('chat')}>Chat & evidence</button>
      </nav>} />
    <div className={styles.panes}>
      <section id="backtesting-pane" className={styles.pane} data-active={activePane === 'backtesting'} aria-label="Backtesting">
        <header className={styles.paneHeading}><h2>Backtesting</h2><span>Historical simulation</span></header>
        <div className={styles.scroll}>
          <form aria-label="Run a backtest" onSubmit={handleRun} className={styles.block}>
            <fieldset disabled={running || opening !== null}>
              <div className={styles.fields}>
                <label>Backtest symbol<input required maxLength={40} value={symbol} onChange={event => setSymbol(event.target.value)} /></label>
                <label>Strategy label<input value={strategy} onChange={event => setStrategy(event.target.value)} /></label>
                <label>Start date<input required type="date" value={startDate} onChange={event => setStartDate(event.target.value)} /></label>
                <label>End date<input required type="date" min={startDate || undefined} value={endDate} onChange={event => setEndDate(event.target.value)} /></label>
              </div>
              <details className={styles.details}>
                <summary>Run configuration</summary>
                <p className={styles.hint}>The strategy label names the saved run. The existing engine uses daily candles; configuration accepts horizon_days and signal_params.</p>
                <label>Configuration (JSON)<textarea rows={3} value={configText} spellCheck={false} onChange={event => setConfigText(event.target.value)} /></label>
              </details>
              <div className={styles.actions}><button className={styles.primary} type="submit">{running ? 'Running…' : 'Run backtest'}</button><button type="button" disabled={!symbol.trim()} onClick={() => researchTicker(symbol.trim())}>Research this symbol</button></div>
            </fieldset>
            <p className={styles.hint}>Inspect sample coverage and costs before interpreting results. This run does not approve a trade.</p>
          </form>
          {runError && <p role="alert" className={styles.error}>{runError}</p>}
          {result && <section className={styles.block} aria-label="Backtest result">
            <div className={styles.row}><h3>{result.title}</h3><span>{result.data.symbol || result.request?.symbol || 'Symbol unavailable'}</span></div>
            <p className={styles.hint}>{result.request ? `${result.request.start_date} → ${result.request.end_date} · ${result.request.config.strategy_name}` : `${result.data.startDate || 'Start unavailable'} → ${result.data.endDate || 'End unavailable'}`}</p>
            <Metrics run={result.data} />
            <p className={styles.hint}>Reported simulation metrics; cost coverage and financial accuracy are not verified here.</p>
            <details className={styles.details}><summary>Full result & trades</summary><pre>{JSON.stringify(result.data, null, 2)}</pre></details>
            <details className={styles.details}><summary>Run settings</summary><pre>{JSON.stringify(result.request || result.data.config || {}, null, 2)}</pre></details>
          </section>}
          <section aria-label="Saved runs" className={styles.block}>
            <div className={styles.row}><h3>Saved runs</h3><button type="button" disabled={historyLoading || running} onClick={loadHistory}>Refresh runs</button></div>
            <label className={styles.limit}>History limit<input type="number" min="1" max="100" value={limit} disabled={running} onChange={event => setLimit(Math.min(100, Math.max(1, Number(event.target.value) || 10)))} /></label>
            {historyLoading && <p role="status" className={styles.hint}>Loading saved runs…</p>}
            {historyError && <p role="alert" className={styles.error}>{historyError}</p>}
            {!historyLoading && !historyError && runs.length === 0 && <p className={styles.hint}>No backtest runs returned yet.</p>}
            {runs.map((run, index) => <article className={styles.savedRun} key={run.id ?? index}>
              <div className={styles.row}><strong>{run.symbol || 'Symbol unavailable'}</strong><span>{run.strategyName || run.strategy || 'Strategy unavailable'}</span></div>
              <small>{run.startDate || 'Start unavailable'} → {run.endDate || 'End unavailable'} · Saved {run.runTime || 'time unavailable'}</small>
              {(run.summary || run.note) && <p>{run.summary || run.note}</p>}
              {(run.metrics || run.winRate != null || run.trades != null || run.profitFactor != null) && <Metrics run={run} />}
              {run.id != null && <button type="button" disabled={opening !== null || running} onClick={() => openRun(run)}>{opening === run.id ? 'Opening…' : `Open run ${run.id}`}</button>}
            </article>)}
          </section>
        </div>
      </section>
      <section id="research-pane" className={styles.pane} data-active={activePane === 'chat'} aria-label="Chat and evidence">
        <header className={styles.paneHeading}><h2>Chat & evidence</h2><span>Grounded research</span></header>
        <div className={styles.scroll}>
          <form aria-label="Ask a question" className={styles.block} onSubmit={event => { event.preventDefault(); search(); }}>
            <label>Research question<textarea ref={questionInput} rows={3} required maxLength={4000} value={query} onChange={event => setQuery(event.target.value)} placeholder="Ask about a symbol, sector or catalyst" /></label>
            <div className={styles.fields}>
              <label>Research symbol<input placeholder="All symbols" maxLength={40} value={researchSymbol} onChange={event => setResearchSymbol(event.target.value)} /></label>
              <label>Source type<input placeholder="All source types" maxLength={80} value={sourceType} onChange={event => setSourceType(event.target.value)} /></label>
            </div>
            <label>Evidence known by (your local timezone)<input type="datetime-local" value={asOf} onChange={event => setAsOf(event.target.value)} /></label>
            <div className={styles.actions}><button type="submit" className={styles.primary} disabled={searching || syncing || !query.trim()}>{searching ? 'Searching…' : 'Ask with evidence'}</button></div>
            <p className={styles.hint}>Questions use indexed evidence and existing read-only tools. Backtest results and previous answers are not sent to chat. A performance answer may describe decision counts, not the run beside it.</p>
            {asOf && <p className={styles.hint}>Historical searches exclude evidence indexed or revised after this cutoff. Only captured historical revisions can be reconstructed.</p>}
          </form>
          {researchError && <p role="alert" className={styles.error}>{researchError}</p>}
          {searching && <p role="status" className={styles.hint}>Checking recorded evidence…</p>}
          {answer && <section className={styles.block} aria-label="Grounded answer">
            <h3>{answer.status?.replaceAll('_', ' ') || 'Status unavailable'} · {answer.intent?.replaceAll('_', ' ') || 'Intent unavailable'}</h3>
            <p className={styles.hint}>Question: {asked?.query}<br />Symbol: {asked?.symbol || 'All'} · Source: {asked?.sourceType || 'All'} · Cutoff: {asked?.asOf || 'Current evidence'}<br />Answered: {answer.answered_at || 'Time unavailable'}</p>
            <p className={styles.answer}>{answer.answer || 'No answer text returned.'}</p>
            {list(answer.facts).map((fact, index) => <div className={styles.fact} key={index}><strong>{fact.label}: </strong>{present(fact.value)}<small>{fact.source || 'Source unavailable'} · {fact.timestamp || 'Source time unavailable'}</small></div>)}
            {list(answer.limitations).map((note, index) => <p className={styles.hint} key={index}>{note}</p>)}
            <Citations citations={answer.citations} />
          </section>}
          <section className={styles.block} aria-label="Source evidence">
            <h3>Source evidence{answer ? ` · ${items.length}` : ''}</h3>
            {!answer && !searching && <p className={styles.hint}>Ask a question to see its supporting sources.</p>}
            {answer && items.length === 0 && !searching && <p className={styles.hint}>{answer.intent === 'research' || !answer.intent ? 'No knowledge returned. Try a broader query or leave source type blank. You can sync knowledge below.' : 'No document citations returned. Review the fact sources and limitations above.'}</p>}
            {items.map((item, index) => <article className={styles.evidence} key={item.id || index}>
              <h4>{item.title || item.symbol || `Result ${index + 1}`}</h4>
              <small>{item.sourceType || item.source_type || 'Unknown source type'} · {item.symbol || 'General'}</small>
              {!item.citations?.length && <p>{item.snippet || item.summary || item.content || 'No snippet provided.'}</p>}
              <Citations citations={item.citations} />
            </article>)}
          </section>
          <section className={styles.block} aria-label="Knowledge status">
            <div className={styles.row}><h3>Knowledge status</h3><button type="button" disabled={metricsLoading || syncing} onClick={refreshKnowledge}>{metricsLoading ? 'Refreshing…' : 'Refresh status'}</button></div>
            {metricsError && <p role="alert" className={styles.error}>{metricsError}</p>}
            {metrics && <p className={styles.hint}>Status: {metrics.offline ? 'Offline' : metrics.locked ? 'Locked' : metrics.status || 'Unknown'} · Indexed documents: {present(metrics.documents?.count)}<br />Latest index activity: {metrics.documents?.latestIndexedAt || 'Unknown'}</p>}
            <p className={styles.hint}>Index counts do not establish market coverage or source freshness. Sync indexes ticker snapshots in the background.</p>
            <button type="button" onClick={requestSync} disabled={syncing || searching}>{syncing ? 'Requesting sync…' : 'Sync knowledge'}</button>
            {syncError && <p role="alert" className={styles.error}>{syncError}</p>}
            {syncResponse && <div role="status"><p className={styles.hint}>Sync request: {syncResponse.status || 'Status unavailable'}. Acceptance does not confirm indexing is complete; refresh status and ask again after indexing.</p><details className={styles.details}><summary>Sync response</summary><pre>{JSON.stringify(syncResponse, null, 2)}</pre></details></div>}
            {metrics && <details className={styles.details}><summary>Index and intake details</summary><pre>{JSON.stringify(metrics, null, 2)}</pre></details>}
          </section>
        </div>
      </section>
    </div>
  </main>;
}
