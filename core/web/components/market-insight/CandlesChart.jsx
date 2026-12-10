'use client';
import { useEffect, useRef } from 'react';
import s from './MarketInsight.module.css';
import { istTickFormatter } from '@/lib/ist-format';
import { candleColors, chartPalette } from '@/lib/chart-palette';
import { PRICE_AXIS_PX, RIGHT_OFFSET } from '@/lib/chart-time-sync';
import { loadChartLibrary } from '@/lib/chart-library';   // T-2103: the one loader (only the parts MIA draws with)
import { setLogicalRange, wireChartInteraction } from '@/lib/chart-interaction';   // T-3265: click / Ctrl + wheel zoom, as the main chart
import { shortTitle } from '@/components/chart/display';

// Candlestick chart for the index and option chart tabs (the original used TradingView Lightweight Charts too). The
// library is loaded in the browser only. One chart per contract key; the data is replaced on each poll and the first
// load fits the content, later loads keep the user's scroll / zoom.
// T-853: optional `overlays` ([{id, color, points: [{time, value}]}], line series on the price pane) and `lines`
// ([{price, title, color, lineWidth, lineStyle}], price lines), so a second chart can show indicators and levels too.
// T-3219: an overlay's optional `lineWidth` / `lineStyle` (the trend lines' dashed look on the underlying pane).
// T-3129: optional `markers` (the library's series markers, in time order), and an overlay's `scale` puts it on another price
// scale (the volume pane's 'vol').
/** T-1124: only bars with a time and four finite prices (lightweight-charts throws 'Value is null' on a missing one). Pure. */
// T-1510: an explicit whitespace bar ({time, whitespace: true}, pairing.withWhitespace) passes as a time without prices,
// so the two charts of a pair carry the same bar times and their candles stand under each other.
export function drawableCandles(candles) {
  return (Array.isArray(candles) ? candles : []).filter(c => c && c.time !== null && c.time !== undefined && (c.whitespace === true
    || ['open', 'high', 'low', 'close'].every(k => c[k] !== null && c[k] !== undefined && Number.isFinite(Number(c[k])))));
}
const barData = c => (c.whitespace ? { time: c.time } : { time: c.time, open: c.open, high: c.high, low: c.low, close: c.close });

/** T-1121: true when `next` equals `prev` except for the last bar (same bar updated, or one new bar appended). Pure. */
export function liveOnlyChange(prev, next) {
  if (!Array.isArray(prev) || !Array.isArray(next) || !prev.length || !next.length) return false;
  if (next.length !== prev.length && next.length !== prev.length + 1) return false;
  const stable = Math.min(prev.length, next.length) - (next.length === prev.length ? 1 : 0);
  if (stable < 1) return false;
  const a = prev[stable - 1], b = next[stable - 1];
  // T-1510: whitespace bars (a pair's shared bar times) carry no prices, so two lists can match at one bar and still
  // differ everywhere else (all-whitespace before the candles arrive): a changed whitespace count is a full repaint
  const gaps = list => list.reduce((n, c) => n + (c.whitespace ? 1 : 0), 0);
  if (gaps(prev) !== gaps(next)) return false;
  return a.time === b.time && a.close === b.close && a.high === b.high && a.low === b.low && Boolean(a.whitespace) === Boolean(b.whitespace);
}

/** T-4311 (live 10 Dec: 'DAY L 25,832.65' and 'ORL 25,832.65' side by side on the underlying pane): one axis tag per
 *  price. Lines at the same price (to the paisa) keep one tag that names them all; the others are drawn untagged. */
export function oneTagPerPrice(lines) {
  const key = l => Number(l.price).toFixed(2);
  const names = new Map();
  lines.forEach(l => names.set(key(l), [...(names.get(key(l)) || []), l.title || '']));
  const seen = new Set();
  return lines.map(l => {
    if (seen.has(key(l))) return {...l, title: '', tagged: false};
    seen.add(key(l));
    const others = [...new Set(names.get(key(l)).slice(1).map(shortTitle))].filter(n => n && n !== shortTitle(l.title));
    return {...l, title: [...others, l.title || ''].filter(Boolean).join(' · '), tagged: true};
  });
}

export default function CandlesChart({ candles, contractKey, height = 380, volume = false, label, overlays = null, lines = null, timeSync = null, markers = null }) {
  const box = useRef(null);
  const chart = useRef(null);
  const series = useRef({});
  const fitted = useRef(false);
  const libRef = useRef(null);
  const priceLines = useRef([]);
  const markerSet = useRef(null);
  const applyRef = useRef(() => {});

  useEffect(() => {
    let disposed = false;
    let ro, unsync = null, unwire = null;
    (async () => {
      const el = box.current;
      if (!el) return;
      const mod = await loadChartLibrary().catch(() => null);
      if (!mod || disposed) return;
      const pal = chartPalette();   // T-1070: house colours (up blue, down orange), per theme
      const c = mod.createChart(el, {
        width: el.clientWidth, height: typeof height === 'number' ? height : el.clientHeight,
        layout: { background: { type: 'solid', color: 'transparent' }, textColor: pal.text, fontSize: pal.fontPx, fontFamily: pal.font },
        grid: { vertLines: { color: pal.grid }, horzLines: { color: pal.grid } },
        // T-1510: a chart of a pair takes the pair's price-axis width, right offset and the library's minimum bar spacing,
        // so it can show the same window as the other chart with each time at the same x
        timeScale: { timeVisible: true, secondsVisible: false, rightOffset: timeSync ? RIGHT_OFFSET : 5, barSpacing: 8, minBarSpacing: timeSync ? 0.5 : 3, tickMarkFormatter: istTickFormatter },
        ...(timeSync ? { rightPriceScale: { minimumWidth: PRICE_AXIS_PX } } : {}),
        localization: { timeFormatter: t => istTickFormatter(t, 3) },
        handleScroll: { mouseWheel: false, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
        handleScale: { mouseWheel: false, pinch: true, axisPressedMouseMove: true },
      });
      chart.current = c;
      libRef.current = mod;
      series.current.candle = c.addSeries(mod.CandlestickSeries, candleColors(pal));
      markerSet.current = mod.createSeriesMarkers(series.current.candle, []);
      if (volume) {
        series.current.volume = c.addSeries(mod.HistogramSeries, { priceFormat: { type: 'volume' }, priceScaleId: 'vol', color: pal.neutral });
        c.priceScale('vol').applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
      }
      fitted.current = false;
      // T-1146: a pair of charts shares one time window; T-1510: and one crosshair
      if (timeSync) unsync = timeSync.add(c, { element: el, series: series.current.candle });
      // T-3265 (owner 8 Nov: 'only the option chart zooms, not the underlying'): the same click-to-focus, Ctrl + wheel,
      // +/- keys and Esc as the main chart (lib/chart-interaction), so the underlying pane of a pair zooms too
      unwire = wireChartInteraction(c, el);
      ro = new ResizeObserver(() => c.applyOptions({ width: el.clientWidth,
        height: typeof height === 'number' ? height : el.clientHeight }));
      ro.observe(el);
      // T-1510 root cause (quick view: the contract drew whitespace only until the next refetch): the chart is created
      // after an async import; props that changed meanwhile were lost because this closure's apply() saw the first
      // render's candles. The latest render's apply() paints.
      applyRef.current();
    })();
    return () => {
      disposed = true;
      if (ro) ro.disconnect();
      if (unsync) unsync();
      if (unwire) unwire();
      if (chart.current) { try { chart.current.remove(); } catch { /* already gone */ } }
      chart.current = null; series.current = {}; priceLines.current = []; markerSet.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [contractKey, height, volume, timeSync]);

  const appliedRef = useRef(null);
  function apply() {
    // T-1124 (owner 19 Oct console: lightweight-charts 'Error: Value is null' in Candlestick): a bar without all four prices
    // (a forming or empty bar) reached the series and broke the chart; only complete bars are drawn
    const list = drawableCandles(candles);
    if (!series.current.candle) return;
    // T-1121: a live tick changes only the last (forming) bar. Then update that bar alone instead of re-setting every series
    // and re-creating the price lines on each tick (the Charts tab churned ~250 MB per 30 s and grew to 14.9 GB in a day).
    const prev = appliedRef.current;
    if (prev && prev.overlays === overlays && prev.lines === lines && prev.markers === markers && list.length && liveOnlyChange(prev.list, list)) {
      const c = list.at(-1);
      try { series.current.candle.update(barData(c)); appliedRef.current = { list, overlays, lines, markers }; return; }
      catch { /* out of order: fall through to a full repaint */ }
    }
    appliedRef.current = { list, overlays, lines, markers };
    series.current.candle.setData(list.map(barData));
    markerSet.current?.setMarkers(markers || []);
    if (series.current.volume) series.current.volume.setData(list.filter(c => !c.whitespace && typeof c.volume === 'number' && Number.isFinite(c.volume)).map(c => ({ time: c.time, value: c.volume })));
    const mod = libRef.current;
    const want = new Map((overlays || []).map(o => [`ov:${o.id}`, o]));
    for (const key of Object.keys(series.current).filter(k => k.startsWith('ov:'))) {
      if (!want.has(key)) { series.current[key].setData([]); }
    }
    for (const [key, o] of want) {
      if (!series.current[key] && mod) series.current[key] = chart.current.addSeries(mod.LineSeries, { color: o.color, lineWidth: o.lineWidth || 1, ...(o.lineStyle !== undefined ? { lineStyle: o.lineStyle } : {}), priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, ...(o.scale ? { priceScaleId: o.scale } : {}) });
      series.current[key]?.setData(o.points || []);
    }
    priceLines.current.forEach(h => { try { series.current.candle.removePriceLine(h); } catch { /* already gone */ } });
    priceLines.current = oneTagPerPrice(lines || []).map(l => series.current.candle.createPriceLine({ price: l.price, color: l.color, lineWidth: l.lineWidth || 1,
      lineStyle: l.lineStyle ?? 2, axisLabelVisible: l.tagged, title: l.title }));
    if (!fitted.current && list.length) {
      const w = timeSync?.current?.();
      // outside this chart's candles (or no window yet): it fits its own
      if (!setLogicalRange(chart.current, w)) chart.current.timeScale().fitContent();
      fitted.current = true;
    }
    timeSync?.reapply?.(chart.current);
  }

  applyRef.current = apply;
  useEffect(() => { apply(); });   // every render with new candles (a tick-only change updates the last bar alone)

  return <div ref={box} className={s.chartBox} style={{ height, ...(typeof height !== 'number' ? {flex: '1 1 0', minHeight: 0} : {}) }} role="img" aria-label={label || 'Candlestick chart'} />;
}

/** Candles sorted by time with duplicate times dropped (the chart library rejects both). */
export function cleanCandles(list) {
  const seen = new Set();
  // T-1124: finite numbers only (NaN / Infinity are 'number' too and the chart rejects them like null)
  return (list || []).filter(c => c && Number.isFinite(c.time) && [c.open, c.high, c.low, c.close].every(v => Number.isFinite(v))
    && !seen.has(c.time) && seen.add(c.time)).sort((a, b) => a.time - b.time);
}
