'use client';
// The Charts page's one chart instance (moved from the old LiveChart): created once the first chart is chosen, updated
// with setData (never recreated), its panes, overlays, price lines and marks painted from the derived chart; the click /
// Ctrl + wheel / pinch zoom and touch pan (lib/chart-interaction), the shared time window and crosshair of a pair
// (lib/chart-time-sync), a drag back past the oldest bar reads older candles, arrow keys step a readout, a level click pins the
// price scale around it. Read-only: nothing here places or changes an order.
import {useCallback, useEffect, useRef, useState} from 'react';
import {fixed} from '@/lib/ui-core/money.js';
import {istDateTimeLong, istTickFormatter} from '@/lib/ist-format';
import {barsInserted, chartInteractionOptions, openingWindow, rangeStartDrawn, setLogicalRange, stepCrosshairIndex, visibleTimeRange, wireChartInteraction, wireTouchPan, zoomChart} from '@/lib/chart-interaction';
import {createLineSeriesAdder} from '@/lib/chart-line-series';
import {loadChartLibrary} from '@/lib/chart-library';
import {TREND_LINE_STYLE, indicatorColor, needsOlder, seriesPoints, trendBreakMarkers} from '@/lib/chart-history';
import {candleColors, chartColor, chartPalette} from '@/lib/chart-palette';
import {inFreeze, istDate, readoutText} from './model';
import {withWhitespace} from './pairing';
import {PRICE_AXIS_PX, RIGHT_OFFSET} from '@/lib/chart-time-sync';
import {candlesToPaint, formingToDraw} from './live-candle';
import {alertMarker, drawnMarkers, paintPriceLines, sessionDividers} from './display';
import {alertWindow} from '@/lib/alert-chart-link';
import {CHART_INDICATORS as INDICATORS, supertrendColor} from './catalogue';

export const PANES = ['rsi14', 'atr14', 'adx14'];
export const VWAP_LINE_STYLE = 2;   // lightweight-charts LineStyle.Dashed
const OVERLAYS = ['ema9', 'ema20', 'ema50', 'ema200', 'supertrend', 'vwap'];
const volumeColor = () => chartColor('lineStrong');
const freezeFill = () => chartColor('info', {alpha: 0.16});
const frozenEdge = () => chartColor('info');

/** The indicator panes' share of the chart height: the price pane 3 : 1 per shown pane; an off pane all but nothing. */
function paneStretch(chart, on, other) {
  try {
    const panes = chart.panes();
    panes[0]?.setStretchFactor(PANES.some(id => on[id] && other) ? 3 : 1);
    PANES.forEach((id, n) => panes[n + 1]?.setStretchFactor(on[id] && other ? 1 : 0.0001));
  } catch { /* panes API absent */ }
}

function focusPriceScale(chart, level) {
  const price = Number(level?.price);
  if (!chart || !Number.isFinite(price) || price <= 0) return false;
  const padding = Math.max(price * 0.015, 0.05);
  try {
    const scale = chart.priceScale('right');
    scale.setAutoScale(false);
    scale.setVisibleRange({from: price - padding, to: price + padding});
    return true;
  } catch { return false; }
}

/** Every marker the candle series draws, in time order: the trade fills, the trend breaks, the session dividers and
 *  (Part 9) the alert link's mark on the candle that holds the alert time. */
export function chartMarkers(d, show, timeframe, replayLink = null) {
  const mark = replayLink ? alertMarker(replayLink, d.closed) : null;
  return [...drawnMarkers(d.markers, show), ...trendBreakMarkers(d.trend, show), ...sessionDividers(d.closed, istDate, show, timeframe),
    ...(mark ? [mark] : [])].sort((x, y) => x.time - y.time);
}

/** The paint signature: a repaint only when what is drawn changes (never on the clock). Pure. */
export function paintSignature({key, alignSig, d, indOn, show, groupsOn}) {
  const trend = (d.trend?.lines || []).map(l => `${l.id}:${l.points.map(p => `${p.time}=${p.value}`).join(',')}`).join(';');
  return [key, alignSig, d.closed.length, d.closed.at(-1)?.time, d.closed.at(-1)?.close, d.zones.length, d.zones.at(-1)?.officialKnown,
    JSON.stringify(indOn), JSON.stringify(show), d.lines.map(l => `${l.title}@${l.price}`).join('|'), d.markers.map(m => m.text).join('|'),
    trend, JSON.stringify(groupsOn)].join('|');
}

export function useChartCanvas({decided, timeSync, d, drawnLive, pairAlign, alignSig, indOn, show, groupsOn, viewKey, timeframe, rangeStart,
  replayLink, onOlder, onError, onVisible}) {
  const containerRef = useRef(null), chartRef = useRef(null), seriesRef = useRef({}), linesRef = useRef([]), markersRef = useRef(null);
  const derivedRef = useRef(null), crossRef = useRef(null), armedRef = useRef(false), olderRef = useRef(onOlder);
  const stretchRef = useRef({on: {}, other: false}), resetRef = useRef(() => {}), pendingFocus = useRef(null);
  const fitKey = useRef(''), owedWindow = useRef(''), drawnBars = useRef(null), replayScrolled = useRef(false), focusPainted = useRef(null);
  const [ready, setReady] = useState(false);
  const [paintedKey, setPaintedKey] = useState('');
  const [readout, setReadout] = useState('');
  const [focusedLevel, setFocusedLevel] = useState(null);
  const visibleTimer = useRef(null), visibleRef = useRef(onVisible);
  visibleRef.current = onVisible;
  derivedRef.current = {...d, timeframe};
  olderRef.current = onOlder;
  stretchRef.current = {on: indOn, other: d.rules.other.ok};

  useEffect(() => {
    if (!decided) return undefined;
    let disposed = false, cleanup = null;
    (async () => {
      let mod;
      try { mod = await loadChartLibrary(); } catch { onError?.('The chart drawing code could not be loaded'); return; }
      const el = containerRef.current;
      if (disposed || !el) return;
      const {createChart, CandlestickSeries, HistogramSeries, LineSeries, createSeriesMarkers} = mod;
      const pal = chartPalette();
      const chart = createChart(el, chartInteractionOptions({
        layout: {background: {color: pal.plot}, textColor: pal.text, fontFamily: pal.font},
        grid: {vertLines: {color: pal.grid}, horzLines: {color: pal.grid}},
        rightPriceScale: {borderColor: pal.grid, minimumWidth: PRICE_AXIS_PX},   // one time, one x on both panes of a pair
        timeScale: {borderColor: pal.grid, timeVisible: true, secondsVisible: false, tickMarkFormatter: istTickFormatter, rightOffset: RIGHT_OFFSET},
        localization: {timeFormatter: t => istDateTimeLong(new Date(Number(t) * 1000), true)},
        crosshair: {mode: 1}, width: el.clientWidth, height: el.clientHeight,
      }));
      chartRef.current = chart;
      if (pendingFocus.current && focusPriceScale(chart, pendingFocus.current)) pendingFocus.current = null;
      const unwire = wireChartInteraction(chart, el, {reset: () => resetRef.current()});
      const unTouch = wireTouchPan(chart, el);
      const s = {};
      s.candle = chart.addSeries(CandlestickSeries, candleColors(pal), 0);
      s.freeze = chart.addSeries(HistogramSeries, {priceScaleId: 'freeze', color: freezeFill(), lastValueVisible: false, priceLineVisible: false}, 0);
      chart.priceScale('freeze').applyOptions({visible: false, scaleMargins: {top: 0, bottom: 0}});
      s.volume = chart.addSeries(HistogramSeries, {priceFormat: {type: 'volume'}, priceScaleId: 'volume', lastValueVisible: false, priceLineVisible: false, color: volumeColor()}, 0);
      chart.priceScale('volume').applyOptions({scaleMargins: {top: 0.8, bottom: 0}});
      const line = createLineSeriesAdder(chart, LineSeries);
      OVERLAYS.forEach(id => { s[id] = line(indicatorColor(INDICATORS.find(i => i.id === id)), id === 'supertrend' ? 2 : 1, 0, id === 'vwap' ? {lineStyle: VWAP_LINE_STYLE} : {}); });
      ['bb_upper', 'bb_mid', 'bb_lower'].forEach(k => { s[k] = line(chartColor('faint'), 1, 0, k === 'bb_mid' ? {lineStyle: 2} : {}); });
      Object.entries(TREND_LINE_STYLE).forEach(([id, st]) => { s[id] = line(chartColor(st.tone), st.lineWidth, 0, {lineStyle: st.lineStyle}); });
      s.volavg = chart.addSeries(LineSeries, {color: chartColor('muted'), lineWidth: 1, priceScaleId: 'volume', priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false}, 0);
      PANES.forEach((id, n) => { s[id] = line(indicatorColor(INDICATORS.find(i => i.id === id)), 1, n + 1, {lastValueVisible: true}); });
      paneStretch(chart, stretchRef.current.on, stretchRef.current.other);
      seriesRef.current = s;
      const unsync = timeSync.add(chart, {leader: true, element: el, series: s.candle});   // the pair's one window and crosshair
      markersRef.current = createSeriesMarkers ? createSeriesMarkers(s.candle, []) : null;
      chart.timeScale().subscribeVisibleLogicalRangeChange(logical => {
        // panning re-derives the levels of the range in view (a quarter second after it stops)
        const r = visibleTimeRange(chart);   // T-3570: null (never a throw) while the time scale has no bar yet
        clearTimeout(visibleTimer.current);
        visibleTimer.current = setTimeout(() => visibleRef.current?.(r ? {from: Number(r.from), to: Number(r.to)} : null), 250);
        if (armedRef.current && needsOlder(logical, {})) olderRef.current?.();
      });
      const arm = () => { armedRef.current = true; };
      const armDrag = e => { if (e.buttons) armedRef.current = true; };
      const onKey = e => {   // arrows step a crosshair one candle at a time, read out aloud
        const dd = derivedRef.current;
        const closed = dd?.closed || [];
        const idx = stepCrosshairIndex(crossRef.current, e.key, closed.length);
        if (e.key === 'Escape') { crossRef.current = null; try { chart.clearCrosshairPosition(); } catch { /* old API */ } return; }
        if (idx === null || e.shiftKey || e.ctrlKey || e.metaKey) return;
        e.preventDefault(); e.stopPropagation();
        crossRef.current = idx;
        const c = closed[idx];
        try { chart.setCrosshairPosition(c.close, c.time, s.candle); } catch { /* old API */ }
        setReadout(readoutText(c, dd.timeframe, {index: dd.indexSeries}));
      };
      ['mousedown', 'wheel', 'touchstart'].forEach(n => el.addEventListener(n, arm, {passive: true}));
      el.addEventListener('mousemove', armDrag);
      el.addEventListener('keydown', onKey);
      const ro = new ResizeObserver(() => chart.applyOptions({width: el.clientWidth, height: el.clientHeight}));
      ro.observe(el);
      setReady(true);
      cleanup = () => {
        ['mousedown', 'wheel', 'touchstart'].forEach(n => el.removeEventListener(n, arm)); el.removeEventListener('mousemove', armDrag); el.removeEventListener('keydown', onKey);
        ro.disconnect(); unwire(); unTouch(); unsync(); chart.remove(); chartRef.current = null; seriesRef.current = {}; linesRef.current = []; markersRef.current = null;
      };
      if (disposed) cleanup();
    })();
    return () => { disposed = true; clearTimeout(visibleTimer.current); cleanup?.(); };
  }, [decided]); // eslint-disable-line react-hooks/exhaustive-deps

  // a new chart: no drag-back armed, no readout, the scale back on auto (a pinned level never outlives its chart)
  useEffect(() => {
    armedRef.current = false; crossRef.current = null; pendingFocus.current = null; replayScrolled.current = false;
    setReadout(''); setFocusedLevel(null);
    try { chartRef.current?.priceScale('right').setAutoScale(true); } catch { /* not created yet: it starts on auto-scale */ }
    timeSync.reset();
  }, [viewKey, timeSync]);

  const sig = paintSignature({key: viewKey, alignSig, d, indOn, show, groupsOn});
  useEffect(() => {
    const s = seriesRef.current, chart = chartRef.current;
    if (!s.candle || !chart) return;
    const edge = frozenEdge();
    const frozenStyle = c => (inFreeze(c, d.zones) ? {color: 'rgba(0,0,0,0)', borderColor: edge, wickColor: edge} : {});
    const bars = withWhitespace(candlesToPaint(d.closed, drawnLive), pairAlign);
    s.candle.setData(bars.map(c => (c.whitespace ? {time: c.time}
      : {time: c.time, open: c.open, high: c.high, low: c.low, close: c.close, ...frozenStyle(c)})));
    s.freeze.setData(d.closed.filter(c => inFreeze(c, d.zones)).map(c => ({time: c.time, value: 1})));
    const ind = d.indicators, other = d.rules.other.ok, on = indOn;
    const put = (id, values, visible) => s[id]?.setData(visible && values ? seriesPoints(d.closed, values) : []);
    ['ema9', 'ema20', 'ema50', 'ema200'].forEach(id => put(id, ind[id], on[id] && other));
    put('vwap', ind.vwap, on.vwap && d.rules.vwap.ok && other);
    s.supertrend?.setData(on.supertrend && other && ind.supertrend   // one line coloured by side, never a signal
      ? d.closed.flatMap((c, i) => (ind.supertrend[i] === null ? [] : [{time: c.time, value: ind.supertrend[i], color: supertrendColor(ind.supertrend_dir[i])}]))
      : []);
    ['bb_upper', 'bb_mid', 'bb_lower'].forEach(id => put(id, ind[id], on.bb && other));
    const vol = on.volume && d.rules.volume.ok;
    put('volavg', ind.vol_sma20, vol && other);
    s.volume.setData(vol ? d.closed.filter(c => Number(c.volume) > 0).map(c => ({time: c.time, value: Number(c.volume), color: volumeColor()})) : []);
    PANES.forEach(id => put(id, ind[id], on[id] && other));
    paneStretch(chart, on, other);
    for (const id of Object.keys(TREND_LINE_STYLE)) s[id]?.setData((d.trend?.lines || []).find(l => l.id === id)?.points || []);
    linesRef.current = paintPriceLines(s.candle, linesRef.current, d.lines, show, d.closed.at(-1)?.close);
    markersRef.current?.setMarkers(chartMarkers(d, show, timeframe, replayLink));
    if (d.closed.length && paintedKey !== viewKey) requestAnimationFrame(() => requestAnimationFrame(() => setPaintedKey(viewKey)));
    // T-3886: a new view opens on its range's window (1D: today's session), as Fit does; the earlier context stays to the
    // left. A pair's shared bar times arrive after that paint and put bars between the drawn ones: the SAME window opens
    // again on them (it was a fit of every loaded candle: six sessions on 1D) until the trader moves the chart
    // T-4257 (owner 20 Nov: "charts load far behind"): a range whose first candle is still forming is OWED its window; the newest
    // drawn session opens meanwhile (never every loaded candle) and the range's own window opens once its first bar is drawn
    const first = fitKey.current !== viewKey, times = bars.map(c => c.time), idle = !armedRef.current;
    if (d.closed.length && (first || (idle && (owedWindow.current === viewKey || (pairAlign && barsInserted(drawnBars.current, times)))))) {
      resetRef.current(!first); fitKey.current = viewKey; owedWindow.current = rangeStartDrawn(times, rangeStart) ? '' : viewKey;
    }
    drawnBars.current = {count: times.length, last: times.at(-1)};
    if (replayLink && !replayScrolled.current && d.closed.length && d.closed[0].time <= replayLink.at && d.closed.at(-1).time >= replayLink.at) {
      replayScrolled.current = true;
      try { chart.timeScale().setVisibleRange(alertWindow(replayLink.at, timeframe)); } catch { /* outside the data */ }
    }
    // a pinned level is applied once (its click, or the first paint after it); a new closed candle never snaps a price
    // scale the trader has moved since back onto it (owner 12 Nov: 'chart keeps getting recentered when new candle is loaded')
    if (focusedLevel && focusPainted.current !== focusedLevel && focusPriceScale(chart, focusedLevel)) focusPainted.current = focusedLevel;
  }, [sig, ready]); // eslint-disable-line react-hooks/exhaustive-deps

  // live ticks move the forming candle only; indicators and levels stay on closed candles
  useEffect(() => {
    const candle = formingToDraw(d.closed, drawnLive);
    const series = seriesRef.current.candle;
    if (!series || !candle) return;
    try { series.update({time: candle.time, open: candle.open, high: candle.high, low: candle.low, close: candle.close}); }
    catch { /* an out-of-order tick: the next read repaints the series */ }
  }, [drawnLive, sig]); // eslint-disable-line react-hooks/exhaustive-deps

  const focusLevel = useCallback(level => {
    const price = Number(level?.price);
    if (!Number.isFinite(price) || price <= 0) return;
    pendingFocus.current = level;
    const focused = {price, label: `${level.title} at ${fixed(price)}`};
    setFocusedLevel(focused);
    if (focusPriceScale(chartRef.current, level)) { pendingFocus.current = null; focusPainted.current = focused; }
  }, []);
  // Fit and R: the opening view of this range, on auto-scale (`windowOnly`: the time window alone, for a pair's bars arriving)
  resetRef.current = (windowOnly = false) => {
    const chart = chartRef.current;
    if (!chart) return;
    if (!windowOnly) {
      armedRef.current = false; pendingFocus.current = null;
      setFocusedLevel(null);
      try { chart.priceScale('right').setAutoScale(true); } catch { /* not laid out yet */ }
    }
    const win = openingWindow((seriesRef.current.candle?.data() || []).map(b => b.time), rangeStart, RIGHT_OFFSET);
    if (!setLogicalRange(chart, win)) chart.timeScale().fitContent();
  };
  const onZoom = useCallback(direction => {
    if (direction === 'fit') { resetRef.current(); return; }
    armedRef.current = true;   // zooming out past the loaded bars reads older candles, as a drag does
    zoomChart(chartRef.current, direction);
  }, []);
  return {containerRef, ready, painted: paintedKey === viewKey, readout, focusedLevel, focusLevel, onZoom};
}
