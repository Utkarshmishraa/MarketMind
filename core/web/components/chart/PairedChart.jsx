'use client';
// T-1510 (owner 23 Oct 22:05: "chart should always show underlying and option charts together... maybe build a generic
// component for that"; 22:10: "the charts level and timeframe are not getting synced properly"): the ONE paired chart.
// Given a pair (pairing.resolvePair: option or future -> its underlying; a plain stock or index -> one pane) it draws the
// underlying on top and the contract below with:
// - ONE timeframe and range (props): every pane reads its candles through model.historyRequest and splits / builds them
//   with model.closedCandles, so both panes sit on the same bucket boundaries (1W included) and none stays on an old one;
// - ONE time window and ONE crosshair (lib/chart-time-sync.js): scroll / zoom on either moves both, hovering one shows the same time
//   on the other;
// - the same bar times on both panes (pairing.withWhitespace), so a sparse option's candles stand under the underlying's;
// - levels from ONE rule (pairing.paneLevels, passed in per role): core levels vs YOUR GTT / own stop on the contract, the
//   idea's invalidation / trigger and your invalidation on the underlying.
// A pane is either handed in (`panes[role]`: the Charts page's main chart as `node`, or candles the caller already reads)
// or reads its own history here (Kite candles via the server, the Kite stream for the forming bar). Read-only.
import {useEffect, useMemo, useRef, useState} from 'react';
import CandlesChart from '@/components/market-insight/CandlesChart';
import EmptyState from '@/components/ui/EmptyState';
import ErrorState from '@/components/ui/ErrorState';
import {serverBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {subscribeLivePricesStream} from '@/lib/api-client';
import {mergeCandles} from '@/lib/chart-history';
import {useQuery} from '@tanstack/react-query';
import {liveQueryOptions} from '@/lib/use-live-query';
import {liveBar, liveCandleNote, liveIntervalSeconds, liveOhlcText, nextLiveCandle} from './live-candle';
import {marketPhase, sessionPeriod} from '@/lib/poll-cadence';
import {CANDLE_POLL_MS, HISTORY_TIMEOUT_MS, INTERVAL_SECONDS, closeKnownMinFor, closedCandles, historyRequest, historyRetryDelay, isIntraday, nextCandleReadMs} from './model';
import {SHOW_DEFAULT} from './display';
import {useChartConfig} from './chart-config';
import {alignedTimes, levelKeys, timesSignature, withWhitespace} from './pairing';
import {cleanHistory, paneDrawing, panePrice, tickFor, withLiveCandle} from './pane-data';
import {createTimeSync} from '@/lib/chart-time-sync';
import styles from './PairedChart.module.css';

const ROLE_WORD = {underlying: 'underlying', option: 'option', future: 'future', single: ''};

/** The pane's own candle history: the toolbar's range and timeframe, back to `historyStart` when the other pane has more.
 *  T-1405 (live 29 Oct: Charts read the underlying's candles/history twice with the identical URL ~600 ms apart on load):
 *  `historyStart` (the main chart's first bar) arrives after this pane's first read and was part of the one read's key,
 *  so its arrival re-read the same range before reading the older page. The range read and the older page are two
 *  reads now: the range read never depends on `historyStart`; the older page is read once per (first bar, start). */
export function usePaneHistory({identity, range, timeframe, historyStart, enabled, given = null}) {
  const {symbol, exchange} = identity || {};
  const dataKey = `${symbol}|${exchange || ''}|${range}|${timeframe}`;
  // Charts rebuild (owner 8 Nov 2026): the Charts page hands its underlying pane the candles of its one chart view read
  // (`given`: {body, at, refetch}; body.status UNAVAILABLE + reason when that part failed), so this pane reads nothing
  const givenData = useMemo(() => (given ? {key: dataKey, candles: cleanHistory(given.body), levels: given.body?.levels || null,
    index: Boolean(given.body?.is_index), error: given.body?.status === 'UNAVAILABLE' ? given.body.reason || 'unavailable' : given.body?.error || '',
    source: given.body?.source || given.body?.provider || 'source unavailable', tailPending: given.body?.tail_pending === true} : null), [given, dataKey]);
  enabled = enabled && !given;
  // T-1510 (live f314c097: the NIFTY pane said "timed out", its read answered 503): a failed read is retried twice with
  // the Charts back-off (5 s, 10 s) before the pane says so, and the pane offers Retry; the last good candles stay drawn.
  const q = useQuery({...liveQueryOptions({key: ['paired-pane-history', symbol, exchange, range, timeframe], enabled: Boolean(enabled && symbol),
    intervalMs: 60_000, market: true, queryFn: async ({signal}) => {
      const body = await getJson(`${serverBaseUrl()}/zerodha/candles/history?${historyRequest(identity, {timeframe, range})}`, signal, HISTORY_TIMEOUT_MS);
      return {key: dataKey, candles: cleanHistory(body), levels: body?.levels || null, index: Boolean(body?.is_index), error: body?.error || '',
        source: body?.source || body?.provider || 'source unavailable', tailPending: body?.tail_pending === true};
    }}), retry: 2, retryDelay: n => historyRetryDelay(n),
    // T-3097: in session just after each whole minute, as the main chart; off-market the one slow cadence
    refetchInterval: read => (marketPhase() === 'off' ? sessionPeriod(CANDLE_POLL_MS)
      : nextCandleReadMs(timeframe, {nowMs: Date.now(), phase: marketPhase(), candles: read.state.data?.candles, tailPending: read.state.data?.tailPending}))});
  const base = givenData || (q.data && q.data.key === dataKey ? q.data : null);
  const rangeStart = base?.candles[0]?.time;
  const olderNeeded = Boolean((enabled || given) && symbol && Number.isFinite(historyStart) && Number.isFinite(rangeStart) && historyStart < rangeStart);
  // closed history before the range: read once for this first bar and start (the range read above polls the forming end)
  const older = useQuery({queryKey: ['paired-pane-older', symbol, exchange, timeframe, rangeStart, historyStart], enabled: olderNeeded,
    staleTime: Infinity, retry: 2, retryDelay: n => historyRetryDelay(n), refetchOnWindowFocus: false,
    queryFn: async ({signal}) => cleanHistory(await getJson(`${serverBaseUrl()}/zerodha/candles/history?${historyRequest(identity, {timeframe, range: 'MAX',
      before: rangeStart, days: Math.max(1, Math.ceil((rangeStart - historyStart) / 86400))})}`, signal, HISTORY_TIMEOUT_MS))});
  const olderCandles = olderNeeded ? older.data : null;
  // the older page joins the range's candles (an older page that failed leaves the range drawn, as the main chart does)
  const merged = useMemo(() => (base && olderCandles?.length ? {...base, candles: mergeCandles(olderCandles, base.candles)} : base), [base, olderCandles]);
  if (given) {
    const data = merged;
    return {data, loading: false, error: data.error, refreshError: given.refreshError || '', retrying: false, refetch: given.refetch, at: given.at || null};
  }
  const error = q.error ? q.error.message || 'unavailable' : '';
  const data = merged;
  return {data, loading: !data && !error, error: data ? data.error : error, refreshError: data ? error : '',
    retrying: q.isFetching && q.failureCount > 0, refetch: () => q.refetch(), at: q.dataUpdatedAt || null};
}

/** T-1107: the forming bar of this pane from the same Kite stream as the main chart (day and week take none). */
function useLiveBar({identity, timeframe, staleSeconds, historyRef}) {
  const {symbol, exchange} = identity || {};
  const [live, setLive] = useState({candle: null, tick: null});
  const liveSeconds = liveIntervalSeconds(timeframe);
  useEffect(() => {
    setLive({candle: null, tick: null});
    if (!symbol || !liveSeconds) return undefined;
    const market = exchange || 'NSE';
    let active = true;
    const subscription = subscribeLivePricesStream(packet => {
      if (!active) return;
      const tick = tickFor(packet, symbol, market, staleSeconds ?? 0);
      if (!tick) return;
      setLive(prev => ({candle: nextLiveCandle(prev.candle, tick, liveSeconds, historyRef.current), tick}));
    }, [`${market}:${symbol}`]);
    return () => { active = false; subscription.close(); };
  }, [symbol, exchange, liveSeconds, staleSeconds, historyRef]);
  return live;
}

const ORDER = {underlying: 0, contract: 1, single: 0};

function PaneFrame({role, identity, word, under, title, timeframe, range, closed, lines, live, liveOhlc, bars, overlays, meta, children, compact, trend}) {
  return (
    <section className={styles.pane} style={{order: ORDER[role]}} aria-label={role === 'underlying' ? 'Underlying chart' : role === 'single' ? 'Price chart' : 'Contract chart'}
      data-testid={`paired-chart-${role}`} data-pane={role} data-symbol={identity?.symbol} data-timeframe={timeframe} data-range={range}
      data-candle-count={closed.length} data-first-candle={closed[0]?.time ?? undefined} data-last-candle={closed.at(-1)?.time ?? undefined}
      data-bars={bars.length} data-last-bar={bars.at(-1)?.time ?? undefined} data-levels={lines.length} data-level-keys={levelKeys(lines)} data-overlays={overlays}
      data-live-candle={live || undefined} data-live-ohlc={liveOhlc} data-compact={compact ? 'true' : undefined}
      data-trend={trend || undefined}>
      {/* the unit of the price axis is named (dataviz review 23 Oct: premium in ₹, an index in points, a stock in ₹) */}
      {/* T-2340 (owner 29 Oct: "options name is getting hidden on top"): the pane's title names its contract and, on the
          contract pane, its underlying; it wraps and is never cut (PairedChart.module.css .head) */}
      {role !== 'single' || title ? <h2 className={styles.head} data-testid="paired-chart-title">{title || identity?.label}{word ? <span className={styles.word}> · {word}</span> : null}
        {under ? <span className={styles.word} data-testid="paired-chart-under"> · on {under}</span> : null}
        <span className={styles.word} data-testid="paired-chart-unit"> · {identity?.index ? 'index points' : '₹'}</span></h2> : null}
      {meta}
      {children}
    </section>
  );
}

/** A pane that reads its own candles (the other pane of the Charts page, either pane of the quick view). */
function LoadedPane({role, identity, word, under, title, range, timeframe, historyStart, staleSeconds, times, nowMs, marketClosed, own,
  indOn, groupsOn, show, timeSync, align, onTimes, paneHeight, compact, given = null}) {
  const hist = usePaneHistory({identity, range, timeframe, historyStart, enabled: true, given});
  const nowSec = Math.floor((nowMs ?? Date.now()) / 1000);
  const closeKnownMin = closeKnownMinFor(identity?.freezeKind ?? null, times);
  const schedule = useChartConfig()?.schedule ?? null;   // T-3990: the same forming-week rule as the main pane
  const closed = useMemo(() => (hist.data ? closedCandles(hist.data.candles, timeframe, nowSec, {closeKnownMin, schedule, freezeKind: identity?.freezeKind ?? null}).closed : []),
    // the minute clock only matters when a bar closes; nowSec / 60 keeps this from re-running every second
    [hist.data, timeframe, Math.floor(nowSec / 60), closeKnownMin, schedule]); // eslint-disable-line react-hooks/exhaustive-deps
  // T-1452: the live bar starts from the read's forming bar (its open / high / low), so the stream gets the whole history
  const historyRef = useRef([]);
  historyRef.current = hist.data?.candles || [];
  const live = useLiveBar({identity, timeframe, staleSeconds, historyRef});
  const sig = timesSignature(closed.map(c => c.time));
  useEffect(() => { onTimes(role, closed.map(c => c.time)); }, [sig, role]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => onTimes(role, null), [role]); // eslint-disable-line react-hooks/exhaustive-deps
  // T-3219: the underlying pane of a pair draws the trend lines (the option premium pane never does: T-3171), through the
  // forming bar as the main chart does (the week bar takes none); the quick view passes no toolbar, so draws none
  const trendOn = role === 'underlying' && Boolean(groupsOn?.trend);
  const formingTime = timeframe !== 'week' && hist.data?.candles?.length && hist.data.candles.at(-1).time > (closed.at(-1)?.time ?? -Infinity)
    ? Number(hist.data.candles.at(-1).time) : null;
  const drawn = useMemo(() => paneDrawing(closed, hist.data?.levels, {indOn: indOn || {}, groupsOn: groupsOn || {}, show: show || SHOW_DEFAULT,
    index: Boolean(hist.data?.index || identity?.index), own, trendOn, currentTime: formingTime, daily: !isIntraday(timeframe)}),
  [closed, hist.data, indOn, groupsOn, show, own, identity, trendOn, formingTime, timeframe]);
  const trendState = (drawn.trend?.lines || []).map(l => `${l.id}:${l.broken ? 'broken' : 'intact'}`).join(' ');
  const drawnLive = useMemo(() => liveBar(live.candle, hist.data?.candles), [live.candle, hist.data]);   // T-1452
  const shown = useMemo(() => withWhitespace(withLiveCandle(closed, drawnLive), align), [closed, drawnLive, align]);
  const price = panePrice({tick: live.tick, lastCandle: closed.at(-1) || null, intervalS: INTERVAL_SECONDS[timeframe] || 300,
    source: hist.data?.source, nowMs: nowMs ?? Date.now(), staleSeconds, closed: marketClosed});
  // T-2564: a failed read is the shared error state (what, last good time, Retry of this pane's read only; the raw error
  // under Details); a failed refresh over drawn candles says so in words (the raw error in its tooltip)
  const liveNote = liveCandleNote(live.tick, liveIntervalSeconds(timeframe));   // T-3142: no session answer, no forming candle
  const meta = hist.error && !hist.loading ? (
    <div className={styles.meta} data-testid="paired-chart-meta" data-state="error">
      <ErrorState what={`the ${identity.label} candles`} lastGood={hist.at} onRetry={hist.refetch} detail={hist.error} />
    </div>
  ) : (
    <p className={styles.meta} data-testid="paired-chart-meta" data-state={hist.loading ? 'loading' : price.state}
      title={price.exact || undefined}>
      {hist.loading ? (hist.retrying ? 'Loading candles… (retrying)' : 'Loading candles…') : <>
        <b className={styles.ltp}>{price.text}</b> <span>{price.source}</span>
        {price.chip ? <span className="ui-age" data-state={price.state} data-testid="paired-chart-age"> {price.chip}</span> : null}</>}
      {hist.refreshError ? <span data-stale="true" title={hist.refreshError}>{' · refresh failed · showing the last candles read '}
        <button type="button" className={styles.retry} onClick={hist.refetch} data-testid="paired-chart-retry">Retry</button></span> : null}
      {liveNote ? <span data-testid="paired-chart-live-note"> · {liveNote}</span> : null}
    </p>
  );
  return (
    <PaneFrame role={role} identity={identity} word={word} under={under} title={title} timeframe={timeframe} range={range} closed={closed} lines={drawn.lines}
      live={live.candle?.time} liveOhlc={liveOhlcText(drawnLive)} bars={withWhitespace(closed, align)} overlays={drawn.overlays.length} meta={meta} compact={compact}
      trend={trendState}>
      {shown.length ? <CandlesChart candles={shown} contractKey={`paired:${role}:${identity.symbol}|${identity.exchange || ''}|${range}|${timeframe}`}
        height={paneHeight === 'fill' ? '100%' : paneHeight} volume={!compact} label={`${identity.label} candles`} overlays={drawn.overlays} lines={drawn.lines} markers={drawn.markers} timeSync={timeSync} />
        : !hist.loading && !hist.error ? <EmptyState title="No candles in this range" reason="A candle shows once its time has traded. Pick a longer range to see older candles." today /> : null}
    </PaneFrame>
  );
}

/** A pane whose candles the caller reads (the quick view's contract): drawn with the shared bar times and lines. */
function GivenPane({role, identity, word, under, title, range, timeframe, spec, timeSync, align, onTimes, paneHeight, compact}) {
  const closed = spec.closed || [];
  const sig = timesSignature(closed.map(c => c.time));
  useEffect(() => { onTimes(role, closed.map(c => c.time)); }, [sig, role]); // eslint-disable-line react-hooks/exhaustive-deps
  const shown = useMemo(() => withWhitespace(spec.candles || closed, align), [spec.candles, closed, align]);
  const lines = spec.lines || [];
  return (
    <PaneFrame role={role} identity={identity} word={word} under={under} title={title} timeframe={timeframe} range={range} closed={closed} lines={lines}
      live={spec.liveTime} bars={withWhitespace(closed, align)} overlays={(spec.overlays || []).length} meta={spec.meta} compact={compact}>
      {shown.length ? <CandlesChart candles={shown} contractKey={`paired:${role}:${spec.key || identity.symbol}|${range}|${timeframe}`} height={paneHeight === 'fill' ? '100%' : paneHeight}
        volume={!compact} label={spec.label || `${identity.label} candles`} lines={lines} overlays={spec.overlays || null} timeSync={timeSync} />
        : spec.error ? <ErrorState {...spec.error} /> : spec.empty ? <EmptyState {...spec.empty} /> : <p className={styles.state} role="status">{spec.emptyText || 'Loading candles…'}</p>}
    </PaneFrame>
  );
}

/**
 * Props: pair (pairing.resolvePair), range, timeframe, panes ({underlying?, contract?, single?}: a handed-in pane is
 * {node, closed, lines} (the Charts page's main chart; it is told the shared bar times through onAligned) or {closed,
 * candles, lines, meta} (candles the caller reads); a role without one reads its own), levels ({underlying, contract}:
 * pairing.paneLevels lines for the panes read here), historyStart, times (session times), nowMs, staleSeconds,
 * marketClosed, indOn / groupsOn / show (the Charts toolbar), words ({underlying, contract}: the pane titles' second
 * word), paneHeight ('fill' | px), compact, timeSync (the caller's, when its own chart is one of the panes).
 */
export default function PairedChart({pair, range = '1D', timeframe = '5minute', panes = {}, levels = {}, historyStart = null, times = null,
  nowMs = null, staleSeconds = null, marketClosed = false, indOn = null, groupsOn = null, show = null, words = {}, paneHeight = 'fill',
  compact = false, timeSync = null, testId = 'paired-chart'}) {
  const ownSync = useMemo(() => createTimeSync(), []);
  const sync = timeSync || ownSync;
  const [peerTimes, setPeerTimes] = useState({});
  const onTimes = useRef((role, list) => setPeerTimes(prev => {
    const next = {...prev};
    if (list === null) delete next[role]; else next[role] = list;
    return timesSignature(prev[role]) === timesSignature(next[role]) && (role in prev) === (role in next) ? prev : next;
  })).current;
  const mode = pair?.mode || 'single';
  const roles = mode === 'pair' ? ['underlying', 'contract'] : ['single'];
  // handed-in panes report their own times here, read ones through onTimes
  const handedTimes = roles.map(r => (panes[r]?.node ? (panes[r].closed || []).map(c => c.time) : null));
  const handedSig = handedTimes.map(timesSignature).join('/');
  const allTimes = roles.map((r, i) => handedTimes[i] || peerTimes[r] || []);
  const allSig = allTimes.map(timesSignature).join('/');
  const align = useMemo(() => (mode === 'pair' ? alignedTimes(...allTimes.map(ts => ts.map(time => ({time})))) : null),
    [mode, allSig]); // eslint-disable-line react-hooks/exhaustive-deps
  const alignSig = timesSignature(align);
  useEffect(() => {
    for (const r of roles) panes[r]?.onAligned?.(align);
  }, [alignSig, handedSig]); // eslint-disable-line react-hooks/exhaustive-deps
  // a new range or timeframe is a new window: the pair forgets the old one (the leading chart fits the new candles)
  useEffect(() => { if (!timeSync) ownSync.reset(); }, [range, timeframe, pair?.underlying?.symbol, pair?.contract?.symbol, timeSync, ownSync]);

  const identityOf = r => (r === 'single' ? pair?.single : pair?.[r]);
  const underOf = r => (r === 'contract' ? pair?.underlying?.label || pair?.underlying?.symbol || null : null);
  const wordOf = r => words[r] ?? (r === 'underlying' ? ROLE_WORD.underlying : r === 'contract' ? ROLE_WORD[pair?.contract?.kind] || 'contract' : '');
  return (
    <div className={styles.root} data-testid={testId} data-mode={mode} data-timeframe={timeframe} data-range={range}
      data-bars={align ? align.length : undefined} data-compact={compact ? 'true' : undefined}>
      {/* a handed-in chart (the Charts page's one chart instance) is always the first child with the same key, so moving
          between one pane and a pair, or between pairs, never remounts it; CSS order puts the underlying on top */}
      {[...roles].sort((a, b) => Number(!panes[a]?.node) - Number(!panes[b]?.node)).map(r => {
        const identity = identityOf(r);
        const spec = panes[r];
        if (!identity) return null;
        if (spec?.node) {
          const closed = spec.closed || [];
          return (
            <PaneFrame key="main" role={r} identity={identity} word={wordOf(r)} under={underOf(r)} title={spec.title} timeframe={timeframe} range={range} closed={closed}
              lines={spec.lines || []} live={spec.liveTime} bars={withWhitespace(closed, align)}
              overlays={spec.overlays} meta={spec.meta} compact={compact}>
              {spec.node}
            </PaneFrame>
          );
        }
        if (spec && !spec.history) return <GivenPane key={r} role={r} identity={identity} word={wordOf(r)} under={underOf(r)} title={spec.title} range={range} timeframe={timeframe}
          spec={spec} timeSync={sync} align={align} onTimes={onTimes} paneHeight={paneHeight} compact={compact} />;
        return <LoadedPane key={`${r}:${identity.symbol}`} role={r} identity={identity} word={wordOf(r)} under={underOf(r)} range={range} timeframe={timeframe}
          historyStart={historyStart} staleSeconds={staleSeconds} times={times} nowMs={nowMs} marketClosed={marketClosed} own={levels[r] || []}
          indOn={indOn} groupsOn={groupsOn} show={show} timeSync={sync} align={align} onTimes={onTimes} paneHeight={paneHeight} compact={compact}
          given={spec?.history || null} />;
      })}
    </div>
  );
}
