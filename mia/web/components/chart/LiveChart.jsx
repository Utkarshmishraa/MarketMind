'use client';
// T-398 Live chart: chart-first. Symbol rail (My trades, Ideas, Indices, any stock), toolbar
// (symbol, Premium/Underlying, range, timeframe), one chart instance updated with setData (never recreated), context
// panel (indicators, levels, on this symbol). Read-only: no order code, nothing here is a buy or sell signal.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { serverBaseUrl, orchestratorBaseUrl, trackerBaseUrl } from '@/lib/backend-transport';
import { subscribeLivePricesStream } from '@/lib/api-client';
import { istDateTimeLong, clampAge, sourceClockSkewTitle, istTickFormatter } from '@/lib/ist-format';
import { chartInteractionOptions, wireChartInteraction, wireTouchPan, stepCrosshairIndex } from '@/lib/chart-interaction';
import {createLineSeriesAdder} from '@/lib/chart-line-series';
import {loadMergedPreference} from '@/lib/load-merged-preference';
import {
  LEVEL_GROUPS_DEFAULT, PAGE_DAYS, mergeCandles, needsOlder, rangeForTimeframe, timeframeForRange, seriesPoints,
} from '@/lib/chart-history';
import { deriveChart } from './derive';
import { chartAriaLabel, HISTORY_TIMEOUT_MS, historyRetryDelay, emptyState, defaultSelection, fmtPrice, historyRequest, inFreeze, isIntraday, istDate, railModel, readoutText, resolveView } from './model';
import { pairForTrade, paneLevels, resolvePair, timesSignature, withWhitespace } from './pairing';
import { DESK_HISTORY_PATH, DESK_IDEAS_PATH, deskSections } from './desk-list';
import { useShellSession } from '@/lib/shell-session';
import { DESK_MONITOR_PATH } from '@/components/alerts-global/model';
import { useLiveQuery } from '@/lib/use-live-query';
import { coarseDuration } from '@/lib/ui-core/age.js';
import { createVisibilityPoller } from './poller';
import { PRICE_AXIS_PX, RIGHT_OFFSET, createTimeSync } from './time-sync';
import { nextLiveCandle, liveIntervalSeconds } from './live-candle';
import { PERSONAL_POLL_ACTIVE_MS } from '@/lib/personal-trades';
import { LiveChartView } from './LiveChartView';
import { SHOW_DEFAULT, drawnLines, drawnMarkers, sessionDividers, loadShow, paintPriceLines, parseChartLink, parseReplayLink, replayLines, replayNote, saveShow } from './display';
import { CHART_INDICATORS as INDICATORS, CHART_INDICATORS_DEFAULT as INDICATORS_DEFAULT, SUPERTREND_UP, SUPERTREND_DOWN } from './catalogue';

const PANES = ['rsi14', 'atr14', 'adx14'];
const OVERLAYS = ['ema9', 'ema20', 'ema50', 'ema200', 'supertrend', 'vwap'];
const VOLUME_COLOR = '#6b7a8f';   // >= 3:1 on the plot in both themes (review: #3a4352 was 1.82:1)
const FREEZE_FILL = 'rgba(242, 181, 68, 0.16)';
const FROZEN_EDGE = '#f2b544';
const IDEAS_POLL_MS = 60_000;
// Live 8 Oct 2026 ("UI shows my trades late"): the rail read the Tracker every 60 s, so a new or closed trade took up to
// a minute to show. The Tracker read is a local database read (the Tracker alone reads Kite, through the server).
export const POSITIONS_POLL_MS = PERSONAL_POLL_ACTIVE_MS;

// T-1105 (owner 19 Oct 09:38 "charts are just loading one candle and not showing anything on scroll"): loadOlder passed
// HISTORY_TIMEOUT_MS (a number) as the signal since 58d060ee (16 Oct), so fetch threw "Failed to convert value to
// 'AbortSignal'" and older candles never loaded. A number is now a time limit; an AbortSignal is used as given.
export function fetchSignal(signalOrTimeout) {
  if (typeof signalOrTimeout === 'number' && Number.isFinite(signalOrTimeout)) return AbortSignal.timeout(signalOrTimeout);
  return signalOrTimeout && typeof signalOrTimeout === 'object' && 'aborted' in signalOrTimeout ? signalOrTimeout : undefined;
}

async function getJson(url, signalOrTimeout) {
  const res = await fetch(url, { cache: 'no-store', signal: fetchSignal(signalOrTimeout) });
  const json = res.headers.get('content-type')?.includes('application/json');
  const body = json ? await res.json() : null;
  if (!res.ok) throw new Error(typeof body?.detail === 'string' ? body.detail : `HTTP ${res.status}`);
  if (!json) throw new Error(`HTTP ${res.status}: not JSON`);
  return body;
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

/** Refresh ideas on committed Orchestrator change hints; the 60 s GET is recovery, paused while hidden. */
export function startIdeasPoll(onIdeas, { doc, fetcher = getJson, base = orchestratorBaseUrl(), setTimer, clearTimer,
  EventSourceClass = globalThis.EventSource, eventsUrl = '/api/orchestrator/events',
  sessionDate = () => istDate(Math.floor(Date.now() / 1000)), onError = () => {} } = {}) {
  const documentRef = doc ?? globalThis.document;
  let stopped = false;
  let requestedSession = null;
  const load = () => {
    if (stopped || documentRef?.hidden) return;
    const session = sessionDate();
    if (requestedSession !== null && requestedSession !== session) onIdeas([]);
    requestedSession = session;
    // T-1510: the Desk's own ideas read (same filters), so the Charts list and the Desk see the same ideas
    fetcher(`${base}${DESK_IDEAS_PATH}`)
      .then(b => { onIdeas(Array.isArray(b) ? b : (b?.ideas || b?.items || [])); onError(null); })
      .catch(error => { if (!stopped) onError(error); });
  };
  const stopPolling = createVisibilityPoller({ intervalMs: IDEAS_POLL_MS, doc: documentRef, setTimer, clearTimer, load });
  let stream = null;
  try {
    if (typeof EventSourceClass === 'function') {
      stream = new EventSourceClass(eventsUrl);
      const onChange = event => {
        try {
          const change = JSON.parse(event.data || '{}');
          if (change.type === 'resync' || ['new_idea', 'idea_state_changed'].includes(change.type)) load();
        } catch { /* the recovery poll remains available */ }
      };
      stream.addEventListener('change', onChange);
      stream.addEventListener('resync', onChange);
    }
  } catch { /* SSE is an acceleration path; the recovery poll remains available */ }
  return () => { stopped = true; stopPolling(); stream?.close?.(); };
}

export default function LiveChart({ config }) {
  const SERVER = serverBaseUrl(), TRACKER = trackerBaseUrl(), ORCH = orchestratorBaseUrl();
  const containerRef = useRef(null), chartRef = useRef(null), seriesRef = useRef({}), linesRef = useRef([]), markersRef = useRef(null);
  const stockRef = useRef(null), requestRef = useRef(null), cacheRef = useRef(new Map()), armedRef = useRef(false);
  const olderRef = useRef({ loading: false, exhausted: false }), loadOlderRef = useRef(() => {}), fitKeyRef = useRef(''), alignFitRef = useRef('');
  const autoHistoryKeyRef = useRef('');
  const derivedRef = useRef(null), crossRef = useRef(null), visibleRef = useRef(null);
  // T-1051: panning/zooming re-derives the trend lines for the swings in view (the ref alone never repainted)
  const [visibleTick, setVisibleTick] = useState(0);
  const visibleTimer = useRef(null);
  const [ready, setReady] = useState(false);
  const [selection, setSelection] = useState(null);

  const [focusedLevel, setFocusedLevel] = useState(null);
  const timeSync = useMemo(() => createTimeSync(), []);   // T-1146: the chart pair shares one time window
  const pendingFocusRef = useRef(null);
  // T-1510: the bar times both panes of a pair carry (PairedChart tells the main chart; whitespace where it has no candle)
  const [alignTimes, setAlignTimes] = useState(null);
  const [range, setRange] = useState('1D');
  const [timeframe, setTimeframe] = useState('5minute');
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
  const [positions, setPositions] = useState([]);
  const [journal, setJournal] = useState(null);
  const [ideas, setIdeas] = useState([]);
  const [ideasError, setIdeasError] = useState('');
  const [indOn, setIndOn] = useState(INDICATORS_DEFAULT);
  const [groupsOn, setGroupsOn] = useState({ ...LEVEL_GROUPS_DEFAULT, mine: true });
  const [show, setShow] = useState(SHOW_DEFAULT);   // T-521 "Show:" toggles (display preference only)
  const [showTable, setShowTable] = useState(false);
  const [readout, setReadout] = useState('');
  const [stock, setStock] = useState('');
  // Keep the server render and the first browser render deterministic. Reading Date.now() in
  // the state initializer produced different chart markup during hydration on /chart.
  const [nowSec, setNowSec] = useState(0);

  // display preferences only; they never affect ideas, trades, or order state.
  const prefsLoaded = useRef(false);
  useEffect(() => {
    setIndOn(loadMergedPreference('mia.chart.v2.indicators', INDICATORS_DEFAULT));
    setGroupsOn(loadMergedPreference('mia.chart.v2.levelGroups', { ...LEVEL_GROUPS_DEFAULT, mine: true }));
    setShow(loadShow());
    prefsLoaded.current = 'loading';
  }, []);
  useEffect(() => {
    // T-1403 root cause (T-1147 Sessions switch "not remembered" on the dev server): this effect ran in the same commit
    // as the read above with the DEFAULT state and wrote it over the stored choice; a re-run of the read (React strict
    // mode, a remount) then read the defaults back. The commit that reads the preferences never writes them.
    if (prefsLoaded.current !== true) { if (prefsLoaded.current === 'loading') prefsLoaded.current = true; return; }
    try { window.localStorage.setItem('mia.chart.v2.indicators', JSON.stringify(indOn)); window.localStorage.setItem('mia.chart.v2.levelGroups', JSON.stringify(groupsOn)); } catch { /* preference only */ }
    saveShow(show);
  }, [indOn, groupsOn, show]);

  useEffect(() => {
    setNowSec(Math.floor(Date.now() / 1000));
    const t = window.setInterval(() => setNowSec(Math.floor(Date.now() / 1000)), 1000);
    return () => window.clearInterval(t);
  }, []);

  // T-1055 (owner 18 Oct: "jump to the timestamp the alert was generated to see all the details"): /chart?symbol=&kind=&at=
  // &entry=&stop=&t1=&t2=&replay= (the Backtest page's Replay a day card) opens that symbol on 5-minute candles around the
  // moment, with the replayed idea's levels drawn as REPLAY lines. Replay context only: nothing here is a live idea.
  const [replayLink, setReplayLink] = useState(null);
  const replayScrolled = useRef(false);
  const pickedDefault = useRef(false);
  useEffect(() => {
    const link = parseReplayLink(window.location.search);
    if (!link) {
      // T-1475: the quick view's "Open full chart" (/chart?trade= or ?symbol=[&exchange=]) opens on that contract
      const open = parseChartLink(window.location.search);
      if (open) { pickedDefault.current = true; setSelection(open); }
      return;
    }
    pickedDefault.current = true;
    setReplayLink(link);
    setSelection({ kind: link.kind, symbol: link.symbol });
    const days = (Date.now() / 1000 - link.at) / 86400;
    setRange(days <= 6 ? '5D' : '1M');
    setTimeframe('5minute');
  }, []);
  useEffect(() => {
    const fallback = window.setTimeout(() => { if (!pickedDefault.current) { pickedDefault.current = true; setSelection(s => s || { kind: 'index', symbol: 'NIFTY' }); } }, 4000);
    const stop = createVisibilityPoller({
      intervalMs: POSITIONS_POLL_MS,
      load: () => getJson(`${TRACKER}/api/tracker/personal/positions?status=all`).then(b => b?.items || []).catch(() => null).then(items => {
        if (items) setPositions(items);
        if (!pickedDefault.current) { pickedDefault.current = true; setSelection(s => s || defaultSelection(items || [])); }
      }),
    });
    return () => { stop(); window.clearTimeout(fallback); };
  }, [TRACKER]);

  useEffect(() => startIdeasPoll(setIdeas, { onError: error => setIdeasError(error ? 'Idea refresh failed; listed rows may be stale.' : '') }), []);

  const view = useMemo(() => resolveView(selection, positions), [selection, positions]);
  // T-1510: every chart that can be paired is: a leg or a contract (an idea's option from the Desk list, a typed or linked
  // symbol) is the main chart with its underlying on top. A plain stock or index is one pane.
  const pair = useMemo(() => {
    const own = view.trade ? pairForTrade(view.trade) : resolvePair({ symbol: view.chartSymbol, exchange: view.exchange });
    return own?.mode === 'pair' ? { ...own, main: 'contract', source: view.trade ? 'trade' : selection?.ideaId ? 'idea' : 'symbol' } : null;
  }, [view, selection?.ideaId]);
  // T-1510: the Desk's list, from the Desk's reads and the Desk's row model (desk-list.js)
  const deskMonitor = useLiveQuery({ key: ['charts-desk-monitor'], url: `${ORCH}${DESK_MONITOR_PATH}`, intervalMs: 15_000 });
  const deskHistory = useLiveQuery({ key: ['charts-desk-history'], url: `${ORCH}${DESK_HISTORY_PATH}`, intervalMs: 60_000 });
  const deskSession = useShellSession();   // the shell's one session/mode read (T-1515: one read per URL)
  const listError = ideasError || (deskMonitor.error ? `Desk list refresh failed (${deskMonitor.error}); rows may be stale.` : '');
  const tradeId = view.trade?.id || null;
  // a new fill on the selected leg (quantity, status or fill count changed) re-reads the fills at once, not after 120 s
  const tradeFills = view.trade ? `${view.trade.quantity}:${view.trade.status}:${(view.trade.fill_list || []).length}` : null;

  // Kite fills for the selected trade (trade journal: the fills the Tracker's legs are built from).
  useEffect(() => {
    if (!tradeId) { setJournal(null); return undefined; }
    return createVisibilityPoller({ intervalMs: 120_000, load: () => getJson(`${SERVER}/broker/kite/trade-journal`).then(setJournal).catch(() => setJournal({ status: 'UNAVAILABLE', items: [] })) });
  }, [SERVER, tradeId, tradeFills]);

  // ── the one chart instance ─────────────────────────────────────────────────────────────────────────────────
  // T-1510: created once the first selection is known, so the page never draws one pane and then splits it into a pair
  // (a 0.12 layout shift on load: the contract pane moved under the arriving underlying pane)
  const decided = selection !== null;
  useEffect(() => {
    if (!decided) return undefined;
    let disposed = false, cleanup = null;
    (async () => {
      let mod;
      try { mod = await import('lightweight-charts'); } catch { setError('Chart renderer (lightweight-charts) not available'); return; }
      const el = containerRef.current;
      if (disposed || !el) return;
      const { createChart, CandlestickSeries, HistogramSeries, LineSeries, createSeriesMarkers } = mod;
      const light = document.documentElement?.dataset?.theme === 'light';
      const plot = light ? '#fbfcfd' : '#12161c', text = light ? '#4a5462' : '#a9b2bf', grid = light ? '#d5dae1' : '#2b3340';
      const up = light ? '#1f5f99' : '#79b8ff', down = light ? '#944308' : '#f0883e';
      const chart = createChart(el, chartInteractionOptions({
        layout: { background: { color: plot }, textColor: text, fontFamily: "'IBM Plex Mono', ui-monospace, monospace" },
        grid: { vertLines: { color: grid }, horzLines: { color: grid } },
        // T-1510: the same price-axis width and right offset as the other pane, so one time has one x on both
        rightPriceScale: { borderColor: grid, minimumWidth: PRICE_AXIS_PX },
        timeScale: { borderColor: grid, timeVisible: true, secondsVisible: false, tickMarkFormatter: istTickFormatter, rightOffset: RIGHT_OFFSET },
        localization: { timeFormatter: t => istDateTimeLong(new Date(Number(t) * 1000), true) },
        crosshair: { mode: 1 }, width: el.clientWidth, height: el.clientHeight,
      }));
      chartRef.current = chart;
      if (pendingFocusRef.current && focusPriceScale(chart, pendingFocusRef.current)) pendingFocusRef.current = null;
      const unwire = wireChartInteraction(chart, el);
      const unTouch = wireTouchPan(chart, el);
      const s = {};
      s.candle = chart.addSeries(CandlestickSeries, { upColor: up, downColor: down, borderUpColor: up, borderDownColor: down, wickUpColor: up, wickDownColor: down }, 0);
      s.freeze = chart.addSeries(HistogramSeries, { priceScaleId: 'freeze', color: FREEZE_FILL, lastValueVisible: false, priceLineVisible: false }, 0);
      chart.priceScale('freeze').applyOptions({ visible: false, scaleMargins: { top: 0, bottom: 0 } });
      s.volume = chart.addSeries(HistogramSeries, { priceFormat: { type: 'volume' }, priceScaleId: 'volume', lastValueVisible: false, priceLineVisible: false, color: VOLUME_COLOR }, 0);
      chart.priceScale('volume').applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
      const line = createLineSeriesAdder(chart, LineSeries);
      OVERLAYS.forEach(id => { s[id] = line(INDICATORS.find(i => i.id === id).color, id === 'vwap' || id === 'supertrend' ? 2 : 1); });
      ['bb_upper', 'bb_mid', 'bb_lower'].forEach(k => { s[k] = line('#8f99a8', 1, 0, k === 'bb_mid' ? { lineStyle: 2 } : {}); });
      // T-1029: trend lines (dashed, no last-value label); drawn only through confirmed swings
      // T-1051: 2 px dashed in the palette's up / down colours, so a trend line never reads as one of the dotted levels
      s.trend_support = line('#79b8ff', 2, 0, { lineStyle: 1 }); s.trend_resist = line('#f0883e', 2, 0, { lineStyle: 1 });
      // T-1123: the session's main trend from bigger swings, solid and thicker so it reads apart from the short-term lines
      s.trend_main_support = line('#79b8ff', 3, 0, { lineStyle: 0 }); s.trend_main_resist = line('#f0883e', 3, 0, { lineStyle: 0 });
      s.volavg = chart.addSeries(LineSeries, { color: '#f2b544', lineWidth: 1, priceScaleId: 'volume', priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }, 0);
      // T-1051: pane values keep their axis number but no title (the names crowded the price axis); the chip names the pane
      PANES.forEach((id, n) => { const ind = INDICATORS.find(i => i.id === id); s[id] = line(ind.color, 1, n + 1, { lastValueVisible: true }); });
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
  const rawCandlesRef = useRef([]);
  rawCandlesRef.current = payload?.__key === key ? payload.candles || [] : [];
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
      const body = await getJson(`${SERVER}/zerodha/candles/history?${historyRequest({ symbol, exchange }, { timeframe, range })}`, controller.signal, HISTORY_TIMEOUT_MS);
      if (controller.signal.aborted) return;
      const got = Math.floor(Date.now() / 1000);
      // T-1106 (owner, live-checked 22 Oct): right after the open 1D also loads the previous session (one older page when
      // fewer than 60 bars) so EMA 20 is ready without a drag. The paired pane follows this span via historyStart (T-1309).
      let complete = body;
      if (range === '1D' && isIntraday(timeframe) && body.candles?.length > 0 && body.candles.length < 60 && autoHistoryKeyRef.current !== key) {
        autoHistoryKeyRef.current = key;
        try {
          const older = await getJson(`${SERVER}/zerodha/candles/history?${historyRequest({ symbol, exchange }, {
            timeframe, range: 'MAX', before: body.candles[0].time, days: 7,
          })}`, controller.signal, HISTORY_TIMEOUT_MS);
          if (controller.signal.aborted) return;
          if (older.candles?.length) complete = { ...body, candles: mergeCandles(older.candles, body.candles) };
        } catch {
          if (controller.signal.aborted) return;
          /* the current session remains usable if older history is unavailable */
        }
      }
      cacheRef.current.set(key, { payload: complete, receivedSec: got });
      setPayload(prev => (prev && prev.__key === key && prev.candles?.length > (complete.candles?.length || 0)
        ? { ...complete, __key: key, candles: mergeCandles(prev.candles, complete.candles) } : { ...complete, __key: key }));   // keep scrolled-back history
      retryRef.current.failures = 0;
      setReceivedSec(got); setError('');
      setNote(body.partial && body.error ? body.error : '');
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
    armedRef.current = false; olderRef.current = { loading: false, exhausted: false };
    retryRef.current.failures = 0;
    setRetryAt(null);
    const stop = createVisibilityPoller({ intervalMs: isIntraday(timeframe) ? 60_000 : 3_600_000,
      load: () => { if (retryRef.current.timer === null) fetchCandles(); } });
    return () => {
      stop(); requestRef.current?.abort();
      window.clearTimeout(retryRef.current.timer);
      retryRef.current.timer = null;
    };
  }, [ready, selection, key, timeframe, fetchCandles]);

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
  const d = useMemo(() => {
    const derived = deriveChart({ payload: payload?.__key === key ? payload : null, timeframe, nowSec, receivedSec, config, view, journal, ideas, groupsOn, visible: visibleRef.current, error });   // visibleTick (deps) re-runs this on pan / zoom
    if (replayLink && replayLink.symbol === view?.chartSymbol) derived.lines = [...(derived.lines || []), ...replayLines(replayLink)];
    if (error) derived.empty = emptyState({ error, retrySeconds: retryAt === null ? null : Math.max(0, Math.ceil(retryAt / 1000 - nowSec)) });
    // T-844 (owner 16 Oct: "it keeps showing me one candle for few mins"): until this chart's history arrives, say so;
    // never "No candles in this window", and the lone live candle is not presented as the chart
    else if (loading && !(payload && payload.__key === key)) derived.empty = { kind: 'loading', reconnect: false, text: 'Loading candle history from Kite… (the live candle shows until it arrives)' };
    if (!liveTick || liveTick.symbol !== symbol || liveTick.exchange !== (exchange || 'NSE')) {
      return derived.age?.tone === 'LIVE' ? {...derived, age: {...derived.age, tone: 'DELAYED',
        text: `${derived.age.text.replace(/^LIVE/, 'SNAPSHOT')} · waiting for ticks`}} : derived;
    }
    // T-1051 (owner 18 Oct: 'LIVE · Kite WebSocket · 2 s ago' on a Sunday): a relayed last price after the close is not
    // live. A closed or frozen market keeps the derived CLOSED / FROZEN state; only the last price is taken from the tick.
    if (derived.age?.tone === 'CLOSED' || derived.age?.tone === 'FROZEN') return { ...derived, lastPrice: liveTick.ltp };
    const priceAge = clampAge(nowSec - liveTick.received);
    const tone = liveTick.connected && priceAge < (config?.staleSeconds || 120) ? 'LIVE' : 'STALE';
    // T-1445 / T-1510: no ticking seconds on the pill; a fresh price says LIVE, a stale one its age in whole minutes; the
    // exact age is the tooltip
    const words = tone === 'LIVE' ? 'LIVE · Kite WebSocket' : `STALE · Kite WebSocket · ${coarseDuration(priceAge)}`;
    return { ...derived, lastPrice: liveTick.ltp, age: { tone, text: words, secs: priceAge,
      title: [`${priceAge} s since the last tick`, sourceClockSkewTitle(nowSec - liveTick.at)].filter(Boolean).join(' · ') } };
  },
    [payload, key, timeframe, nowSec, receivedSec, config, view, journal, ideas, groupsOn, error, retryAt, liveTick, symbol, exchange, visibleTick, replayLink]); // eslint-disable-line react-hooks/exhaustive-deps
  derivedRef.current = { ...d, timeframe, raw: payload?.__key === key ? payload.candles : [] };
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
    const frozenStyle = c => (inFreeze(c, dd.zones) ? { color: 'rgba(0,0,0,0)', borderColor: FROZEN_EDGE, wickColor: FROZEN_EDGE } : {});
    // T-1510: in a pair the main chart carries the other pane's bar times too (whitespace), so the candles line up
    s.candle.setData(withWhitespace(dd.closed, pairAlign).map(c => (c.whitespace ? { time: c.time }
      : { time: c.time, open: c.open, high: c.high, low: c.low, close: c.close, ...frozenStyle(c) })));
    s.freeze.setData(dd.closed.filter(c => inFreeze(c, dd.zones)).map(c => ({ time: c.time, value: 1 })));
    const ind = dd.indicators, other = dd.rules.other.ok;
    const put = (id, values, visible) => s[id]?.setData(visible && values ? seriesPoints(dd.closed, values) : []);
    ['ema9', 'ema20', 'ema50', 'ema200'].forEach(id => put(id, ind[id], on[id] && other));
    put('vwap', ind.vwap, on.vwap && dd.rules.vwap.ok && other);
    // Supertrend: one line coloured by side (under price = up colour, over price = down colour), never a signal.
    s.supertrend?.setData(on.supertrend && other && ind.supertrend
      ? dd.closed.flatMap((c, i) => (ind.supertrend[i] === null ? []
        : [{ time: c.time, value: ind.supertrend[i], color: ind.supertrend_dir[i] === 1 ? SUPERTREND_UP : SUPERTREND_DOWN }]))
      : []);
    put('bb_upper', ind.bb_upper, on.bb && other); put('bb_mid', ind.bb_mid, on.bb && other); put('bb_lower', ind.bb_lower, on.bb && other);
    const vol = on.volume && dd.rules.volume.ok;
    put('volavg', ind.vol_sma20, vol && other);
    s.volume.setData(vol ? dd.closed.filter(c => Number(c.volume) > 0).map(c => ({ time: c.time, value: Number(c.volume), color: VOLUME_COLOR })) : []);
    PANES.forEach(id => put(id, ind[id], on[id] && other));
    try {   // panes take space inside the fixed chart height (CLS 0)
      const panes = chart.panes();
      panes[0]?.setStretchFactor(PANES.some(id => on[id] && other) ? 3 : 1);
      PANES.forEach((id, n) => panes[n + 1]?.setStretchFactor(on[id] && other ? 1 : 0.0001));
    } catch { /* panes API absent */ }
    for (const id of ['trend_support', 'trend_resist', 'trend_main_support', 'trend_main_resist']) {
      const t = (dd.trend?.lines || []).find(l => l.id === id);
      s[id]?.setData(t ? t.points : []);
    }
    linesRef.current = paintPriceLines(s.candle, linesRef.current, dd.lines, show, dd.closed.at(-1)?.close);
    markersRef.current?.setMarkers([...drawnMarkers(dd.markers, show), ...sessionDividers(dd.closed, istDate, show, timeframe)]);
    if (fitKeyRef.current !== key && dd.closed.length) { chart.timeScale().fitContent(); fitKeyRef.current = key; }
    // T-1510: the pair's shared bar times arrive after the first paint; the first time they do, the chart fits them (else
    // it kept the window of its own bars and opened half-way into the session)
    else if (pairAlign && alignFitRef.current !== key && dd.closed.length) { chart.timeScale().fitContent(); alignFitRef.current = key; }
    if (replayLink && !replayScrolled.current && dd.closed.length && dd.closed[0].time <= replayLink.at && dd.closed.at(-1).time >= replayLink.at) {
      replayScrolled.current = true;
      try { chart.timeScale().setVisibleRange({ from: replayLink.at - 2 * 3600, to: replayLink.at + 3 * 3600 }); } catch { /* range outside the data */ }
    }
  }, [paintSig]); // eslint-disable-line react-hooks/exhaustive-deps

  // Live ticks update the forming intraday candle. Indicators and levels stay based on closed candles.
  useEffect(() => {
    const candle = liveCandle;
    const series = seriesRef.current.candle;
    const lastClosed = d.closed.at(-1);
    if (!series || !candle || (lastClosed && candle.time <= lastClosed.time)) return;
    if (![candle.open, candle.high, candle.low, candle.close].every(v => Number.isFinite(Number(v)) && v !== null)) return;   // T-1124
    try { series.update({ time: candle.time, open: candle.open, high: candle.high, low: candle.low, close: candle.close }); }
    catch { /* history refresh will restore a consistent series if ticks arrive out of order */ }
  }, [liveCandle, paintSig]);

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

  const nowMinute = Math.floor(nowSec / 60);
  const sections = useMemo(() => railModel({ desk: deskSections({ monitor: deskMonitor.data, ideas, history: deskHistory.data, session: deskSession },
    { now: (nowMinute || Math.floor(Date.now() / 60000)) * 60000 }) }), [deskMonitor.data, ideas, deskHistory.data, deskSession, nowMinute]);
  // T-1510: the other pane's idea and trade lines from the same rule as the main chart's (pairing.paneLevels). On an
  // idea's contract your open leg on it (if any) adds its MIA levels vs YOUR GTT.
  const peerRole = pair ? (pair.main === 'underlying' ? 'contract' : 'underlying') : null;
  const peerTrade = pair ? (view.trade || positions.find(p => p.status === 'OPEN' && String(p.tradingsymbol || '').toUpperCase() === pair.contract.symbol) || null) : null;
  const journalOk = journal?.status === 'AVAILABLE';
  const peerLevels = useMemo(() => (pair ? { [peerRole]: paneLevels({ role: peerRole, symbol: pair[peerRole].symbol, trade: peerTrade, fills: d.fills, journalOk, ideas }).lines } : {}),
    [pair, peerRole, peerTrade, d.fills, journalOk, ideas]);
  const selectedKey = selection ? (selection.key || (selection.kind === 'trade' ? `trade:${selection.id}` : `index:${selection.symbol}`)) : '';
  const symbolIdeas = useMemo(() => ideas.filter(i => String(i?.underlying || i?.symbol || '').toUpperCase() === String(view.ideasSymbol || view.underlying || '').toUpperCase()), [ideas, view]);
  const onSelect = it => {
    if (it.kind === 'trade') setSelection({ kind: 'trade', id: it.id, key: it.key });
    else if (it.kind === 'desk') {
      // a Desk row opens its own contract (an option idea: the option with its underlying on top) or stock
      if (!it.symbol) return;
      const exchange = String(it.exchange || '').toUpperCase();
      setSelection({ kind: 'stock', symbol: String(it.symbol).toUpperCase(), label: it.label, key: it.key, ideaId: it.ideaId || null, ...(exchange && exchange !== 'NSE' ? { exchange } : {}) });
    }
    else setSelection({ kind: 'index', symbol: it.symbol, key: it.key });
  };
  const focusLevel = useCallback(level => {
    const price = Number(level?.price);
    if (!Number.isFinite(price) || price <= 0) return;
    pendingFocusRef.current = level;
    setFocusedLevel({ price, label: `${level.title} at ${fmtPrice(price)}` });
    if (focusPriceScale(chartRef.current, level)) pendingFocusRef.current = null;
  }, []);
  const shownLines = drawnLines(d.lines, show);
  const ariaLabel = chartAriaLabel(view.title, timeframe, shownLines);

  return (
    <LiveChartView
      d={d} view={view} sections={sections} listError={listError} listLoading={!deskMonitor.data && !deskMonitor.error} selectedKey={selectedKey} range={range} timeframe={timeframe}
      liveStatus={chartStreamStatus} liveCandleTime={liveCandle?.time} staleSeconds={config?.staleSeconds ?? null}
      sessionDividerDate={(() => { const dates = [...new Set(d.closed.map(c => istDate(c.time)))]; return dates.length > 1 ? dates[0] : undefined; })()}
      trendState={(d.trend?.lines || []).map(l => `${l.id}:${l.broken ? 'broken' : 'intact'}`).join(' ') || undefined}
      indOn={indOn} groupsOn={groupsOn} show={show} shownLines={shownLines} onToggleShow={id => setShow(prev => ({ ...prev, [id]: !prev[id] }))} loading={loading} note={[replayLink && view?.chartSymbol === replayLink.symbol ? replayNote(replayLink) : '', note].filter(Boolean).join(' · ')} readout={readout} showTable={showTable} symbolIdeas={symbolIdeas}
      pair={pair} peerLevels={peerLevels} decided={decided} onFocusLevel={focusLevel} timeSync={timeSync}
      onAligned={times => setAlignTimes(prev => (prev?.key === `${key}|${pairKey}` && timesSignature(prev.times) === timesSignature(times) ? prev : { key: `${key}|${pairKey}`, times }))}
      historyStart={d.closed[0]?.time} nowMs={nowSec * 1000} marketClosed={marketShut}
      stockValue={stock} stockRef={stockRef} onStockChange={e => setStock(e.target.value)}
      onStockSubmit={e => {
        e.preventDefault();
        const sym = stock.trim().toUpperCase();
        if (!sym) return;
        // T-1510: a typed option / future symbol opens on its exchange, paired with its underlying
        const typed = resolvePair({ symbol: sym });

        setSelection({ kind: 'stock', symbol: sym, ...(typed?.mode === 'pair' ? { exchange: typed.contract.exchange } : {}) });
      }}
      onSelect={onSelect} onRange={id => { setTimeframe(tf => timeframeForRange(id, tf)); setRange(id); }} onTimeframe={tf => { setRange(r => rangeForTimeframe(tf, r)); setTimeframe(tf); }}
      onRefresh={() => fetchCandles()} onToggleTable={() => setShowTable(v => !v)}
      onToggleInd={id => setIndOn(prev => ({ ...prev, [id]: !prev[id] }))} onAllOff={() => setIndOn(Object.fromEntries(INDICATORS.map(i => [i.id, false])))}
      onToggleGroup={id => setGroupsOn(prev => ({ ...prev, [id]: !prev[id] }))}
      focusedLevel={focusedLevel?.label || ''}
      chartSlot={<div ref={containerRef} className="liveChartCanvas" role="group" aria-roledescription="chart" aria-label={ariaLabel} aria-busy={loading} style={{ width: '100%', height: '100%' }}>
        {loading && !d.closed.length && <span style={{ position: 'absolute', left: 12, top: 12 }}>Loading candles…</span>}
      </div>}
    />
  );
}
