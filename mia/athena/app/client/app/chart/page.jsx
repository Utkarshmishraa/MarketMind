'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import styles from './chart.module.css';
import PageHeader from '@/components/ui/PageHeader';
import IconButton from '@/components/ui/IconButton';

const ORCHESTRATOR_URL =
  process.env.NEXT_PUBLIC_ORCHESTRATOR_URL ||
  (typeof window === 'undefined'
    ? 'http://127.0.0.1:8001'
    : `${window.location.protocol}//${window.location.hostname}:8001`);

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

const DAYS_FOR_INTERVAL = {
  minute: 1,
  '3minute': 1,
  '5minute': 2,
  '15minute': 5,
  '30minute': 7,
  '60minute': 10,
  day: 60,
};

export default function LiveChartPage() {
  const chartContainerRef = useRef(null);
  const chartRef = useRef(null);
  const candleSeriesRef = useRef(null);
  const volumeSeriesRef = useRef(null);
  const ema20Ref = useRef(null);
  const ema50Ref = useRef(null);
  const requestRef = useRef(null);
  const [ready, setReady] = useState(false);

  const [symbol, setSymbol] = useState('NIFTY');
  const [interval, setTimeframe] = useState('5minute');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [meta, setMeta] = useState(null);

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

    const chart = createChart(chartContainerRef.current, {
      layout: { background: { color: bg }, textColor: text },
      grid: { vertLines: { color: grid }, horzLines: { color: grid } },
      rightPriceScale: { borderColor: grid },
      timeScale: { borderColor: grid, timeVisible: true, secondsVisible: false },
      localization: { timeFormatter: time => new Date(Number(time) * 1000).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' }) },
      crosshair: { mode: 1 },
      width: chartContainerRef.current.clientWidth,
      height: Math.max(180, chartContainerRef.current.clientHeight),
    });

    chartRef.current = chart;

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
      color: isDark ? '#30363d' : '#d1d5da',
    });
    chart.priceScale('volume').applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
    volumeSeriesRef.current = volumeSeries;

    const ema20 = chart.addSeries(LineSeries, { color: '#f39c12', lineWidth: 1, title: 'EMA20' });
    const ema50 = chart.addSeries(LineSeries, { color: '#3498db', lineWidth: 1, title: 'EMA50' });
    ema20Ref.current = ema20;
    ema50Ref.current = ema50;

    const ro = new ResizeObserver(() => {
      if (chartContainerRef.current) {
        chart.applyOptions({ width: chartContainerRef.current.clientWidth, height: Math.max(180, chartContainerRef.current.clientHeight) });
      }
    });
    ro.observe(chartContainerRef.current);
    setReady(true);
    return () => {
      ro.disconnect();
      chart.remove();
      if (chartRef.current === chart) {
        chartRef.current = null;
        candleSeriesRef.current = null;
        volumeSeriesRef.current = null;
        ema20Ref.current = null;
        ema50Ref.current = null;
      }
    };
  }, []);

  const fetchData = useCallback(async () => {
    if (!candleSeriesRef.current) return;
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    setLoading(true);
    setError('');
    setMeta(null);
    [candleSeriesRef, volumeSeriesRef, ema20Ref, ema50Ref].forEach(ref => ref.current?.setData([]));
    try {
      // Weekends and exchange holidays leave short windows empty: widen until the last session is included.
      let data = null;
      let res = null;
      for (const days of [DAYS_FOR_INTERVAL[interval] || 2, (DAYS_FOR_INTERVAL[interval] || 2) * 3 + 4]) {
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
      ema20Ref.current?.setData(data.indicators?.ema20 || []);
      ema50Ref.current?.setData(data.indicators?.ema50 || []);
      chartRef.current?.timeScale().fitContent();
      const lastCandle = data.candles.at(-1);
      setMeta({ symbol: data.symbol, interval: data.interval, count: data.candles.length,
        to: typeof lastCandle.time === 'number' ? new Date(lastCandle.time * 1000).toISOString() : lastCandle.time });
    } catch (e) {
      if (!controller.signal.aborted) setError(`Failed to load chart data: ${e.message}`);
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, [symbol, interval]);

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

      {error && <div className={styles.error} role="alert">{error}</div>}

      {meta && (
        <p className={styles.meta}>
          {meta.symbol} · {meta.interval} · {meta.count} candles ·
          as of {new Date(meta.to).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })} IST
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
