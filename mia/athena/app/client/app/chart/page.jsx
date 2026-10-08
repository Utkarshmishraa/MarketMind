'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import styles from './chart.module.css';
import PageHeader from '@/components/ui/PageHeader';
import IconButton from '@/components/ui/IconButton';
import { istTickFormatter } from '@/lib/chartIndicators';
import { athenaBaseUrl, orchestratorBaseUrl } from '@/lib/backend-transport';
import { istDateTimeLong } from '@/lib/ist-format';
import ChartSwitch from '@/components/chart-v2/ChartSwitch';
import { chartInteractionOptions, wireChartInteraction } from '@/lib/chart-interaction';
import {
  RANGES, TIMEFRAMES, allowedTimeframes, timeframeForRange, serverInterval, aggregateWeeks, mergeCandles, needsOlder,
  PAGE_DAYS, LEVEL_GROUPS, LEVEL_GROUPS_DEFAULT, INDICATORS, INDICATORS_DEFAULT, buildLevelLines, seriesPoints,
} from '@/lib/chart-history';

const ATHENA_URL = athenaBaseUrl();               // T-129: same-origin proxy in the browser
const ORCHESTRATOR_URL = orchestratorBaseUrl();   // ideas come through the same-origin relay

const SYMBOLS = [
  { id: 'NIFTY', label: 'NIFTY 50' },
  { id: 'BANKNIFTY', label: 'Bank NIFTY' },
  { id: 'FINNIFTY', label: 'Fin NIFTY' },
];
const PANES = ['rsi14', 'atr14', 'adx14'];
const LEGEND_STYLE = ['solid', 'dotted', 'dashed', 'dashed', 'dotted'];

function loadPref(key, fallback) {
  try { return { ...fallback, ...JSON.parse(window.localStorage.getItem(key) || '{}') }; } catch { return fallback; }
}

// T-398: the current Live chart stays the default; ?chart=v2 (or the remembered choice, localStorage mia.chart) mounts
// Live chart v2, ?chart=v1 returns here. The current page below is unchanged.
export default function LiveChartPage({ searchParams }) {
  return <ChartSwitch query={searchParams?.chart ?? null} renderV1={() => <LiveChartV1 />} />;
}

function LiveChartV1() {
  const containerRef = useRef(null);
  const chartRef = useRef(null);
  const seriesRef = useRef({});          // candle / volume / indicator series by id
  const linesRef = useRef([]);           // active price lines
  const candlesRef = useRef([]);         // displayed candles (weekly when 1W)
  const dataRef = useRef(null);          // last server payload (indicators, levels)
  const requestRef = useRef(null);
  const loadingMoreRef = useRef(false);
  const exhaustedRef = useRef(false);
  const keyRef = useRef('');
  const visibleRef = useRef(null);
  const loadOlderRef = useRef(() => {});
  const armedRef = useRef(false);        // scroll-back fires only after the user pans/zooms, never on the initial fit
  const [ready, setReady] = useState(false);

  const [symbol, setSymbol] = useState('NIFTY');
  const [custom, setCustom] = useState('');
  const [range, setRange] = useState('1D');
  const [timeframe, setTimeframe] = useState('5minute');
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState('');
  const [note, setNote] = useState('');
  const [meta, setMeta] = useState(null);
  const [ideas, setIdeas] = useState([]);
  const [groupsOn, setGroupsOn] = useState(LEVEL_GROUPS_DEFAULT);
  const [indOn, setIndOn] = useState(INDICATORS_DEFAULT);
  const [lines, setLines] = useState([]);    // legend: the labelled levels currently drawn
  const [vwapNote, setVwapNote] = useState('');
  const prefsLoaded = useRef(false);
  const groupsRef = useRef(groupsOn); groupsRef.current = groupsOn;
  const indRef = useRef(indOn); indRef.current = indOn;
  const ideasRef = useRef(ideas); ideasRef.current = ideas;
  const symbolRef = useRef(symbol); symbolRef.current = symbol;
  const timeframeRef = useRef(timeframe); timeframeRef.current = timeframe;

  useEffect(() => {   // after mount so server and client first render agree; display preferences only
    setGroupsOn(loadPref('mia.chart.levelGroups', LEVEL_GROUPS_DEFAULT));
    setIndOn(loadPref('mia.chart.indicators2', INDICATORS_DEFAULT));
    prefsLoaded.current = true;
  }, []);
  useEffect(() => {
    if (!prefsLoaded.current) return;
    try {
      window.localStorage.setItem('mia.chart.levelGroups', JSON.stringify(groupsOn));
      window.localStorage.setItem('mia.chart.indicators2', JSON.stringify(indOn));
    } catch { /* preference only */ }
  }, [groupsOn, indOn]);

  const initChart = useCallback(async (isDisposed) => {
    if (!containerRef.current || isDisposed()) return;
    chartRef.current?.remove(); chartRef.current = null;
    let mod;
    try { mod = await import('lightweight-charts'); } catch { setError('lightweight-charts not available'); return; }
    if (!containerRef.current || isDisposed()) return;
    const { createChart, CandlestickSeries, HistogramSeries, LineSeries } = mod;
    const text = '#c9d1d9', grid = '#21262d';
    const chart = createChart(containerRef.current, chartInteractionOptions({
      layout: { background: { color: '#0d1117' }, textColor: text },
      grid: { vertLines: { color: grid }, horzLines: { color: grid } },
      rightPriceScale: { borderColor: grid },
      timeScale: { borderColor: grid, timeVisible: true, secondsVisible: false, tickMarkFormatter: istTickFormatter, rightOffset: 4 },
      localization: { timeFormatter: time => istDateTimeLong(new Date(Number(time) * 1000), true) },
      crosshair: { mode: 1 },
      width: containerRef.current.clientWidth,
      height: Math.max(260, containerRef.current.clientHeight),
    }));
    chartRef.current = chart;
    const unwire = wireChartInteraction(chart, containerRef.current);   // plain wheel scrolls the page, Ctrl+wheel zooms
    const s = {};
    s.candle = chart.addSeries(CandlestickSeries, { upColor: '#2ecc71', downColor: '#e74c3c', borderUpColor: '#2ecc71', borderDownColor: '#e74c3c', wickUpColor: '#2ecc71', wickDownColor: '#e74c3c' }, 0);
    s.volume = chart.addSeries(HistogramSeries, { priceFormat: { type: 'volume' }, priceScaleId: 'volume', lastValueVisible: false, priceLineVisible: false, color: '#30363d' }, 0);
    chart.priceScale('volume').applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
    const line = (color, width = 1, pane = 0, extra = {}) => chart.addSeries(LineSeries, { color, lineWidth: width, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, ...extra }, pane);
    INDICATORS.filter(i => i.kind === 'overlay' && !['volume', 'bb'].includes(i.id)).forEach(i => { s[i.id] = line(i.color); });
    s.vwap.applyOptions({ lineWidth: 2 });
    ['bb_upper', 'bb_mid', 'bb_lower'].forEach(k => { s[k] = line('#64748b', 1, 0, k === 'bb_mid' ? { lineStyle: 2 } : {}); });
    s.volavg = chart.addSeries(LineSeries, { color: '#eab308', lineWidth: 1, priceScaleId: 'volume', priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }, 0);
    PANES.forEach((id, n) => {
      const ind = INDICATORS.find(i => i.id === id);
      s[id] = line(ind.color, 1, n + 1, { title: ind.label, lastValueVisible: true });
    });
    seriesRef.current = s;
    chart.timeScale().subscribeVisibleLogicalRangeChange(logical => {
      const r = chart.timeScale().getVisibleRange();
      visibleRef.current = r ? { from: Number(r.from), to: Number(r.to) } : null;
      if (armedRef.current && candlesRef.current.length && needsOlder(logical, { loading: loadingMoreRef.current, exhausted: exhaustedRef.current })) loadOlderRef.current();
    });
    const arm = () => { armedRef.current = true; };
    const armDrag = e => { if (e.buttons) armedRef.current = true; };
    const el = containerRef.current;
    ['mousedown', 'wheel', 'touchstart', 'keydown'].forEach(n => el.addEventListener(n, arm, { passive: true }));
    el.addEventListener('mousemove', armDrag);
    const ro = new ResizeObserver(() => { if (containerRef.current) chart.applyOptions({ width: containerRef.current.clientWidth, height: Math.max(260, containerRef.current.clientHeight) }); });
    ro.observe(containerRef.current);
    setReady(true);
    return () => { ['mousedown', 'wheel', 'touchstart', 'keydown'].forEach(n => el.removeEventListener(n, arm)); el.removeEventListener('mousemove', armDrag); ro.disconnect(); unwire(); chart.remove(); if (chartRef.current === chart) { chartRef.current = null; seriesRef.current = {}; linesRef.current = []; } };
  }, []);

  const drawLevels = useCallback(() => {
    const candle = seriesRef.current.candle;
    if (!candle) return;
    linesRef.current.forEach(l => { try { candle.removePriceLine(l); } catch { /* already gone */ } });
    linesRef.current = [];
    const all = buildLevelLines(dataRef.current?.levels, { candles: candlesRef.current, visible: visibleRef.current, ideas: ideasRef.current, symbol: symbolRef.current });
    const shown = all.filter(l => groupsRef.current[l.group]);
    shown.forEach(l => linesRef.current.push(candle.createPriceLine({
      price: l.price, color: l.color, lineWidth: l.lineWidth, lineStyle: l.lineStyle, axisLabelVisible: true, title: l.title,
    })));
    setLines(shown);
  }, []);

  const drawIndicators = useCallback(() => {
    const s = seriesRef.current, c = candlesRef.current, ind = dataRef.current?.indicators || {}, on = indRef.current;
    if (!s.candle) return;
    const weekly = timeframeRef.current === 'week';
    const put = (id, values, show) => s[id]?.setData(show && !weekly && values ? seriesPoints(c, values) : []);
    ['ema9', 'ema20', 'ema50', 'ema200'].forEach(id => put(id, ind[id], on[id]));
    put('vwap', ind.vwap, on.vwap);
    put('bb_upper', ind.bb_upper, on.bb); put('bb_mid', ind.bb_mid, on.bb); put('bb_lower', ind.bb_lower, on.bb);
    put('volavg', ind.vol_sma20, on.volume);
    PANES.forEach(id => put(id, ind[id], on[id]));
    s.volume.setData(on.volume ? c.filter(x => Number.isFinite(x.volume) && x.volume > 0).map(x => ({ time: x.time, value: x.volume, color: x.close >= x.open ? '#2ecc7140' : '#e74c3c40' })) : []);
    try {   // an unused pane collapses to nothing; a used one gets a fixed share under the price pane
      const panes = chartRef.current?.panes() || [];
      panes[0]?.setStretchFactor(PANES.filter(id => on[id] && !weekly).length ? 3 : 1);
      PANES.forEach((id, n) => panes[n + 1]?.setStretchFactor(on[id] && !weekly ? 1 : 0.0001));
    } catch { /* panes API absent */ }
    setVwapNote(ind.vwap_note || '');
  }, []);

  useEffect(() => { drawLevels(); }, [groupsOn, ideas, drawLevels]);
  useEffect(() => { drawIndicators(); }, [indOn, drawIndicators]);

  const apply = useCallback((payload, { fit }) => {
    dataRef.current = payload;
    const weekly = timeframeRef.current === 'week';
    const shown = weekly ? aggregateWeeks(payload.candles) : payload.candles;
    candlesRef.current = shown;
    const keep = fit ? null : chartRef.current?.timeScale().getVisibleRange();
    seriesRef.current.candle.setData(shown);
    drawIndicators();
    if (fit) chartRef.current?.timeScale().fitContent();
    else if (keep) { try { chartRef.current.timeScale().setVisibleRange(keep); } catch { /* range gone */ } }
    const r = chartRef.current?.timeScale().getVisibleRange();
    visibleRef.current = r ? { from: Number(r.from), to: Number(r.to) } : null;
    drawLevels();
    const last = shown.at(-1);
    setMeta({ symbol: payload.symbol, interval: timeframeRef.current, count: shown.length, source: payload.source, from: shown[0]?.time, to: last?.time });
  }, [drawIndicators, drawLevels]);

  const get = useCallback(async (params, signal) => {
    const res = await fetch(`${ATHENA_URL}/zerodha/candles/history?${new URLSearchParams(params)}`, { cache: 'no-store', signal });
    const json = res.headers.get('content-type')?.includes('application/json');
    if (!json) throw new Error(`Chart service returned HTTP ${res.status}. Please retry after checking service health.`);
    const body = await res.json();
    if (!res.ok) throw new Error(typeof body.detail === 'string' ? body.detail : `Chart unavailable (HTTP ${res.status})`);
    return body;
  }, []);

  // Fetch the selected range; shows a loading state, never blocks the chart. The 60 s refresh keeps the user's view.
  const fetchData = useCallback(async () => {
    if (!seriesRef.current.candle) return;
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    setLoading(true); setError(''); setNote('');
    const key = `${symbol}|${range}|${timeframe}`;
    const fresh = keyRef.current !== key;
    if (fresh) { armedRef.current = false; setMeta(null); exhaustedRef.current = false; seriesRef.current.candle.setData([]); candlesRef.current = []; dataRef.current = null; }
    try {
      // After scroll-back the loaded span is longer than the range: refresh the whole loaded span.
      const loadedDays = !fresh && candlesRef.current.length ? Math.min(7305, Math.ceil((Date.now() / 1000 - candlesRef.current[0].time) / 86400) + 1) : null;
      const params = { symbol, interval: serverInterval(timeframe), range: loadedDays || timeframe === 'week' ? 'MAX' : range };
      if (loadedDays) params.days = String(loadedDays);
      const payload = await get(params, controller.signal);
      if (controller.signal.aborted) return;
      if (!payload.candles?.length) { setError('No candles in this window (market closed or holiday). If this persists on a market day, reconnect Zerodha in Settings.'); return; }
      if (payload.partial && payload.error) setNote(payload.error);
      apply(payload, { fit: fresh });
      keyRef.current = key;
    } catch (e) {
      if (!controller.signal.aborted) setError(`Failed to load chart data: ${e.message}`);
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, [symbol, range, timeframe, apply, get]);

  // Infinite scroll-back: fetch the page before the oldest candle (the server pages Kite and caches it), then reload
  // the whole loaded span so every indicator and level is computed once, server-side, over continuous data.
  const loadOlder = useCallback(async () => {
    if (loadingMoreRef.current || exhaustedRef.current || !candlesRef.current.length) return;
    loadingMoreRef.current = true; setLoadingMore(true);
    const tf = timeframeRef.current, sym = symbolRef.current;
    try {
      const oldest = candlesRef.current[0].time;
      const page = await get({ symbol: sym, interval: serverInterval(tf), range: 'MAX', before: String(oldest), days: String(PAGE_DAYS[tf] || 30) });
      if (symbolRef.current !== sym || timeframeRef.current !== tf) return;   // the user moved on
      if (!page.candles?.length) { exhaustedRef.current = true; setNote('Reached the oldest candles Kite has for this symbol.'); return; }
      const span = Math.min(7305, Math.ceil((Date.now() / 1000 - page.candles[0].time) / 86400) + 1);
      const full = await get({ symbol: sym, interval: serverInterval(tf), range: 'MAX', days: String(span) });
      if (symbolRef.current !== sym || timeframeRef.current !== tf) return;
      apply({ ...full, candles: mergeCandles(page.candles, full.candles) }, { fit: false });
    } catch (e) {
      setNote(`Could not load older candles: ${e.message}`);
    } finally { loadingMoreRef.current = false; setLoadingMore(false); }
  }, [apply, get]);
  loadOlderRef.current = loadOlder;

  useEffect(() => {
    let cleanup, disposed = false;
    initChart(() => disposed).then(fn => { if (disposed) fn?.(); else cleanup = fn; }).catch(() => { if (!disposed) setError('Chart renderer could not initialise.'); });
    return () => { disposed = true; requestRef.current?.abort(); cleanup?.(); };
  }, [initChart]);

  useEffect(() => { if (ready) fetchData(); return () => requestRef.current?.abort(); }, [fetchData, ready]);
  useEffect(() => {
    const timer = window.setInterval(() => { if (!document.hidden && !loadingMoreRef.current) fetchData(); }, 60_000);
    return () => window.clearInterval(timer);
  }, [fetchData]);

  // Idea / pick levels for this symbol (read-only, same-origin relay to the Orchestrator; ignored when unavailable).
  useEffect(() => {
    let off = false;
    const load = () => fetch(`${ORCHESTRATOR_URL}/api/orchestrator/ideas?mode=live&limit=300`, { cache: 'no-store' })
      .then(r => (r.ok ? r.json() : null)).then(b => { if (!off && b) setIdeas(Array.isArray(b) ? b : (b.ideas || b.items || [])); }).catch(() => {});
    load();
    const t = window.setInterval(load, 120_000);
    return () => { off = true; window.clearInterval(t); };
  }, []);

  const pickRange = id => { setTimeframe(timeframeForRange(id, timeframe)); setRange(id); };
  const allowed = allowedTimeframes(range);
  const submitCustom = e => { e.preventDefault(); const s = custom.trim().toUpperCase(); if (s) setSymbol(s); };
  const weekly = timeframe === 'week';

  return (
    <main className={styles.page}>
      <PageHeader
        title="Live chart"
        purpose="Look at the price candles of one stock and its indicators. This is for study, not a buy or sell signal."
        meta="Kite candles · research only, not a trading recommendation"
        actions={<IconButton icon="refresh" label={loading ? 'Loading…' : 'Refresh chart'} busy={loading} onClick={() => fetchData()} />}
      />

      <div className={styles.controls}>
        <fieldset className={styles.fieldset}>
          <legend>Symbol</legend>
          {SYMBOLS.map(s => (
            <button key={s.id} className={`${styles.pill} ${symbol === s.id ? styles.active : ''}`} onClick={() => setSymbol(s.id)}>{s.label}</button>
          ))}
          <form onSubmit={submitCustom} className={styles.symbolForm}>
            <input aria-label="Stock symbol" placeholder="Stock, e.g. RELIANCE" value={custom} maxLength={20} onChange={e => setCustom(e.target.value)} className={styles.symbolInput} />
            <button type="submit" className={styles.pill}>Go</button>
          </form>
        </fieldset>
        <fieldset className={styles.fieldset}>
          <legend>Range</legend>
          {RANGES.map(r => (
            <button key={r.id} aria-pressed={range === r.id} className={`${styles.pill} ${range === r.id ? styles.active : ''}`} onClick={() => pickRange(r.id)}>{r.label}</button>
          ))}
        </fieldset>
        <fieldset className={styles.fieldset}>
          <legend>Timeframe</legend>
          {TIMEFRAMES.map(t => {
            const ok = allowed.includes(t.id);
            return (
              <button key={t.id} disabled={!ok} aria-pressed={timeframe === t.id}
                title={ok ? '' : `${t.label} candles are not offered for ${range} (Kite limits intraday history)`}
                className={`${styles.pill} ${timeframe === t.id ? styles.active : ''}`} onClick={() => setTimeframe(t.id)}>{t.label}</button>
            );
          })}
        </fieldset>
      </div>

      <div className={styles.controls}>
        <fieldset className={styles.fieldset}>
          <legend>Indicators</legend>
          {INDICATORS.map(o => (
            <button key={o.id} type="button" aria-pressed={!!indOn[o.id]} disabled={weekly && o.id !== 'volume'}
              title={`${o.label}: ${indOn[o.id] ? 'shown — click to hide' : 'hidden — click to show'}. Display only; it does not change any signal.`}
              className={`${styles.pill} ${indOn[o.id] ? styles.active : ''}`} style={{ borderColor: o.color }}
              onClick={() => setIndOn(prev => ({ ...prev, [o.id]: !prev[o.id] }))}>{o.label}</button>
          ))}
          <button type="button" className={styles.pill} onClick={() => setIndOn(Object.fromEntries(INDICATORS.map(i => [i.id, false])))}>All off</button>
        </fieldset>
        <fieldset className={styles.fieldset}>
          <legend>Levels</legend>
          {LEVEL_GROUPS.map(g => (
            <button key={g.id} type="button" aria-pressed={!!groupsOn[g.id]} title={g.label}
              className={`${styles.pill} ${groupsOn[g.id] ? styles.active : ''}`}
              onClick={() => setGroupsOn(prev => ({ ...prev, [g.id]: !prev[g.id] }))}>{g.label.split(' (')[0]}</button>
          ))}
        </fieldset>
      </div>

      {error && <div className={styles.error} role="alert">{error}</div>}
      {note && !error && <div className={styles.note} role="status">{note}</div>}
      {vwapNote && indOn.vwap && <p className={styles.meta}>{vwapNote}</p>}
      {weekly && <p className={styles.meta}>Weekly candles are built from daily candles; indicator lines are shown on the 1D timeframe.</p>}

      {meta && (
        <p className={styles.meta}>
          {meta.symbol} · {meta.interval} · {meta.count} candles · {meta.from ? `${istDateTimeLong(new Date(meta.from * 1000), true)} to ` : ''}
          {meta.to ? `${istDateTimeLong(new Date(meta.to * 1000), true)} IST` : ''}
          {loading ? ' · loading…' : ''}{loadingMore ? ' · loading older candles…' : ''} · drag right to see older candles
        </p>
      )}

      <div ref={containerRef} className={styles.chartContainer} aria-busy={loading || loadingMore}
        style={{ minHeight: 460 + 130 * (weekly ? 0 : PANES.filter(id => indOn[id]).length) }}>
        {loading && !meta && <div className={styles.loading}>Loading candles…</div>}
      </div>

      <div className={styles.legend} aria-label="Level legend">
        {lines.length === 0 && <span className={styles.meta}>No levels shown. Switch a level group on above.</span>}
        {lines.map(l => (
          <span key={l.id} className={styles.legendItem}>
            <i className={styles.swatch} style={{ borderTopColor: l.color, borderTopStyle: LEGEND_STYLE[l.lineStyle] || 'solid', borderTopWidth: l.lineWidth + 1 }} />
            {l.title}
          </span>
        ))}
      </div>

      <p className={styles.disclaimer}>
        This chart is for research and monitoring only. Candles are fetched from Zerodha Kite through Athena and cached.
        Check the candle timestamp before using the chart; levels and indicators are display aids, and historical candles
        are not a live trade approval. Idea levels are the Orchestrator&apos;s, shown for reference only.
      </p>
    </main>
  );
}
