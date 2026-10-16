'use client';
import { useEffect, useRef } from 'react';
import s from './MarketInsight.module.css';
import { istTickFormatter } from '@/lib/chartIndicators';

// Candlestick chart for the index and option chart tabs (the original used TradingView Lightweight Charts too). The
// library is loaded in the browser only. One chart per contract key; the data is replaced on each poll and the first
// load fits the content, later loads keep the user's scroll / zoom.
// T-853: optional `overlays` ([{id, color, points: [{time, value}]}], line series on the price pane) and `lines`
// ([{price, title, color, lineWidth, lineStyle}], price lines), so a second chart can show indicators and levels too.
export default function CandlesChart({ candles, contractKey, height = 380, volume = false, label, overlays = null, lines = null }) {
  const box = useRef(null);
  const chart = useRef(null);
  const series = useRef({});
  const fitted = useRef(false);
  const libRef = useRef(null);
  const priceLines = useRef([]);

  useEffect(() => {
    let disposed = false;
    let ro;
    (async () => {
      const el = box.current;
      if (!el) return;
      const mod = await import('lightweight-charts').catch(() => null);
      if (!mod || disposed) return;
      const c = mod.createChart(el, {
        width: el.clientWidth, height,
        layout: { background: { type: 'solid', color: 'transparent' }, textColor: '#a4ae9d', fontSize: 11 },
        grid: { vertLines: { color: 'rgba(255,255,255,0.04)' }, horzLines: { color: 'rgba(255,255,255,0.04)' } },
        timeScale: { timeVisible: true, secondsVisible: false, rightOffset: 5, barSpacing: 8, minBarSpacing: 3, tickMarkFormatter: istTickFormatter },
        localization: { timeFormatter: t => istTickFormatter(t, 3) },
        handleScroll: { mouseWheel: false, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
        handleScale: { mouseWheel: false, pinch: true, axisPressedMouseMove: true },
      });
      chart.current = c;
      libRef.current = mod;
      series.current.candle = c.addSeries(mod.CandlestickSeries, { upColor: '#c6f277', downColor: '#f18074', borderUpColor: '#c6f277',
        borderDownColor: '#f18074', wickUpColor: '#c6f277', wickDownColor: '#f18074' });
      if (volume) {
        series.current.volume = c.addSeries(mod.HistogramSeries, { priceFormat: { type: 'volume' }, priceScaleId: 'vol', color: 'rgba(164,174,157,0.4)' });
        c.priceScale('vol').applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
      }
      fitted.current = false;
      ro = new ResizeObserver(() => c.applyOptions({ width: el.clientWidth }));
      ro.observe(el);
      apply();
    })();
    return () => {
      disposed = true;
      if (ro) ro.disconnect();
      if (chart.current) { try { chart.current.remove(); } catch { /* already gone */ } }
      chart.current = null; series.current = {}; priceLines.current = [];
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [contractKey, height, volume]);

  function apply() {
    const list = Array.isArray(candles) ? candles : [];
    if (!series.current.candle) return;
    series.current.candle.setData(list.map(({ time, open, high, low, close }) => ({ time, open, high, low, close })));
    if (series.current.volume) series.current.volume.setData(list.filter(c => typeof c.volume === 'number').map(c => ({ time: c.time, value: c.volume })));
    const mod = libRef.current;
    const want = new Map((overlays || []).map(o => [`ov:${o.id}`, o]));
    for (const key of Object.keys(series.current).filter(k => k.startsWith('ov:'))) {
      if (!want.has(key)) { series.current[key].setData([]); }
    }
    for (const [key, o] of want) {
      if (!series.current[key] && mod) series.current[key] = chart.current.addSeries(mod.LineSeries, { color: o.color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
      series.current[key]?.setData(o.points || []);
    }
    priceLines.current.forEach(h => { try { series.current.candle.removePriceLine(h); } catch { /* already gone */ } });
    priceLines.current = (lines || []).map(l => series.current.candle.createPriceLine({ price: l.price, color: l.color, lineWidth: l.lineWidth || 1,
      lineStyle: l.lineStyle ?? 2, axisLabelVisible: true, title: l.title || '' }));
    if (!fitted.current && list.length) { chart.current.timeScale().fitContent(); fitted.current = true; }
  }

  useEffect(() => { apply(); });   // every render with new candles

  return <div ref={box} className={s.chartBox} style={{ height }} role="img" aria-label={label || 'Candlestick chart'} />;
}

/** "HH:MM" on an IST trade date -> epoch seconds; null when unparseable. */
export function istEpoch(day, hhmm) {
  if (!day || !/^\d{2}:\d{2}$/.test(hhmm || '')) return null;
  const t = Date.parse(`${day}T${hhmm}:00+05:30`);
  return Number.isNaN(t) ? null : Math.floor(t / 1000);
}

/** Candles sorted by time with duplicate times dropped (the chart library rejects both). */
export function cleanCandles(list) {
  const seen = new Set();
  return (list || []).filter(c => c && typeof c.time === 'number' && [c.open, c.high, c.low, c.close].every(v => typeof v === 'number')
    && !seen.has(c.time) && seen.add(c.time)).sort((a, b) => a.time - b.time);
}
