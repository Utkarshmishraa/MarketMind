'use client';
// T-398 Live chart: chart-first. Symbol rail (My trades, Ideas, Indices, any stock), toolbar
// (symbol, Premium/Underlying, range, timeframe), one chart instance updated with setData (never recreated), context
// panel (indicators, levels, on this symbol). Read-only: no order code, nothing here is a buy or sell signal.
import {fixed} from '@/lib/ui-core/money.js';   // T-2507: the one price format (was chart/model.js fmtPrice)
import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { serverBaseUrl } from '@/lib/backend-transport';
import { getJson } from '@/lib/get-json';
import { QUERY_KEYS, useDataset, useDeskView } from '@/hooks/query-core';
import { deskMonitorOf } from '@/components/alerts-global/monitor-paths';
import { subscribeLivePricesStream } from '@/lib/api-client';
import { istDateTimeLong, istTickFormatter } from '@/lib/ist-format';
import { useAgeNow } from '@/components/ui/use-now';
import { chartInteractionOptions, defaultWindow, wireChartInteraction, wireTouchPan, stepCrosshairIndex, zoomChart } from '@/lib/chart-interaction';
import {createLineSeriesAdder} from '@/lib/chart-line-series';
import {loadChartLibrary} from '@/lib/chart-library';   // T-2103: only the library parts MIA draws with
import {
  CHART_DEFAULT, PAGE_DAYS, TREND_LINE_STYLE, mergeCandles, needsOlder, rangeForTimeframe, readFirstThenOlder, timeframeForRange, seriesPoints, trendBreakMarkers,
} from '@/lib/chart-history';
import { chartNow, deriveChart } from './derive';
import { chartAriaLabel, HISTORY_TIMEOUT_MS, historyRetryDelay, defaultSelection, historyRequest, inFreeze, isIntraday, indexPicks, istDate, nextCandleReadMs, railModel, railSelection, readoutText, resolveView } from './model';
import { marketPhase } from '@/lib/poll-cadence';
import { pairForTrade, paneLevels, resolvePair, timesSignature, withWhitespace } from './pairing';
import { deskSections } from './desk-list';
import { withEveningLists } from './evening-lists';
import { researchLoopQuery } from '@/components/backtesting/research-loop-read';
import { useShellSession } from '@/lib/shell-session';
import { liveResult } from '@/lib/use-live-query';
import { PRICE_AXIS_PX, RIGHT_OFFSET, createTimeSync } from './time-sync';
import { candlesToPaint, formingToDraw, liveBar, liveCandleNote, nextLiveCandle, liveIntervalSeconds, liveOhlcText } from './live-candle';
import { LiveChartView } from './LiveChartView';
import { ChartZoom } from './ChartZoom';
import { alertMarker, chartLinkTimeframe, drawnLines, drawnMarkers, sessionDividers, paintPriceLines, parseChartLink, replayLines, replayNote } from './display';
import { alertWindow, parseAlertChartLink } from '@/lib/alert-chart-link';   // Part 9: the one alert -> chart link
import { chartToggleDefaults, flipToggle, readChartToggles, writeChartToggles } from './toolbar-model';
import { oiOverlay, oiSymbol } from './oi-levels';
import { CHART_INDICATORS as INDICATORS, supertrendColor } from './catalogue';
import { indicatorColor } from '@/lib/chart-history';
import { candleColors, chartColor, chartPalette } from '@/lib/chart-palette';
import { addManualWatchItem, manualWatchKey, readManualWatch, removeManualWatchItem, writeManualWatch } from './manual-watch';

const PANES = ['rsi14', 'atr14', 'adx14'];
const VWAP_LINE_STYLE = 2; // lightweight-charts LineStyle.Dashed (shape cue; keep the existing colour)
const OVERLAYS = ['ema9', 'ema20', 'ema50', 'ema200', 'supertrend', 'vwap'];
// T-1486: every colour is a token tone (lib/chart-palette). Volume: lineStrong, >= 3:1 on the plot in both themes (review:
// the old grey was 1.82:1). The closing-auction / freeze band is info-tinted: amber (act) stays for "act now".
const volumeColor = () => chartColor('lineStrong');
const freezeFill = () => chartColor('info', { alpha: 0.16 });
const frozenEdge = () => chartColor('info');
// T-1105: the candle reads pass HISTORY_TIMEOUT_MS as a time limit or the load's AbortSignal (lib/get-json takes either).
// T-586 follow-up: the rail's legs, the ideas and the Desk list are the query-core datasets (one read per browser,
// re-read on their change events): personalPositions (5 s while a session or position is open, else 15 s), deskIdeas,
// monitor (T-2592: the tab's one /monitor read, its Desk view) and deskInbox.
const NO_LINES = Object.freeze([]);   // a stable empty list (a memo dependency)
const itemsOf = (body) => (Array.isArray(body) ? body : body?.ideas || body?.items || []);

// The indicator panes' share of the fixed chart height: the price pane 3 : 1 per shown pane; an off pane all but nothing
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
    scale.setVisibleRange({ from: price - padding, to: price + padding });
    return true;
  } catch { return false; }
}

export default function LiveChart({ config }) {
  const SERVER = serverBaseUrl();
  const containerRef = useRef(null), chartRef = useRef(null), seriesRef = useRef({}), linesRef = useRef([]), markersRef = useRef(null);
  const stockRef = useRef(null), requestRef = useRef(null), cacheRef = useRef(new Map()), armedRef = useRef(false);
  const olderRef = useRef({ loading: false, exhausted: false }), loadOlderRef = useRef(() => {}), fitKeyRef = useRef(''), alignFitRef = useRef('');
  const autoHistoryKeyRef = useRef('');
  const derivedRef = useRef(null), crossRef = useRef(null), visibleRef = useRef(null), stretchRef = useRef({ on: {}, other: false });
  // panning / zooming re-derives the swing and range levels in view (the ref alone never repainted); trend lines come
  // from everything loaded and do not follow the view
  const [visibleTick, setVisibleTick] = useState(0);
  const visibleTimer = useRef(null);
  const rangeStartRef = useRef(null), resetViewRef = useRef(() => {});   // the selected range's first bar; the Fit button and R
  const [ready, setReady] = useState(false);
  const [selection, setSelection] = useState(null);
  const [manualWatch, setManualWatch] = useState([]);
  const [manualWatchMessage, setManualWatchMessage] = useState('');

  useEffect(() => {
    setManualWatch(readManualWatch(window.localStorage));
  }, []);

  const [focusedLevel, setFocusedLevel] = useState(null);
  const timeSync = useMemo(() => createTimeSync(), []);   // T-1146: the chart pair shares one time window
  const pendingFocusRef = useRef(null);
  // T-1510: the bar times both panes of a pair carry (PairedChart tells the main chart; whitespace where it has no candle)
  const [alignTimes, setAlignTimes] = useState(null);
  const [range, setRange] = useState(CHART_DEFAULT.range);
  const [timeframe, setTimeframe] = useState(CHART_DEFAULT.timeframe);   // T-1947: 15-minute candles by default
  const [payload, setPayload] = useState(null);
  const [receivedSec, setReceivedSec] = useState(null);
  const [liveTick, setLiveTick] = useState(null);
  const [liveCandle, setLiveCandle] = useState(null);
  const [liveStatus, setLiveStatus] = useState('CONNECTING');
  const [error, setError] = useState('');
  const retryRef = useRef({ timer: null, failures: 0 });
  const [retryAt, setRetryAt] = useState(null);
  const [note, setNote] = useState('');
  const [loading, setLoading] = useState(false);
  const [paintedKey, setPaintedKey] = useState('');   // T-1648: the key whose candles the chart has drawn (laid out)
  const positionsRead = useDataset('personalPositions');
  const positions = useMemo(() => positionsRead.data?.items || [], [positionsRead.data]);
  const ideasRead = useDataset('deskIdeas', { select: itemsOf });
  const ideas = useMemo(() => ideasRead.data || [], [ideasRead.data]);
  // T-3235: tonight's list (the Dashboard's premarket plan read) and the research rules fired today (Backtest > Tuning's
  // research-loop read, the same query key): two rail sections after Manual watch (./evening-lists)
  const planRead = useDataset('premarketPlan');
  const loopRead = useQuery(researchLoopQuery());
  // T-2564: a failed list read names the read, its last good time and a Retry of that read only (raw text in Details)
  const ideasError = ideasRead.error ? {what: 'the ideas list', message: 'Listed rows may be stale.', detail: ideasRead.error?.message || 'unavailable',
    at: ideasRead.dataUpdatedAt || null, retry: () => ideasRead.refetch()} : null;
  // T-2340: the toolbar's switches (toolbar-model.js): indicators, level groups and the show groups, kept per viewer
  const [toggles, setToggles] = useState(chartToggleDefaults);
  const { indOn, groupsOn, show, oiOn } = toggles;
  const [showTable, setShowTable] = useState(false);
  const [readout, setReadout] = useState('');
  const [stock, setStock] = useState('');
  // T-1928 (live 28-29 Oct: Charts never "finished", a 50-85 ms long task every second): the page used its own 1 s
  // interval and re-derived the whole chart (levels, trend lines, zones) and re-rendered every pane on every tick of it.
  // The heavy derivation now follows the app's minute clock (use-now useAgeNow, T-1445: ages change at most once a
  // minute; every candle, session and freeze boundary is a whole minute, so the split is the same); the cheap clock parts
  // (chartNow) read the wall clock whenever the page renders: on the minute, on a live tick, on the second a LIVE price
  // turns STALE (staleAt below) and every second only while a retry countdown is shown. Null before mount (no
  // hydration mismatch: the server and the first browser render both see 0).
  const ageNow = useAgeNow();
  const [, setClockRead] = useState(0);
  const minuteSec = ageNow === null ? 0 : Math.floor(ageNow / 1000);
  const nowSec = ageNow === null ? 0 : Math.max(minuteSec, Math.floor(Date.now() / 1000));

  // display preferences only; they never affect ideas, trades, or order state.
  const prefsLoaded = useRef(false);
  useEffect(() => {
    setToggles(readChartToggles(window.localStorage));
    prefsLoaded.current = 'loading';
  }, []);
  useEffect(() => {
    // T-1403 root cause (T-1147 Sessions switch "not remembered" on the dev server): this effect ran in the same commit
    // as the read above with the DEFAULT state and wrote it over the stored choice; a re-run of the read (React strict
    // mode, a remount) then read the defaults back. The commit that reads the preferences never writes them.
    if (prefsLoaded.current !== true) { if (prefsLoaded.current === 'loading') prefsLoaded.current = true; return; }
    writeChartToggles(window.localStorage, toggles);
  }, [toggles]);

  // T-1055 (owner 18 Oct: "jump to the timestamp the alert was generated to see all the details") / Part 9 (owner 4 Nov:
  // alerts open their chart): an alert link (lib/alert-chart-link.js, from the Desk case, Review and Backtest) opens the
  // alert's contract (paired with its underlying) or its symbol, on the alert's timeframe, centred on the alert time with
  // an ALERT mark, and the idea's levels as REPLAY lines when they are this chart's prices. Nothing here is a live idea.
  const [replayLink, setReplayLink] = useState(null);
  const replayScrolled = useRef(false);
  const pickedDefault = useRef(false);
  useEffect(() => {
    const link = parseAlertChartLink(window.location.search);
    if (!link) {
      // T-1475: the quick view's "Open full chart" (/chart?trade= or ?symbol=[&exchange=]) opens on that contract
      const open = parseChartLink(window.location.search);
      if (open) { pickedDefault.current = true; setSelection(open); }
      // T-2907: a link's ?tf= opens on that timeframe (it was ignored: the page opened on its 15-minute default)
      const tf = chartLinkTimeframe(window.location.search);
      if (tf) { setRange(r => rangeForTimeframe(tf, r)); setTimeframe(tf); }
      return;
    }
    pickedDefault.current = true;
    setReplayLink(link);
    setSelection(link.contract ? { kind: 'stock', symbol: link.contract, exchange: link.exchange || 'NFO' } : { kind: link.kind, symbol: link.symbol });
    const days = (Date.now() / 1000 - link.at) / 86400;
    setRange(rangeForTimeframe(link.timeframe, days <= 6 ? '5D' : '1M'));
    setTimeframe(link.timeframe);
  }, []);
  useEffect(() => {
    const fallback = window.setTimeout(() => { if (!pickedDefault.current) { pickedDefault.current = true; setSelection(s => s || { kind: 'index', symbol: 'NIFTY' }); } }, 4000);
    return () => window.clearTimeout(fallback);
  }, []);
  // the first answer of the legs (or its failure) picks the default chart: an open leg first
  const positionsSettled = positionsRead.isSuccess || positionsRead.isError;
  useEffect(() => {
    if (!positionsSettled || pickedDefault.current) return;
    pickedDefault.current = true;
    setSelection(s => s || defaultSelection(positions));
  }, [positionsSettled, positions]);

  const view = useMemo(() => resolveView(selection, positions), [selection, positions]);
  // T-1510: every chart that can be paired is: a leg or a contract (an idea's option from the Desk list, a typed or linked
  // symbol) is the main chart with its underlying on top. A plain stock or index is one pane.
  const pair = useMemo(() => {
    const own = view.trade ? pairForTrade(view.trade) : resolvePair({ symbol: view.chartSymbol, exchange: view.exchange });
    return own?.mode === 'pair' ? { ...own, main: 'contract', source: view.trade ? 'trade' : selection?.ideaId ? 'idea' : 'symbol' } : null;
  }, [view, selection?.ideaId]);
  // T-1510: the Desk's list, from the Desk's reads and the Desk's row model (desk-list.js)
  useDeskView();   // T-2592: the Desk view of the tab's one /monitor read while the Charts Desk list is drawn
  const deskMonitor = liveResult(useDataset('monitor', { select: deskMonitorOf }));
  const tickerUniverse = useDataset('tickerUniverse');
  // T-1698: today's decided entries (GET /inbox, ~110 KB gzip) feed only the folded Finished lane: read once it is opened
  // (an answer already in the cache, e.g. from the Desk, is used at once)
  const [historyWanted, setHistoryWanted] = useState(false);
  const deskHistory = liveResult(useDataset('deskInbox', { enabled: historyWanted }));
  const historyNote = !historyWanted || deskHistory.data ? ''
    : deskHistory.error ? `Today's decided entries unavailable (${deskHistory.error}); the list shows the ended ideas only.` : 'Reading today\'s decided entries…';
  const deskSession = useShellSession();   // the shell's one session/mode read (T-1515: one read per URL)
  const listError = ideasError || (deskMonitor.error ? {what: 'the Desk list', message: 'Rows may be stale.', detail: deskMonitor.error,
    at: deskMonitor.updatedAt, retry: () => deskMonitor.refetch()} : null);
  const tradeId = view.trade?.id || null;
  // a new fill on the selected leg (quantity, status or fill count changed) re-reads the fills at once, not after 120 s
  const tradeFills = view.trade ? `${view.trade.quantity}:${view.trade.status}:${(view.trade.fill_list || []).length}` : null;

  // Kite fills for the selected trade (trade journal: the fills the Tracker's legs are built from). T-1405: a React Query
  // poll (120 s, paused in a hidden tab, re-read when it is shown again); a new fill (tradeFills) is a new key, read at once.
  const journalRead = useQuery({
    queryKey: ['chart', 'trade-journal', SERVER, tradeId, tradeFills],
    queryFn: () => getJson(`${SERVER}/kite/trade-journal`).catch(() => ({ status: 'UNAVAILABLE', items: [] })),
    enabled: Boolean(tradeId),
    placeholderData: keepPreviousData,
    refetchInterval: 120_000, refetchIntervalInBackground: false, refetchOnWindowFocus: true, retry: false,
  });
  const journal = tradeId ? journalRead.data ?? null : null;

  // ── the one chart instance ─────────────────────────────────────────────────────────────────────────────────
  // T-1510: created once the first selection is known, so the page never draws one pane and then splits it into a pair
  // (a 0.12 layout shift on load: the contract pane moved under the arriving underlying pane)
  const decided = selection !== null;
  useEffect(() => {
    if (!decided) return undefined;
    let disposed = false, cleanup = null;
    (async () => {
      let mod;
      try { mod = await loadChartLibrary(); } catch { setError('Chart renderer (lightweight-charts) not available'); return; }
      const el = containerRef.current;
      if (disposed || !el) return;
      const { createChart, CandlestickSeries, HistogramSeries, LineSeries, createSeriesMarkers } = mod;
      const pal = chartPalette();
      const { plot, text, grid } = pal;
      const chart = createChart(el, chartInteractionOptions({
        layout: { background: { color: plot }, textColor: text, fontFamily: pal.font },
        grid: { vertLines: { color: grid }, horzLines: { color: grid } },
        // T-1510: the same price-axis width and right offset as the other pane, so one time has one x on both
        rightPriceScale: { borderColor: grid, minimumWidth: PRICE_AXIS_PX },
        timeScale: { borderColor: grid, timeVisible: true, secondsVisible: false, tickMarkFormatter: istTickFormatter, rightOffset: RIGHT_OFFSET },
        localization: { timeFormatter: t => istDateTimeLong(new Date(Number(t) * 1000), true) },
        crosshair: { mode: 1 }, width: el.clientWidth, height: el.clientHeight,
      }));
      chartRef.current = chart;
      if (pendingFocusRef.current && focusPriceScale(chart, pendingFocusRef.current)) pendingFocusRef.current = null;
      const unwire = wireChartInteraction(chart, el, { reset: () => resetViewRef.current() });
      const unTouch = wireTouchPan(chart, el);
      const s = {};
      s.candle = chart.addSeries(CandlestickSeries, candleColors(pal), 0);
      s.freeze = chart.addSeries(HistogramSeries, { priceScaleId: 'freeze', color: freezeFill(), lastValueVisible: false, priceLineVisible: false }, 0);
      chart.priceScale('freeze').applyOptions({ visible: false, scaleMargins: { top: 0, bottom: 0 } });
      s.volume = chart.addSeries(HistogramSeries, { priceFormat: { type: 'volume' }, priceScaleId: 'volume', lastValueVisible: false, priceLineVisible: false, color: volumeColor() }, 0);
      chart.priceScale('volume').applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
      const line = createLineSeriesAdder(chart, LineSeries);
      // T-1486: indicators are 1 px context lines (VWAP was a 2 px yellow line, the loudest mark on the chart)
      OVERLAYS.forEach(id => { s[id] = line(indicatorColor(INDICATORS.find(i => i.id === id)), id === 'supertrend' ? 2 : 1, 0, id === 'vwap' ? { lineStyle: VWAP_LINE_STYLE } : {}); });
      ['bb_upper', 'bb_mid', 'bb_lower'].forEach(k => { s[k] = line(chartColor('faint'), 1, 0, k === 'bb_mid' ? { lineStyle: 2 } : {}); });
      // T-1029: trend lines (no last-value label), drawn only through confirmed swings. T-1123: the main trend from bigger
      // swings is thicker. Their look is one table (TREND_LINE_STYLE): never to be mistaken for the Supertrend.
      Object.entries(TREND_LINE_STYLE).forEach(([id, st]) => { s[id] = line(chartColor(st.tone), st.lineWidth, 0, { lineStyle: st.lineStyle }); });
      s.volavg = chart.addSeries(LineSeries, { color: chartColor('muted'), lineWidth: 1, priceScaleId: 'volume', priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }, 0);
      // T-1051: pane values keep their axis number but no title (the names crowded the price axis); the chip names the pane
      PANES.forEach((id, n) => { s[id] = line(indicatorColor(INDICATORS.find(i => i.id === id)), 1, n + 1, { lastValueVisible: true }); });
      // T-1648: the panes start at the share the first paint gives them (an off pane was a full-height empty row until the
      // candles came, then collapsed: the chart's rows and time axis moved on load)
      paneStretch(chart, stretchRef.current.on, stretchRef.current.other);
      seriesRef.current = s;
      // T-1146: the main chart leads the pair's time window; T-1510: and shares its crosshair through its candles
      const unsync = timeSync.add(chart, { leader: true, element: el, series: s.candle });
      markersRef.current = createSeriesMarkers ? createSeriesMarkers(s.candle, []) : null;
      chart.timeScale().subscribeVisibleLogicalRangeChange(logical => {
        const r = chart.timeScale().getVisibleRange();
        visibleRef.current = r ? { from: Number(r.from), to: Number(r.to) } : null;
        clearTimeout(visibleTimer.current); visibleTimer.current = setTimeout(() => setVisibleTick(t => t + 1), 250);
        if (armedRef.current && needsOlder(logical, olderRef.current)) loadOlderRef.current();
      });
      const arm = () => { armedRef.current = true; };
      const armDrag = e => { if (e.buttons) armedRef.current = true; };
      // Keyboard text alternative: arrows step a crosshair one candle at a time with an aria-live OHLCV readout.
      const onKey = e => {
        const dd = derivedRef.current;
        const closed = dd?.closed || [];
        const idx = stepCrosshairIndex(crossRef.current, e.key, closed.length);
        if (e.key === 'Escape') { crossRef.current = null; try { chart.clearCrosshairPosition(); } catch { /* old API */ } return; }
        if (idx === null || e.shiftKey || e.ctrlKey || e.metaKey) return;
        e.preventDefault(); e.stopPropagation();   // stepping, not panning (Shift + arrows still pan once focused)
        crossRef.current = idx;
        const c = closed[idx];
        try { chart.setCrosshairPosition(c.close, c.time, s.candle); } catch { /* old API */ }
        setReadout(readoutText(c, dd.timeframe, { index: dd.indexSeries }));
      };
      ['mousedown', 'wheel', 'touchstart'].forEach(n => el.addEventListener(n, arm, { passive: true }));
      el.addEventListener('mousemove', armDrag);
      el.addEventListener('keydown', onKey);
      const ro = new ResizeObserver(() => chart.applyOptions({ width: el.clientWidth, height: el.clientHeight }));
      ro.observe(el);
      setReady(true);
      cleanup = () => {
        ['mousedown', 'wheel', 'touchstart'].forEach(n => el.removeEventListener(n, arm)); el.removeEventListener('mousemove', armDrag); el.removeEventListener('keydown', onKey);
        ro.disconnect(); unwire(); unTouch(); unsync(); chart.remove(); chartRef.current = null; seriesRef.current = {}; linesRef.current = []; markersRef.current = null;
      };
      if (disposed) cleanup();
    })();
    return () => { disposed = true; requestRef.current?.abort(); cleanup?.(); };
  }, [decided]); // eslint-disable-line react-hooks/exhaustive-deps

  // ── candles ────────────────────────────────────────────────────────────────────────────────────────────────
  const symbol = view.chartSymbol;
  const exchange = view.exchange || '';
  const key = `${symbol}|${exchange}|${range}|${timeframe}`;
  useEffect(() => { timeSync.reset(); }, [key, timeSync]);
  const pairKey = pair ? `${pair.underlying.symbol}|${pair.contract.symbol}` : '';
  // only the bar times PairedChart worked out for THIS chart and pair (never another timeframe's)
  const pairAlign = pair && alignTimes?.key === `${key}|${pairKey}` ? alignTimes.times : null;
  const lastReadRef = useRef(null);   // T-3097: the last candle answer, for the next read's time
  const rawCandlesRef = useRef([]);
  rawCandlesRef.current = payload?.__key === key ? payload.candles || [] : [];
  // T-1452: the forming candle drawn is the ticks' bar on the read's bar of the same time
  const drawnLive = useMemo(() => liveBar(liveCandle, rawCandlesRef.current), [liveCandle, payload, key]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    setLiveTick(null);
    setLiveCandle(null);
    setLiveStatus('CONNECTING');
    if (!symbol || !ready) return undefined;
    let active = true;
    const market = exchange || 'NSE';
    const requested = `${market}:${symbol}`;
    const subscription = subscribeLivePricesStream(packet => {
      if (!active) return;
      if (packet?.ws?.connected === false || packet?.error) {
        setLiveStatus('DISCONNECTED');
        setLiveTick(previous => previous ? { ...previous, connected: false } : null);
        return;
      }
      if (packet?.ws?.connected === true) setLiveStatus(previous => previous === 'LIVE' ? previous : 'WAITING FOR TICK');
      const row = (packet?.prices || []).find(price => String(price?.symbol || '').toUpperCase() === String(symbol).toUpperCase()
        && String(price?.exchange || '').toUpperCase() === market);
      const ltp = Number(row?.ltp);
      if (!row || !Number.isFinite(ltp) || ltp <= 0) return;
      const sourceAge = Number(row.ageSeconds);
      if (Number.isFinite(sourceAge) && sourceAge > (config?.staleSeconds || 120)) {
        setLiveStatus('STALE TICK');
        return;
      }
      const received = Math.floor(Date.now() / 1000 - (Number.isFinite(sourceAge) ? sourceAge : 0));
      const at = Math.floor(Date.parse(row.priceAt || row.receivedAt || '') / 1000) || received;
      const tick = { ltp, at, received, connected: true, symbol, exchange: market };
      setLiveStatus('LIVE');
      setLiveTick(tick);
      const interval = liveIntervalSeconds(timeframe);
      if (interval) setLiveCandle(previous => nextLiveCandle(previous, tick, interval, rawCandlesRef.current));
    }, [requested]);
    return () => { active = false; subscription.close(); };
  }, [symbol, exchange, timeframe, ready, key, config?.staleSeconds]);
  const fetchCandles = useCallback(async () => {
    if (!symbol) return;
    window.clearTimeout(retryRef.current.timer);
    retryRef.current.timer = null;
    setRetryAt(null);
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    setLoading(true);
    try {
      const url = q => `${SERVER}/zerodha/candles/history?${historyRequest({ symbol, exchange }, q)}`;
      // T-1106 (owner, live-checked 22 Oct): right after the open 1D also loads the previous session (one older page when
      // fewer than 60 bars) so EMA 20 is ready without a drag. The paired pane follows this span via historyStart (T-1309).
      // T-2103 / T-1986: the selected range is drawn as soon as it answers; the older page is merged in after it.
      const olderFor = body => {
        if (!(range === '1D' && isIntraday(timeframe) && body.candles?.length > 0 && body.candles.length < 60 && autoHistoryKeyRef.current !== key)) return null;
        autoHistoryKeyRef.current = key;
        return { timeframe, range: 'MAX', before: body.candles[0].time, days: 7 };
      };
      const got = { at: null };
      const show = (complete, { first }) => {
        if (first) { got.at = Math.floor(Date.now() / 1000); rangeStartRef.current = Number(complete.candles?.[0]?.time); lastReadRef.current = complete; }
        cacheRef.current.set(key, { payload: complete, receivedSec: got.at });
        setPayload(prev => (prev && prev.__key === key && prev.candles?.length > (complete.candles?.length || 0)
          ? { ...complete, __key: key, candles: mergeCandles(prev.candles, complete.candles) } : { ...complete, __key: key }));   // keep scrolled-back history
        if (!first) return;
        retryRef.current.failures = 0;
        setReceivedSec(got.at); setError('');
        setNote(complete.partial && complete.error ? complete.error : '');
        setLoading(false);
      };
      await readFirstThenOlder({ first: { timeframe, range }, olderFor, show, aborted: () => controller.signal.aborted,
        read: q => getJson(url(q), controller.signal, HISTORY_TIMEOUT_MS) });
    } catch (e) {
      if (!controller.signal.aborted) {
        setError(e.message || 'request failed');
        const delay = historyRetryDelay(retryRef.current.failures++, isIntraday(timeframe) ? 60_000 : 3_600_000);
        setRetryAt(Date.now() + delay);
        retryRef.current.timer = window.setTimeout(() => {
          retryRef.current.timer = null;
          fetchCandles();
        }, delay);
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, [SERVER, symbol, exchange, range, timeframe, key]);

  useEffect(() => {   // new symbol / range / timeframe: show the cached copy at once, then refetch; poll while visible
    if (!ready || !selection) return undefined;
    const cached = cacheRef.current.get(key);
    setPayload(cached ? { ...cached.payload, __key: key } : null);
    autoHistoryKeyRef.current = '';
    setReceivedSec(cached ? cached.receivedSec : null);
    setError(''); setNote(''); setReadout(''); crossRef.current = null;
    armedRef.current = false; olderRef.current = { loading: false, exhausted: false }; rangeStartRef.current = null;
    retryRef.current.failures = 0;
    setRetryAt(null);
    return () => {
      requestRef.current?.abort();
      window.clearTimeout(retryRef.current.timer);
      retryRef.current.timer = null;
    };
  }, [ready, selection, key, timeframe, fetchCandles]);
  // T-1405: the candle poll is a React Query poll (one per chart instance: fetchCandles keeps this chart's own payload,
  // abort, retry backoff and scrolled-back history). Every run of the effect above (its cleanup aborts the read in
  // flight) starts a new poll generation, read at once; then every 60 s intraday (T-3097: just after each whole minute, so
  // just after a bar closes; 1 h daily), paused in a hidden tab and re-read when it is shown again; never while a retry is
  // scheduled.
  const chartId = useId();
  const pollGenRef = useRef(0);
  const pollGen = useMemo(() => ++pollGenRef.current, [ready, selection, key, timeframe, fetchCandles]); // eslint-disable-line react-hooks/exhaustive-deps
  useQuery({
    queryKey: ['chart', 'candle-poll', chartId, key, pollGen],
    queryFn: async () => { if (retryRef.current.timer === null) await fetchCandles(); return Date.now(); },
    enabled: Boolean(ready && selection),
    staleTime: 0, gcTime: 0, retry: false,
    refetchInterval: () => nextCandleReadMs(timeframe, { nowMs: Date.now(), phase: marketPhase(), candles: lastReadRef.current?.candles, tailPending: lastReadRef.current?.tail_pending === true }),
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: 'always',
  });

  const loadOlder = useCallback(async () => {
    const cur = derivedRef.current?.raw;
    if (olderRef.current.loading || olderRef.current.exhausted || !cur?.length) return;
    olderRef.current = { ...olderRef.current, loading: true };
    try {
      const page = await getJson(`${SERVER}/zerodha/candles/history?${historyRequest({ symbol, exchange }, { timeframe, range: 'MAX', before: cur[0].time, days: PAGE_DAYS[timeframe] || 30 })}`, HISTORY_TIMEOUT_MS);
      if (!page.candles?.length) { olderRef.current.exhausted = true; setNote('Reached the oldest candles Kite has for this symbol.'); return; }
      setPayload(prev => (prev && prev.__key === key ? { ...prev, candles: mergeCandles(page.candles, prev.candles) } : prev));
    } catch (e) { setNote(`Could not load older candles: ${e.message}`); } finally { olderRef.current.loading = false; }
  }, [SERVER, symbol, exchange, timeframe, key]);
  loadOlderRef.current = loadOlder;

  // ── derive and paint ───────────────────────────────────────────────────────────────────────────────────────
  // T-1928: the heavy part runs on the data and the minute clock only (never on a live tick or a second)
  const loaded = Boolean(payload && payload.__key === key);
  // T-2320: the option chain's OI levels (market-data's /api/oi/analytics, the Insight relay's one shared read), read only
  // while an Option chain switch is on and the chart is an index or a contract on one; drawn on the index pane
  const oiSym = oiSymbol(view, pair);
  const oiWanted = Boolean(oiSym && Object.values(oiOn || {}).some(Boolean));
  // T-2103: the read's definition is the Options page's (hooks/useMarketInsight INSIGHT_QUERIES.oi, the one shared key),
  // and its code (with the Options page's model) is downloaded only when a switch is turned on: every switch starts off,
  // so the Charts page's first JavaScript no longer carries it. Until it arrives the read is the same key, not started.
  const [oiCode, setOiCode] = useState(null);   // {queries} | {error}
  useEffect(() => {
    if (!oiWanted || oiCode?.queries) return undefined;
    let on = true;
    import('@/hooks/useMarketInsight').then(m => { if (on) setOiCode({ queries: m.INSIGHT_QUERIES }); },
      e => { if (on) setOiCode({ error: `code not loaded (${e?.message || 'network'})` }); });   // said on the chart
    return () => { on = false; };
  }, [oiWanted, oiCode?.queries]);
  const oiKey = oiSym || 'NIFTY';
  const oiRead = useQuery(oiCode?.queries ? { ...oiCode.queries.oi(oiKey), enabled: oiWanted }
    : { queryKey: QUERY_KEYS.insight('oi/analytics', { symbol: oiKey }), queryFn: () => null, enabled: false });
  const oiError = oiRead.error ? oiRead.error.message || 'unavailable' : oiWanted && oiCode?.error ? oiCode.error : '';
  const oi = useMemo(() => oiOverlay(oiWanted ? oiRead.data : null, { on: oiOn, symbol: oiSym, nowMs: minuteSec * 1000, staleAfterS: config?.staleSeconds ?? null,
    error: oiError }), [oiWanted, oiRead.data, oiError, oiOn, oiSym, minuteSec, config?.staleSeconds]);
  const oiMain = pair ? NO_LINES : oi.lines;   // a pair draws them on its underlying pane (peerLevels below)
  const base = useMemo(() => {
    const derived = deriveChart({ payload: loaded ? payload : null, timeframe, nowSec: minuteSec, receivedSec, config, view, journal, ideas, recordId: selection?.ideaId ?? null, groupsOn, visible: visibleRef.current, error });   // visibleTick (deps) re-runs this on pan / zoom
    if (replayLink && replayLink.chartSymbol === view?.chartSymbol) derived.lines = [...(derived.lines || []), ...replayLines(replayLink)];
    if (oiMain.length) derived.lines = [...(derived.lines || []), ...oiMain];
    return derived;
  },
    [payload, loaded, timeframe, minuteSec, receivedSec, config, view, journal, ideas, selection?.ideaId, groupsOn, error, visibleTick, replayLink, oiMain]); // eslint-disable-line react-hooks/exhaustive-deps
  // T-844 / T-1648 / T-1051 / T-1445: the loading line, the retry countdown and the last price's age and tone (chartNow)
  const d = useMemo(() => chartNow(base, { nowSec, config, view, liveTick, symbol, exchange, error, retryAt, loaded }),
    [base, nowSec, config, view, liveTick, symbol, exchange, error, retryAt, loaded]);
  // the second a LIVE price turns STALE the page reads the clock (the minute clock alone would say so up to 59 s late)
  useEffect(() => {
    if (!Number.isFinite(d.staleAt)) return undefined;
    const t = window.setTimeout(() => setClockRead(Date.now()), Math.max(0, d.staleAt * 1000 - Date.now()) + 50);
    return () => window.clearTimeout(t);
  }, [d.staleAt]);
  // the retry countdown ("retrying in 4 s") is the one text that counts seconds: it alone keeps a 1 s clock, while shown
  useEffect(() => {
    if (retryAt === null) return undefined;
    const t = window.setInterval(() => setClockRead(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [retryAt]);
  derivedRef.current = { ...d, timeframe, raw: payload?.__key === key ? payload.candles : [] };
  stretchRef.current = { on: indOn, other: d.rules.other.ok };   // T-1648: read when the chart is created
  const selectedLiveTick = liveTick?.symbol === symbol && liveTick?.exchange === (exchange || 'NSE') ? liveTick : null;
  const marketShut = d.age?.tone === 'CLOSED' || d.age?.tone === 'FROZEN';
  const chartStreamStatus = selectedLiveTick && marketShut ? 'MARKET CLOSED' : selectedLiveTick
    ? (!selectedLiveTick.connected ? 'DISCONNECTED' : (nowSec - selectedLiveTick.received >= (config?.staleSeconds || 120) ? 'STALE' : 'LIVE'))
    : liveStatus;

  // Painting depends on the data, not on the 1 s clock: a stable signature avoids re-setting data every second.
  const paintSig = `${key}|${timesSignature(pairAlign)}|${d.closed.length}|${d.closed.at(-1)?.time}|${d.closed.at(-1)?.close}|${d.zones.length}|${d.zones.at(-1)?.officialKnown}|${JSON.stringify(indOn)}|${JSON.stringify(show)}|${d.lines.map(l => `${l.title}@${l.price}`).join('|')}|${d.markers.map(m => m.text).join('|')}|${(d.trend?.lines || []).map(l => `${l.id}:${l.points.map(p => `${p.time}=${p.value}`).join(',')}`).join(';')}|${JSON.stringify(groupsOn)}`;
  useEffect(() => {
    const s = seriesRef.current, chart = chartRef.current;
    if (!s.candle || !chart) return;
    const dd = d;
    const on = indOn;
    const edge = frozenEdge();
    const frozenStyle = c => (inFreeze(c, dd.zones) ? { color: 'rgba(0,0,0,0)', borderColor: edge, wickColor: edge } : {});
    // T-1510: in a pair the main chart carries the other pane's bar times too (whitespace), so the candles line up
    s.candle.setData(withWhitespace(candlesToPaint(dd.closed, drawnLive), pairAlign).map(c => (c.whitespace ? { time: c.time }
      : { time: c.time, open: c.open, high: c.high, low: c.low, close: c.close, ...frozenStyle(c) })));
    s.freeze.setData(dd.closed.filter(c => inFreeze(c, dd.zones)).map(c => ({ time: c.time, value: 1 })));
    const ind = dd.indicators, other = dd.rules.other.ok;
    const put = (id, values, visible) => s[id]?.setData(visible && values ? seriesPoints(dd.closed, values) : []);
    ['ema9', 'ema20', 'ema50', 'ema200'].forEach(id => put(id, ind[id], on[id] && other));
    put('vwap', ind.vwap, on.vwap && dd.rules.vwap.ok && other);
    // Supertrend: one line coloured by side (under price = up colour, over price = down colour), never a signal.
    s.supertrend?.setData(on.supertrend && other && ind.supertrend
      ? dd.closed.flatMap((c, i) => (ind.supertrend[i] === null ? []
        : [{ time: c.time, value: ind.supertrend[i], color: supertrendColor(ind.supertrend_dir[i]) }]))
      : []);
    put('bb_upper', ind.bb_upper, on.bb && other); put('bb_mid', ind.bb_mid, on.bb && other); put('bb_lower', ind.bb_lower, on.bb && other);
    const vol = on.volume && dd.rules.volume.ok;
    put('volavg', ind.vol_sma20, vol && other);
    s.volume.setData(vol ? dd.closed.filter(c => Number(c.volume) > 0).map(c => ({ time: c.time, value: Number(c.volume), color: volumeColor() })) : []);
    PANES.forEach(id => put(id, ind[id], on[id] && other));
    paneStretch(chart, on, other);   // panes take space inside the fixed chart height (CLS 0)
    for (const id of ['trend_support', 'trend_resist', 'trend_main_support', 'trend_main_resist']) {
      const t = (dd.trend?.lines || []).find(l => l.id === id);
      s[id]?.setData(t ? t.points : []);
    }
    linesRef.current = paintPriceLines(s.candle, linesRef.current, dd.lines, show, dd.closed.at(-1)?.close);
    const alertMark = replayLink && replayLink.chartSymbol === view?.chartSymbol ? alertMarker(replayLink, dd.closed) : null;   // Part 9
    markersRef.current?.setMarkers([...drawnMarkers(dd.markers, show), ...trendBreakMarkers(dd.trend, show), ...sessionDividers(dd.closed, istDate, show, timeframe), ...(alertMark ? [alertMark] : [])]
      .sort((x, y) => x.time - y.time));
    // T-1648: the chart lays its data out on its next frame (the price axis widens to the prices): the pane is shown after it
    if (dd.closed.length && paintedKey !== key) requestAnimationFrame(() => requestAnimationFrame(() => setPaintedKey(key)));
    if (fitKeyRef.current !== key && dd.closed.length) { chart.timeScale().fitContent(); fitKeyRef.current = key; }
    // T-1510: the pair's shared bar times arrive after the first paint; the first time they do, the chart fits them (else
    // it kept the window of its own bars and opened half-way into the session)
    else if (pairAlign && alignFitRef.current !== key && dd.closed.length) { chart.timeScale().fitContent(); alignFitRef.current = key; }
    if (replayLink && !replayScrolled.current && dd.closed.length && dd.closed[0].time <= replayLink.at && dd.closed.at(-1).time >= replayLink.at) {
      replayScrolled.current = true;
      try { chart.timeScale().setVisibleRange(alertWindow(replayLink.at, timeframe)); } catch { /* range outside the data */ }   // Part 9: centred
    }
  }, [paintSig]); // eslint-disable-line react-hooks/exhaustive-deps

  // Live ticks update the forming intraday candle. Indicators and levels stay based on closed candles.
  useEffect(() => {
    const candle = formingToDraw(d.closed, drawnLive);
    const series = seriesRef.current.candle;
    if (!series || !candle) return;
    try { series.update({ time: candle.time, open: candle.open, high: candle.high, low: candle.low, close: candle.close }); }
    catch { /* history refresh will restore a consistent series if ticks arrive out of order */ }
  }, [drawnLive, paintSig]);

  // T-1146 root cause (owner 20 Oct: "for nifty it will show levels of 180 so we have to do unlimited scroll"): a level
  // click turns the price scale's auto-scale OFF and pins it around that price. The pin outlived the selection, so after
  // focusing an option level (~180) and switching to NIFTY the scale stayed at 180 +/- 1.5 %. Any change of symbol, basis,
  // range or timeframe now drops the focus and gives the scale back to auto-scale.
  const focusKeyRef = useRef(key);
  useEffect(() => {
    if (focusKeyRef.current === key) return;
    focusKeyRef.current = key;
    pendingFocusRef.current = null;
    setFocusedLevel(null);
    try { chartRef.current?.priceScale('right').setAutoScale(true); } catch { /* chart not created yet: it starts on auto-scale */ }
  }, [key]);

  // A level click can race the first candle paint or chart import. Reapply after
  // each paint so fitContent() cannot silently undo the selected price range.
  useEffect(() => {
    if (focusedLevel) focusPriceScale(chartRef.current, focusedLevel);
  }, [focusedLevel, paintSig]);

  // Ctrl K finds a symbol.
  useEffect(() => {
    const onKey = e => { if ((e.ctrlKey || e.metaKey) && String(e.key).toLowerCase() === 'k') { e.preventDefault(); stockRef.current?.focus(); } };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  const nowMinute = Math.floor(minuteSec / 60);
  const sections = useMemo(() => {
    const all = railModel({ desk: deskSections({ monitor: deskMonitor.data, ideas, history: deskHistory.data ?? undefined, session: deskSession },
      { now: (nowMinute || Math.floor(Date.now() / 60000)) * 60000 }) });
    // the manual watch list follows My trades (My trades leads the rail: T-2196; T-2340: the indices are in the pick bar)
    all.splice(all.findIndex(s => s.id === 'desk-active') + 1, 0, { id: 'manual-watch', title: 'Manual watch', open: true, empty: 'No charts saved yet. Add an index, stock or listed contract to watch it here.',
      items: manualWatch.map(item => ({ ...item, kind: 'watch', selection: item, key: manualWatchKey(item) })) });
    return withEveningLists(all, { plan: planRead.data, planError: Boolean(planRead.error), loop: loopRead.data, loopError: Boolean(loopRead.error) });
  }, [deskMonitor.data, ideas, deskHistory.data, deskSession, nowMinute, manualWatch, planRead.data, planRead.error, loopRead.data, loopRead.error]);
  // T-1510: the other pane's idea and trade lines from the same rule as the main chart's (pairing.paneLevels). On an
  // idea's contract your open leg on it (if any) adds its MIA levels vs YOUR GTT.
  const peerRole = pair ? (pair.main === 'underlying' ? 'contract' : 'underlying') : null;
  const peerTrade = pair ? (view.trade || positions.find(p => p.status === 'OPEN' && String(p.tradingsymbol || '').toUpperCase() === pair.contract.symbol) || null) : null;
  const journalOk = journal?.status === 'AVAILABLE';
  const peerLevels = useMemo(() => (pair ? { [peerRole]: [...paneLevels({ role: peerRole, symbol: pair[peerRole].symbol, trade: peerTrade, fills: d.fills, journalOk, ideas, recordId: selection?.ideaId ?? null }).lines,
    ...(peerRole === 'underlying' ? oi.lines : [])] } : {}),
    [pair, peerRole, peerTrade, d.fills, journalOk, ideas, selection?.ideaId, oi.lines]);
  const pickIndices = useMemo(() => indexPicks(), []);
  const selectedKey = selection ? (selection.key || (selection.kind === 'trade' ? `trade:${selection.id}` : `index:${selection.symbol}`)) : '';
  const symbolIdeas = useMemo(() => ideas.filter(i => String(i?.underlying || i?.symbol || '').toUpperCase() === String(view.ideasSymbol || view.underlying || '').toUpperCase()), [ideas, view]);
  const onSelect = it => { const next = railSelection(it); if (next) setSelection(next); };
  const currentWatchItem = !view.trade && selection?.symbol ? {
    kind: selection.kind === 'index' ? 'index' : 'stock', symbol: view.chartSymbol, label: view.title,
    ...(view.exchange ? { exchange: view.exchange } : {}),
  } : null;
  const addCurrentToWatch = () => {
    if (!currentWatchItem) return;
    setManualWatch(items => {
      const next = addManualWatchItem(items, currentWatchItem);
      try { writeManualWatch(window.localStorage, next); setManualWatchMessage('Saved on this browser. Watching is never approval.'); }
      catch { setManualWatchMessage('This browser could not save the watch list.'); }
      return next;
    });
  };
  const removeFromWatch = key => setManualWatch(items => {
    const next = removeManualWatchItem(items, key);
    try { writeManualWatch(window.localStorage, next); setManualWatchMessage('Removed from this browser’s watch list.'); }
    catch { setManualWatchMessage('This browser could not save the watch list.'); }
    return next;
  });
  const focusLevel = useCallback(level => {
    const price = Number(level?.price);
    if (!Number.isFinite(price) || price <= 0) return;
    pendingFocusRef.current = level;
    setFocusedLevel({ price, label: `${level.title} at ${fixed(price)}` });
    if (focusPriceScale(chartRef.current, level)) pendingFocusRef.current = null;
  }, []);
  // Fit and R: the opening view of this range, on auto-scale (a focused level's pinned price scale goes too)
  resetViewRef.current = () => {
    const chart = chartRef.current;
    if (!chart) return;
    armedRef.current = false;
    pendingFocusRef.current = null;
    setFocusedLevel(null);
    try { chart.priceScale('right').setAutoScale(true); } catch { /* chart not laid out yet: it starts on auto-scale */ }
    const win = defaultWindow((seriesRef.current.candle?.data() || []).map(b => b.time), rangeStartRef.current, RIGHT_OFFSET);
    if (win) chart.timeScale().setVisibleLogicalRange(win); else chart.timeScale().fitContent();
  };
  const onZoom = useCallback(direction => {
    if (direction === 'fit') { resetViewRef.current(); return; }
    armedRef.current = true;   // zooming out past the loaded bars reads older candles, as a drag does
    zoomChart(chartRef.current, direction);
  }, []);
  const shownLines = drawnLines(d.lines, show);
  const ariaLabel = chartAriaLabel(view.title, timeframe, shownLines);

  return (
    <LiveChartView
      d={d} view={view} sections={sections} listError={listError} listLoading={!deskMonitor.data && !deskMonitor.error} selectedKey={selectedKey} range={range} timeframe={timeframe}
      onOpenSection={sec => { if (sec.pending) setHistoryWanted(true); }} historyNote={historyNote}
      liveStatus={chartStreamStatus} liveCandleTime={liveCandle?.time} liveOhlc={liveOhlcText(drawnLive)} staleSeconds={config?.staleSeconds ?? null}
      sessionDividerDate={(() => { const dates = [...new Set(d.closed.map(c => istDate(c.time)))]; return dates.length > 1 ? dates[0] : undefined; })()}
      trendState={(d.trend?.lines || []).map(l => `${l.id}:${l.broken ? 'broken' : 'intact'}`).join(' ') || undefined}
      indOn={indOn} groupsOn={groupsOn} show={show} shownLines={shownLines} onToggle={b => setToggles(prev => flipToggle(prev, b.kind, b.id))} oiOn={oiOn} oiSymbol={oiSym} oi={oi} loading={loading} painted={paintedKey === key} note={[replayLink && view?.chartSymbol === replayLink.chartSymbol ? replayNote(replayLink) : '', note, liveCandleNote(selectedLiveTick, liveIntervalSeconds(timeframe), deskSession)].filter(Boolean).join(' · ')} readout={readout} showTable={showTable} symbolIdeas={symbolIdeas} symbolIdeasLoading={!ideasRead.data && !ideasRead.error}
      pair={pair} peerLevels={peerLevels} decided={decided} onFocusLevel={focusLevel} timeSync={timeSync}
      onAligned={times => setAlignTimes(prev => (prev?.key === `${key}|${pairKey}` && timesSignature(prev.times) === timesSignature(times) ? prev : { key: `${key}|${pairKey}`, times }))}
      historyStart={d.closed[0]?.time} nowMs={nowSec * 1000} marketClosed={marketShut}
      indices={pickIndices} stockValue={stock} stockRef={stockRef} onStockChange={e => setStock(e.target.value)} onStockClear={() => setStock('')} stockChoices={tickerUniverse.data?.items || []}
      stockListLoading={tickerUniverse.isLoading} stockListError={tickerUniverse.error ? {what: 'the stock list', detail: tickerUniverse.error?.message || 'unavailable',
        at: tickerUniverse.dataUpdatedAt || null, retry: () => tickerUniverse.refetch()} : null}
      onStockPick={sym => { setStock(''); setSelection({kind: 'stock', symbol: sym}); }} currentWatchItem={currentWatchItem}
      manualWatchMessage={manualWatchMessage} onAddCurrentToWatch={addCurrentToWatch} onRemoveFromWatch={removeFromWatch}
      onStockSubmit={e => {
        e.preventDefault();
        const sym = stock.trim().toUpperCase();
        if (!sym) return;
        // T-1510: a typed option / future symbol opens on its exchange, paired with its underlying
        const typed = resolvePair({ symbol: sym });

        setStock('');
        setSelection({ kind: 'stock', symbol: sym, ...(typed?.mode === 'pair' ? { exchange: typed.contract.exchange } : {}) });
      }}
      onSelect={onSelect} onRange={id => { setTimeframe(tf => timeframeForRange(id, tf)); setRange(id); }} onTimeframe={tf => { setRange(r => rangeForTimeframe(tf, r)); setTimeframe(tf); }}
      onRefresh={() => fetchCandles()} onToggleTable={() => setShowTable(v => !v)}
      focusedLevel={focusedLevel?.label || ''}
      chartSlot={<div ref={containerRef} className="liveChartCanvas" data-testid="live-chart-canvas" data-vwap-line-style={VWAP_LINE_STYLE === 2 ? 'dashed' : 'other'} role="group" aria-roledescription="chart" aria-label={ariaLabel} aria-busy={loading} style={{ width: '100%', height: '100%' }}>
        {loading && !d.closed.length && <span style={{ position: 'absolute', left: 12, top: 12 }}>Loading candles…</span>}
        <ChartZoom onZoom={onZoom} />
      </div>}
    />
  );
}
