'use client';

import { createChart, createSeriesMarkers, CandlestickSeries, LineSeries, HistogramSeries } from 'lightweight-charts';
import { chartInteractionOptions, wireChartInteraction } from '@/lib/chart-interaction';
import { useEffect, useRef, useState } from 'react';
import { candleColors, chartPalette } from '@/lib/chart-palette';

export default function CandleChart({ candles = [], signals = [], srLevels = [], height = 390 }) {
  const priceRef = useRef(null);
  const chartRef = useRef(null);

  const [showEMA9, setShowEMA9] = useState(true);
  const [showEMA21, setShowEMA21] = useState(true);
  const [showEMA50, setShowEMA50] = useState(true);
  const [showEMA200, setShowEMA200] = useState(false);
  const [showBB, setShowBB] = useState(false);
  const [showST, setShowST] = useState(false);

  useEffect(() => {
    const container = priceRef.current;
    if (!container || !candles.length) return;

    const pal = chartPalette();   // T-1070: house colours (up blue, down orange), per theme
    const chart = createChart(container, chartInteractionOptions({
      width: container.clientWidth,
      height,
      layout: {
        background: { type: 'solid', color: pal.plot },
        textColor: pal.text,
        fontFamily: "'IBM Plex Mono', monospace",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: pal.grid, style: 2 },
        horzLines: { color: pal.grid, style: 2 },
      },
      crosshair: {
        mode: 1,
        vertLine: { color: pal.cross, width: 1 },
        horzLine: { color: pal.cross, width: 1 },
      },
      rightPriceScale: { borderColor: pal.grid, scaleMargins: { top: 0.08, bottom: 0.22 } },
      timeScale: { borderColor: pal.grid, timeVisible: true, barSpacing: 8, minBarSpacing: 3 },
    }));
    chartRef.current = chart;
    const unwire = wireChartInteraction(chart, container);   // A-13: plain wheel scrolls the page

    // ── Candlestick ────────────────────────────────────────────────────
    const candleSeries = chart.addSeries(CandlestickSeries, {
      ...candleColors(pal),
      priceFormat: { type: 'price', precision: 2, minMove: 0.01 },
    });
    candleSeries.setData(candles.map(c => ({ time: c.date, open: c.open, high: c.high, low: c.low, close: c.close })));

    // ── Buy/Sell markers ───────────────────────────────────────────────
    if (signals.length > 0) {
      const valid = candles.map(c => c.date);
      const markers = signals
        .filter(s => valid.includes(s.date))
        .map(s => ({
          time: s.date,
          position: s.signal === 'BUY' ? 'belowBar' : 'aboveBar',
          color: s.signal === 'BUY' ? pal.up : pal.down,
          shape: s.signal === 'BUY' ? 'arrowUp' : 'arrowDown',
          text: s.signal === 'BUY' ? 'B' : 'S',
          size: 1,
        }))
        .sort((a, b) => a.time.localeCompare(b.time));
      createSeriesMarkers(candleSeries, markers);
    }

    // ── Volume histogram (lower pane) ──────────────────────────────────
    const volSeries = chart.addSeries(HistogramSeries, {
      priceFormat: { type: 'volume' },
      priceScaleId: 'vol',
    });
    chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    volSeries.setData(candles.map(c => ({
      time: c.date,
      value: c.volume,
      color: c.close >= c.open ? pal.upSoft : pal.downSoft,
    })));

    // ── Helper: add a line series ─────────────────────────────────────
    const addLine = (key, color, lw = 1) => {
      const s = chart.addSeries(LineSeries, {
        color, lineWidth: lw,
        priceLineVisible: false, lastValueVisible: true,
        crosshairMarkerVisible: false, lineType: 0,
        priceFormat: { type: 'price', precision: 2 },
      });
      s.setData(candles.filter(c => c[key] != null).map(c => ({ time: c.date, value: c[key] })));
      return s;
    };

    if (showEMA9)   addLine('ema9',   '#ffd700', 1);
    if (showEMA21)  addLine('ema21',  '#c9b3ff', 1);
    if (showEMA50)  addLine('ema50',  '#00bcd4', 1.5);
    if (showEMA200) addLine('ema200', '#e040fb', 1.5);

    if (showBB) {
      addLine('bbUpper', 'rgba(84,209,138,0.75)', 1);
      addLine('bbMid',   'rgba(84,209,138,0.40)', 1);
      addLine('bbLower', 'rgba(84,209,138,0.75)', 1);
    }

    if (showST) {
      const stSeries = chart.addSeries(LineSeries, {
        color: pal.text, lineWidth: 2,
        priceLineVisible: false, lastValueVisible: false,
        crosshairMarkerVisible: false, lineStyle: 2,
      });
      const stData = candles
        .filter(c => c.stLine != null && c.stTrend != null)
        .map(c => ({
          time: c.date,
          value: c.stLine,
          color: c.stTrend === 1 ? pal.up : pal.down,
        }));
      stSeries.setData(stData);
    }

    // ── SR levels as price lines ───────────────────────────────────────
    srLevels.slice(0, 6).forEach(lv => {
      candleSeries.createPriceLine({
        price: lv.price,
        color: lv.type === 'support' ? pal.upSoft : pal.downSoft,
        lineWidth: 1,
        lineStyle: 2,
        axisLabelVisible: true,
        title: lv.type === 'support' ? 'S' : 'R',
      });
    });

    // ── Resize ─────────────────────────────────────────────────────────
    const ro = new ResizeObserver(() => {
      if (container && chartRef.current) {
        chartRef.current.applyOptions({ width: container.clientWidth });
      }
    });
    ro.observe(container);
    chart.timeScale().fitContent();

    return () => {
      ro.disconnect();
      unwire();
      chart.remove();
      chartRef.current = null;
    };
  }, [candles, signals, srLevels, showEMA9, showEMA21, showEMA50, showEMA200, showBB, showST, height]);

  const OVERLAYS = [
    { label: 'EMA 9',   state: showEMA9,   set: setShowEMA9,   color: '#ffd700' },
    { label: 'EMA 21',  state: showEMA21,  set: setShowEMA21,  color: '#c9b3ff' },
    { label: 'EMA 50',  state: showEMA50,  set: setShowEMA50,  color: '#00bcd4' },
    { label: 'EMA 200', state: showEMA200, set: setShowEMA200, color: '#e040fb' },
    { label: 'BB Bands',state: showBB,     set: setShowBB,     color: '#54d18a' },
    { label: 'Supertrend',state: showST,   set: setShowST,     color: 'var(--up)' },
  ];

  return (
    <div className="candle-chart-wrap">
      <div className="chart-overlay-bar">
        {OVERLAYS.map(o => (
          <button
            key={o.label}
            className={`overlay-btn${o.state ? ' on' : ''}`}
            onClick={() => o.set(!o.state)}
            style={{ borderColor: o.color, color: o.state ? o.color : undefined }}
          >
            {o.label}
          </button>
        ))}
      </div>
      <div ref={priceRef} style={{ width: '100%', borderRadius: '0 0 10px 10px', overflow: 'hidden' }} />
    </div>
  );
}
