'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import styles from './chart.module.css';
import PageHeader from '@/components/ui/PageHeader';
import IconButton from '@/components/ui/IconButton';
import { OVERLAYS, DEFAULT_ON, overlayData, istTickFormatter } from '@/lib/chartIndicators';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {istDateTimeLong} from '@/lib/ist-format';
import {chartWindows} from '@/lib/chart-window';
import {chartInteractionOptions, wireChartInteraction} from '@/lib/chart-interaction';

const ORCHESTRATOR_URL = orchestratorBaseUrl();   // T-129: same-origin proxy in the browser

const SYMBOLS = [
  { id: 'NIFTY', label: 'NIFTY 50' },
  { id: 'BANKNIFTY', label: 'Bank NIFTY' },
  { id: 'FINNIFTY', label: 'Fin NIFTY' },
];

const INTERVALS = [
  { id: 'minute', label: '1m' },
  { id: '3minute', label: '3m' },
  { id: '5minute', label: '5m' },
  { id: '15minute', label: '15m' },
  { id: '30minute', label: '30m' },
  { id: '60minute', label: '1h' },
  { id: 'day', label: '1D' },
];


export default function LiveChartPage() {
  const chartContainerRef = useRef(null);
  const chartRef = useRef(null);
  const candleSeriesRef = useRef(null);
  const volumeSeriesRef = useRef(null);
  const overlayRefs = useRef({});         // overlay id -> line series (T-174)
  const candlesRef = useRef([]);
  const loadedKeyRef = useRef('');
  const requestRef = useRef(null);
  const [ready, setReady] = useState(false);

  const [symbol, setSymbol] = useState('NIFTY');
  const [interval, setTimeframe] = useState('5minute');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [meta, setMeta] = useState(null);
  // Overlay on/off per viewer; a display preference only, kept in this browser (no market or account data).
  const [overlaysOn, setOverlaysOn] = useState(DEFAULT_ON);
  const prefsLoaded = useRef(false);
  useEffect(() => {   // after mount, so the server-rendered page and the first client render agree
    try { setOverlaysOn({ ...DEFAULT_ON, ...JSON.parse(window.localStorage.getItem('mia.chart.overlays') || '{}') }); }
    catch { /* defaults */ }
    prefsLoaded.current = true;
  }, []);

  const initChart = useCallback(async (isDisposed) => {
    if (!chartContainerRef.current || isDisposed()) return;
    // Destroy existing chart
    if (chartRef.current) {
      chartRef.current.remove();
      chartRef.current = null;
    }

    let createChart, CandlestickSeries, HistogramSeries, LineSeries;
    try {
      const mod = await import('lightweight-charts');
      createChart = mod.createChart;
      ({ CandlestickSeries, HistogramSeries, LineSeries } = mod);
    } catch {
      setError('lightweight-charts not available');
      return;
    }

    if (!chartContainerRef.current || isDisposed()) return;
    const isDark = true;
    const bg = isDark ? '#0d1117' : '#ffffff';
    const text = isDark ? '#c9d1d9' : '#24292f';
    const grid = isDark ? '#21262d' : '#e1e4e8';

    const chart = createChart(chartContainerRef.current, chartInteractionOptions({
      layout: { background: { color: bg }, textColor: text },
      grid: { vertLines: { color: grid }, horzLines: { color: grid } },
      rightPriceScale: { borderColor: grid },
      timeScale: { borderColor: grid, timeVisible: true, secondsVisible: false, tickMarkFormatter: istTickFormatter },
      localization: { timeFormatter: time => istDateTimeLong(new Date(Number(time) * 1000), true) },
      crosshair: { mode: 1 },
      width: chartContainerRef.current.clientWidth,
      height: Math.max(180, chartContainerRef.current.clientHeight),
    }));

    chartRef.current = chart;
    const unwire = wireChartInteraction(chart, chartContainerRef.current);   // A-13 / FT-16: plain wheel scrolls the page

    const candleSeries = chart.addSeries(CandlestickSeries, {
      upColor: '#2ecc71',
      downColor: '#e74c3c',
      borderUpColor: '#2ecc71',
      borderDownColor: '#e74c3c',
      wickUpColor: '#2ecc71',
      wickDownColor: '#e74c3c',
    });
    candleSeriesRef.current = candleSeries;

    const volumeSeries = chart.addSeries(HistogramSeries, {
      priceFormat: { type: 'volume' },
      priceScaleId: 'volume',
      lastValueVisible: false, priceLineVisible: false,   // F7-14: index volume is 0; no red "0" tag on the axis
      color: isDark ? '#30363d' : '#d1d5da',
    });
    chart.priceScale('volume').applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
    volumeSeriesRef.current = volumeSeries;

    overlayRefs.current = Object.fromEntries(OVERLAYS.map(o => [o.id, chart.addSeries(LineSeries, {
      color: o.color, lineWidth: o.kind === 'supertrend' ? 2 : 1, title: o.label,
      priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
    })]));

    const ro = new ResizeObserver(() => {
      if (chartContainerRef.current) {
        chart.applyOptions({ width: chartContainerRef.current.clientWidth, height: Math.max(180, chartContainerRef.current.clientHeight) });
      }
    });
    ro.observe(chartContainerRef.current);
    setReady(true);
    return () => {
      ro.disconnect();
      unwire();
      chart.remove();
      if (chartRef.current === chart) {
        chartRef.current = null;
        candleSeriesRef.current = null;
        volumeSeriesRef.current = null;
        overlayRefs.current = {};
      }
    };
  }, []);

  // Toggling an indicator must only redraw that line, never refetch the candles (that cleared and redrew
  // the whole chart — the flicker). The current toggles are read through a ref, so fetchData stays stable.
  const overlaysOnRef = useRef(overlaysOn);
  overlaysOnRef.current = overlaysOn;
  const drawOverlays = useCallback((candles) => {
    const on = overlaysOnRef.current;
    OVERLAYS.forEach(o => {
      const series = overlayRefs.current[o.id];
      if (!series) return;
      series.applyOptions({ visible: !!on[o.id] });
      series.setData(on[o.id] ? overlayData(o, candles) : []);
    });
  }, []);

  useEffect(() => {
    if (prefsLoaded.current) {
      try { window.localStorage.setItem('mia.chart.overlays', JSON.stringify(overlaysOn)); } catch { /* preference only */ }
    }
    if (candlesRef.current.length) drawOverlays(candlesRef.current);
  }, [overlaysOn, drawOverlays]);

  const fetchData = useCallback(async () => {
    if (!candleSeriesRef.current) return;
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    setLoading(true);
    setError('');
    // Clear only when the symbol/interval changes; the 60 s refresh replaces data in place (no blink).
    const key = `${symbol}|${interval}`;
    if (loadedKeyRef.current !== key) {
      setMeta(null);
      [candleSeriesRef, volumeSeriesRef].forEach(ref => ref.current?.setData([]));
      Object.values(overlayRefs.current).forEach(series => series.setData([]));
    }
    try {
      // Weekends and exchange holidays leave short windows empty: widen until the last session is included.
      let data = null;
      let res = null;
      for (const days of chartWindows(interval)) {
        res = await fetch(
          `${ORCHESTRATOR_URL}/api/orchestrator/chart-data?symbol=${symbol}&interval=${interval}&days=${days}`,
          { cache: 'no-store', signal: controller.signal }
        );
        const jsonResponse = res.headers.get('content-type')?.includes('application/json');
        if (!jsonResponse) throw new Error(`Chart service returned HTTP ${res.status}. Please retry after checking service health.`);
        data = await res.json();
        if (controller.signal.aborted) return;
        if (!res.ok || (Array.isArray(data.candles) && data.candles.length)) break;
      }
      if (!res.ok) {
        setError(typeof data.detail === 'string' ? data.detail : `Chart unavailable (HTTP ${res.status})`);
        return;
      }
      if (!Array.isArray(data.candles) || !data.candles.length) {
        setError('No candles in this window (market closed or holiday). If this persists on a market day, reconnect Zerodha in Settings.');
        return;
      }
      candleSeriesRef.current.setData(data.candles);
      volumeSeriesRef.current?.setData(
        data.candles.filter(c => Number.isFinite(c.volume)).map(c => ({ time: c.time, value: c.volume, color: c.close >= c.open ? '#2ecc7140' : '#e74c3c40' }))
      );
      candlesRef.current = data.candles;
      drawOverlays(data.candles);
      if (loadedKeyRef.current !== key) chartRef.current?.timeScale().fitContent();   // keep the user's zoom on refresh
      loadedKeyRef.current = key;
      const lastCandle = data.candles.at(-1);
      setMeta({ symbol: data.symbol, interval: data.interval, count: data.candles.length,
        to: typeof lastCandle.time === 'number' ? new Date(lastCandle.time * 1000).toISOString() : lastCandle.time });
    } catch (e) {
      if (!controller.signal.aborted) setError(`Failed to load chart data: ${e.message}`);
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, [symbol, interval, drawOverlays]);

  // Init chart once
  useEffect(() => {
    let cleanup;
    let disposed = false;
    initChart(() => disposed).then(fn => { if (disposed) fn?.(); else cleanup = fn; }).catch(() => { if (!disposed) setError('Chart renderer could not initialise.'); });
    return () => { disposed = true; requestRef.current?.abort(); cleanup?.(); };
  }, [initChart]);

  // Fetch on symbol/interval change (after chart is ready)
  useEffect(() => {
    if (!ready) return;
    fetchData();
    return () => requestRef.current?.abort();
  }, [fetchData, ready]);

  // Auto-refresh every 60s
  useEffect(() => {
    const timer = window.setInterval(() => { if (!document.hidden) fetchData(); }, 60_000);
    return () => window.clearInterval(timer);
  }, [fetchData]);

  return (
    <main className={styles.page}>
      <PageHeader
        title="Live chart"
        purpose="Look at the price candles of one stock and its indicators. This is for study, not a buy or sell signal."
        meta="Kite candles · research only, not a trading recommendation"
        actions={<IconButton icon="refresh" label={loading ? 'Loading…' : 'Refresh chart'} busy={loading} onClick={fetchData} />}
      />

      <div className={styles.controls}>
        <fieldset className={styles.fieldset}>
          <legend>Symbol</legend>
          {SYMBOLS.map(s => (
            <button
              key={s.id}
              className={`${styles.pill} ${symbol === s.id ? styles.active : ''}`}
              onClick={() => setSymbol(s.id)}
            >
              {s.label}
            </button>
          ))}
        </fieldset>
        <fieldset className={styles.fieldset}>
          <legend>Interval</legend>
          {INTERVALS.map(i => (
            <button
              key={i.id}
              className={`${styles.pill} ${interval === i.id ? styles.active : ''}`}
              onClick={() => setTimeframe(i.id)}
            >
              {i.label}
            </button>
          ))}
        </fieldset>
      </div>

      <fieldset className={styles.fieldset}>
        <legend>Indicators</legend>
        {OVERLAYS.map(o => (
          <button
            key={o.id}
            type="button"
            aria-pressed={!!overlaysOn[o.id]}
            title={`${o.label}: ${overlaysOn[o.id] ? 'shown — click to hide' : 'hidden — click to show'}. Display only; it does not change any signal.`}
            className={`${styles.pill} ${overlaysOn[o.id] ? styles.active : ''}`}
            style={{ borderColor: o.color }}
            onClick={() => setOverlaysOn(prev => ({ ...prev, [o.id]: !prev[o.id] }))}
          >
            {o.label}
          </button>
        ))}
        <button
          type="button"
          className={styles.pill}
          title="Hide every indicator (display only)"
          onClick={() => setOverlaysOn(Object.fromEntries(OVERLAYS.map(o => [o.id, false])))}
        >
          All off
        </button>
      </fieldset>

      {error && <div className={styles.error} role="alert">{error}</div>}

      {meta && (
        <p className={styles.meta}>
          {meta.symbol} · {meta.interval} · {meta.count} candles ·
          as of {istDateTimeLong(meta.to)} IST
        </p>
      )}

      <div ref={chartContainerRef} className={styles.chartContainer} />

      <p className={styles.disclaimer}>
        This chart is for research and monitoring only. Candles are fetched from
        Zerodha Kite via the Orchestrator. Check the candle timestamp before using
        the chart; historical candles are not a live trade approval.
      </p>
    </main>
  );
}
