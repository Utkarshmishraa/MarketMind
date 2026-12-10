'use client';
// The Charts page (owner 8 Nov 2026 rebuild): ONE prepared read per chart view (./use-chart-view: candles, the pair's
// underlying, the ideas on this chart, your fills, OI when asked), the live candle from the price stream
// (./use-live-tick), one chart instance (./use-chart-canvas), the left menu (./rail-model) and the view (./ChartsView).
// Opens on a link's chart, else the chart you looked at last on this browser, else NIFTY: never waits on another read.
// Read-only: no order code, nothing here is a buy or sell signal.
import {Suspense, useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {useSearchParams} from 'next/navigation';
import {useQuery} from '@tanstack/react-query';
import {useDataset} from '@/hooks/query-core';
import {useMarketIndices} from '@/hooks/useMarketIndices';
import {useAgeNow} from '@/components/ui/use-now';
import {researchFiredQuery} from '@/components/backtesting/research-loop-read';
import {useShellSession} from '@/lib/shell-session';
import {CHART_DEFAULT, chooseRange, chooseTimeframe, ideasOnChart, rangeForTimeframe} from '@/lib/chart-history';
import {chainLink, chartLinkSearch, chartLinkTimeframe, drawnLines, parseChartLink, replayLines, replayNote} from './display';
import {parseAlertChartLink} from '@/lib/alert-chart-link';
import {chartToggleDefaults, flipToggle, readChartToggles, writeChartToggles} from './toolbar-model';
import {oiAsked, oiOverlay, oiSymbol} from './oi-levels';
import {useChartConfig} from './chart-config';
import {chartNow, deriveChart} from './derive';
import {chartAriaLabel, istDate, resolveView} from './model';
import {pairForTrade, paneLevels, resolvePair, timesSignature} from './pairing';
import {createTimeSync} from '@/lib/chart-time-sync';
import {liveBar, liveCandleNote, liveIntervalSeconds, liveOhlcText} from './live-candle';
import {useWatchList} from './use-watch-list';   // T-3758: your watch list lives on the server
import {indexPicks, positionsOnUnderlying, railSections, railSelection, selectionKey} from './rail-model';
import {listLevelLines} from '@/lib/chart-evening-lists';
import {useNextUp, useSectorMap, useWatchlistLive} from '@/components/dashboard/useDashboardData';
import {partProblem, useChartView} from './use-chart-view';
import {useLiveTick} from './use-live-tick';
import {VWAP_LINE_STYLE, useChartCanvas} from './use-chart-canvas';
import {ChartZoom} from './ChartZoom';
import {ChartsView} from './ChartsView';

const LAST_KEY = 'marketmind.chart.last.v1';
const NO_LINES = Object.freeze([]);
const NO_CONFIG = Object.freeze({});
const store = {
  read: key => { try { return JSON.parse(window.localStorage.getItem(key) || 'null'); } catch { return null; } },
  write: (key, value) => { try { window.localStorage.setItem(key, JSON.stringify(value)); } catch { /* a private window: not remembered */ } },
};

/** The chart a page opens on: an alert link, a chart link, the last chart on this browser, else NIFTY. Pure. */
export function openingChart(search, last) {
  const link = parseAlertChartLink(search);
  if (link) {
    const days = (Date.now() / 1000 - link.at) / 86400;
    return {replay: link, timeframe: link.timeframe, range: rangeForTimeframe(link.timeframe, days <= 6 ? '5D' : '1M'),
      selection: link.contract ? {kind: 'stock', symbol: link.contract, exchange: link.exchange || 'NFO'} : {kind: link.kind, symbol: link.symbol}};
  }
  const tf = chartLinkTimeframe(search);
  const open = parseChartLink(search) || (last && typeof last === 'object' && last.symbol ? last : null) || {kind: 'index', symbol: 'NIFTY'};
  return {replay: null, selection: open, ...(tf ? {timeframe: tf, range: rangeForTimeframe(tf, CHART_DEFAULT.range)} : {})};
}

/** T-4279 (live review 20 Nov 2026: a click on 'NIFTY Next 50' in the header strip changed the address, the chart stayed Bank
 *  NIFTY): the chart an address asks for when it is not the one already shown, else null. Page and address never disagree. Pure. */
export function selectionFromAddress(search, selection) {
  const link = parseChartLink(search);
  return link && chartLinkSearch(link) !== chartLinkSearch(selection) ? link : null;
}

/** The address's query after mount; its own Suspense boundary keeps the page static (as the shell's SearchReader does). */
function AddressReader({onAddress}) {
  const params = useSearchParams();
  const key = params ? params.toString() : '';
  useEffect(() => { onAddress(key); }, [key, onAddress]);
  return null;
}

export default function ChartsPage({config: given = null}) {
  const fromContext = useChartConfig();
  const [addressKey, setAddressKey] = useState(null);   // the address's query once read (null: not yet)
  const addressSeen = useRef(null), shown = useRef(null);
  const config = given ?? fromContext ?? NO_CONFIG;
  const [selection, setSelection] = useState(null);
  const [replayLink, setReplayLink] = useState(null);
  const [range, setRange] = useState(CHART_DEFAULT.range);
  const [timeframe, setTimeframe] = useState(CHART_DEFAULT.timeframe);
  const [switchNote, setSwitchNote] = useState('');   // T-3987: what a Range / Candle choice changed in the other select
  const [toggles, setToggles] = useState(chartToggleDefaults);
  const watch = useWatchList();
  const [showTable, setShowTable] = useState(false);
  const [stock, setStock] = useState('');
  const [visible, setVisible] = useState(null);
  const [alignTimes, setAlignTimes] = useState(null);
  const [canvasError, setCanvasError] = useState('');
  const stockRef = useRef(null), prefsRead = useRef(false);
  const timeSync = useMemo(() => createTimeSync(), []);
  const {indOn, groupsOn, show, oiOn} = toggles;

  useEffect(() => {   // the browser's own choices, read once after mount (no hydration mismatch)
    const first = openingChart(window.location.search, store.read(LAST_KEY));
    setSelection(first.selection); setReplayLink(first.replay);
    if (first.timeframe) { setTimeframe(first.timeframe); setRange(first.range); }
    setToggles(readChartToggles(window.localStorage));
    prefsRead.current = true;
  }, []);
  shown.current = selection;
  useEffect(() => {   // T-4279: a link to another chart while this page is open (the header's index rows) opens that chart
    if (addressKey === null) return;
    const first = addressSeen.current === null;
    addressSeen.current = addressKey;
    if (first || !prefsRead.current) return;
    const next = selectionFromAddress(`?${addressKey}`, shown.current);
    if (next) { setSelection(next); setReplayLink(null); }
  }, [addressKey]);
  useEffect(() => { if (prefsRead.current) writeChartToggles(window.localStorage, toggles); }, [toggles]);
  useEffect(() => { if (selection && !replayLink) store.write(LAST_KEY, selection); }, [selection, replayLink]);
  useEffect(() => {   // Ctrl K finds a symbol
    const onKey = e => { if ((e.ctrlKey || e.metaKey) && String(e.key).toLowerCase() === 'k') { e.preventDefault(); stockRef.current?.focus(); } };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  const ageNow = useAgeNow();
  const [, setClockRead] = useState(0);
  const minuteSec = ageNow === null ? 0 : Math.floor(ageNow / 1000);
  const nowSec = ageNow === null ? 0 : Math.max(minuteSec, Math.floor(Date.now() / 1000));
  const positionsRead = useDataset('personalPositions');
  const positions = useMemo(() => positionsRead.data?.items || [], [positionsRead.data]);
  const planRead = useDataset('premarketPlan');
  // owner 12 Nov 2026: the list rows' sector and live price (the Dashboard's reads: one shared poll each)
  const sectorMap = useSectorMap();
  const listLive = useWatchlistLive(planRead.data?.tomorrow_watchlist, 60_000);
  const nextUp = useNextUp();
  const loopRead = useQuery(researchFiredQuery());
  const tickers = useDataset('stockList');
  const session = useShellSession();

  const view = useMemo(() => resolveView(selection, positions), [selection, positions]);
  const pair = useMemo(() => {
    const own = view.trade ? pairForTrade(view.trade) : resolvePair({symbol: view.chartSymbol, exchange: view.exchange});
    return own?.mode === 'pair' ? {...own, main: 'contract', source: selection?.kind === 'trade' ? 'trade' : 'symbol'} : null;
  }, [view, selection?.kind]);
  const oiSym = oiSymbol(view, pair);
  const oiWanted = Boolean(oiAsked(oiSym, oiOn));
  const read = useChartView({view, pair, timeframe, range, oi: oiAsked(oiSym, oiOn), mine: selection?.kind === 'trade', enabled: Boolean(selection)});
  const historyRef = useRef([]);
  historyRef.current = read.chart?.candles || [];
  const live = useLiveTick({symbol: view.chartSymbol, exchange: view.exchange, timeframe, staleSeconds: config?.staleSeconds, historyRef, enabled: Boolean(selection)});
  const drawnLive = useMemo(() => liveBar(live.candle, read.chart?.candles || []), [live.candle, read.chart]);

  const journal = read.journal ? {status: read.journal.status, items: read.journal.items || []} : null;
  const ideas = useMemo(() => read.alerts?.items || [], [read.alerts]);
  const oiProblem = read.oi && read.oi.status !== 'AVAILABLE' ? read.oi.reason || 'could not be read' : '';
  const oi = useMemo(() => oiOverlay(oiWanted ? read.oi?.body || null : null, {on: oiOn, symbol: oiSym, nowMs: minuteSec * 1000,
    staleAfterS: config?.staleSeconds ?? null, error: oiProblem}), [oiWanted, read.oi, oiProblem, oiOn, oiSym, minuteSec, config?.staleSeconds]);
  const replayOn = replayLink && replayLink.chartSymbol === view.chartSymbol ? replayLink : null;
  const error = read.error || canvasError;
  const base = useMemo(() => {
    const derived = deriveChart({payload: read.chart, timeframe, nowSec: minuteSec, receivedSec: read.receivedSec, config, view, journal, ideas,
      recordId: selection?.ideaId ?? null, groupsOn, visible, error, range});
    const extra = [...(replayOn ? replayLines(replayOn) : []), ...(pair ? NO_LINES : [...oi.lines, ...listLevelLines(selection)])];
    return extra.length ? {...derived, lines: [...derived.lines, ...extra]} : derived;
  }, [read.chart, timeframe, minuteSec, read.receivedSec, config, view, read.journal, ideas, selection?.ideaId, groupsOn, visible, error, range, replayOn, pair, oi.lines, selection?.levels]); // eslint-disable-line react-hooks/exhaustive-deps
  const d = useMemo(() => chartNow(base, {nowSec, config, view, liveTick: live.tick, symbol: view.chartSymbol, exchange: view.exchange || '', error,
    retryAt: read.retryAt, loaded: Boolean(read.chart)}), [base, nowSec, config, view, live.tick, error, read.retryAt, read.chart]);
  useEffect(() => {   // the second a live price turns stale, and every second while a retry countdown shows
    if (read.retryAt !== null) { const t = window.setInterval(() => setClockRead(Date.now()), 1000); return () => window.clearInterval(t); }
    if (!Number.isFinite(d.staleAt)) return undefined;
    const t = window.setTimeout(() => setClockRead(Date.now()), Math.max(0, d.staleAt * 1000 - Date.now()) + 50);
    return () => window.clearTimeout(t);
  }, [d.staleAt, read.retryAt]);

  const indexFeed = useMarketIndices(60_000, Boolean(d.indexSeries)).data ?? null;   // the header strip's own read, for the index's close

  const pairKey = pair ? `${pair.underlying.symbol}|${pair.contract.symbol}` : '';
  const pairAlign = pair && alignTimes?.key === `${read.key}|${pairKey}` ? alignTimes.times : null;
  const canvas = useChartCanvas({decided: selection !== null, timeSync, d, drawnLive, pairAlign, alignSig: timesSignature(pairAlign), indOn, show, groupsOn,
    viewKey: read.key, timeframe, rangeStart: d.shownFrom ?? read.chart?.range_start ?? null, replayLink: replayOn, onOlder: read.loadOlder, onError: setCanvasError, onVisible: setVisible});

  const today = istDate(nowSec || Math.floor(Date.now() / 1000));
  const sections = useMemo(() => railSections({positions, positionsLoading: !positionsRead.data && !positionsRead.error,
    positionsError: positionsRead.error ? positionsRead.error.message || 'unavailable' : '', today, watch: watch.items,
    plan: planRead.data, planError: Boolean(planRead.error), loop: loopRead.data, loopError: Boolean(loopRead.error),
    live: listLive, sectorOf: sym => sectorMap.get(sym) || '', nextUp: nextUp.data, nextUpError: Boolean(nextUp.error)}),
  [positions, positionsRead.data, positionsRead.error, today, watch.items, planRead.data, planRead.error, loopRead.data, loopRead.error, listLive, sectorMap, nextUp.data, nextUp.error]);
  // no leg linked to this chart: once the positions answered, the open legs on the same underlying (null until then)
  const samePositions = useMemo(() => (view.trade || !positionsRead.data ? null : positionsOnUnderlying(view, positions)), [view, positionsRead.data, positions]);
  const peerTrade = pair ? (view.trade || positions.find(p => p.status === 'OPEN' && String(p.tradingsymbol || '').toUpperCase() === pair.contract.symbol) || null) : null;
  const journalOk = journal?.status === 'AVAILABLE';
  const peerLevels = useMemo(() => (pair ? {underlying: [...paneLevels({role: 'underlying', symbol: pair.underlying.symbol, trade: peerTrade, fills: d.fills, journalOk,
    ideas, recordId: selection?.ideaId ?? null}).lines, ...oi.lines, ...listLevelLines(selection)]} : {}), [pair, peerTrade, d.fills, journalOk, ideas, selection?.ideaId, oi.lines, selection]);
  const underlyingHistory = useMemo(() => (read.underlying ? {body: read.underlying, at: read.receivedSec ? read.receivedSec * 1000 : null, refetch: read.refetch,
    refreshError: read.refreshError} : null), [read.underlying, read.receivedSec, read.refetch, read.refreshError]);

  // T-3998 (live 17 Nov: Bank NIFTY pressed, the address stayed ?symbol=NIFTY, so a reload or a shared link opened NIFTY):
  // every chosen chart is written into the address, the same link parseChartLink reads
  const choose = next => {
    if (!next) return;
    setSelection(next); setReplayLink(null);
    try { window.history.replaceState(window.history.state, '', `${window.location.pathname}${chartLinkSearch(next)}`); } catch { /* the address stays */ }
  };
  const watchItem = selection && !view.trade && selection.kind !== 'trade' ? {kind: selection.kind === 'index' ? 'index' : 'stock', symbol: view.chartSymbol,
    label: view.title, ...(view.exchange ? {exchange: view.exchange} : {})} : null;
  const onAligned = useCallback(times => setAlignTimes(prev => (prev?.key === `${read.key}|${pairKey}` && timesSignature(prev.times) === timesSignature(times)
    ? prev : {key: `${read.key}|${pairKey}`, times})), [read.key, pairKey]);
  const shownLines = drawnLines(d.lines, show);
  const selectedLive = live.tick?.symbol === view.chartSymbol && live.tick?.exchange === (view.exchange || 'NSE') ? live.tick : null;
  const marketShut = d.age?.tone === 'CLOSED' || d.age?.tone === 'FROZEN';
  const streamStatus = selectedLive && marketShut ? 'MARKET CLOSED' : selectedLive
    ? (!selectedLive.connected ? 'DISCONNECTED' : nowSec - selectedLive.received >= (config?.staleSeconds || 120) ? 'STALE' : 'LIVE') : live.status;
  const dates = [...new Set(d.closed.map(c => istDate(c.time)))];

  return (<>
    <Suspense fallback={null}><AddressReader onAddress={setAddressKey} /></Suspense>
    <ChartsView indexFeed={indexFeed} d={d} view={view} sections={sections} selectedKey={selectionKey(selection)} range={range} timeframe={timeframe}
      liveStatus={streamStatus} liveCandleTime={live.candle?.time} liveOhlc={liveOhlcText(drawnLive)} staleSeconds={config?.staleSeconds ?? null}
      sessionDividerDate={dates.length > 1 ? dates[0] : undefined} trendState={(d.trend?.lines || []).map(l => `${l.id}:${l.broken ? 'broken' : 'intact'}`).join(' ') || undefined}
      indOn={indOn} groupsOn={groupsOn} show={show} shownLines={shownLines} onToggle={b => setToggles(prev => flipToggle(prev, b.kind, b.id))} oiOn={oiOn} oiSymbol={oiSym} oi={oi}
      loading={read.loading} behind={{detail: read.refreshError || read.chart?.error || '', reason: read.refreshError ? 'the last read failed' : read.fetching ? 'reading them now' : read.chart?.error ? 'the server could not read them' : read.chart?.today_missing ? 'the server is still reading them' : ''}} painted={canvas.painted} readout={canvas.readout} showTable={showTable}
      note={[replayOn ? replayNote(replayOn) : '', read.olderNote, read.chart?.partial && read.chart?.error ? read.chart.error : '',
        read.refreshError ? `Refresh failed (${read.refreshError}); showing the last answer.` : '', liveCandleNote(selectedLive, liveIntervalSeconds(timeframe), session)].filter(Boolean).join(' · ')}
      samePositions={samePositions} positionsProblem={positionsRead.error ? positionsRead.error.message || 'no answer' : ''} symbolIdeas={ideasOnChart(ideas, view)} symbolIdeasLoading={read.loading && !read.body && !read.error} ideasProblem={partProblem(read.alerts, 'Ideas')}
      journalProblem={partProblem(read.journal, 'Fills')} fills={d.fills} pair={pair} peerLevels={peerLevels} underlyingHistory={underlyingHistory}
      decided={selection !== null} onFocusLevel={canvas.focusLevel} timeSync={timeSync} onAligned={onAligned} historyStart={d.closed[0]?.time}
      nowMs={nowSec * 1000} marketClosed={marketShut} indices={indexPicks()} stockValue={stock} stockRef={stockRef}
      onStockChange={e => setStock(e.target.value)} onStockClear={() => setStock('')} stockChoices={tickers.data?.items || []} stockListLoading={tickers.isLoading}
      stockListError={tickers.error ? {what: 'the stock list', detail: tickers.error?.message || 'unavailable', at: tickers.dataUpdatedAt || null, retry: () => tickers.refetch()} : null}
      onStockPick={sym => { setStock(''); choose({kind: 'stock', symbol: sym}); }} currentWatchItem={watchItem} manualWatchMessage={watch.message}
      onAddCurrentToWatch={() => watchItem && watch.add(watchItem)}
      onRemoveFromWatch={key => watch.remove(key)}
      onStockSubmit={e => {
        e.preventDefault();
        const sym = stock.trim().toUpperCase();
        if (!sym) return;
        const typed = resolvePair({symbol: sym});   // a typed option / future opens on its exchange, with its underlying
        setStock('');
        choose({kind: 'stock', symbol: sym, ...(typed?.mode === 'pair' ? {exchange: typed.contract.exchange} : {})});
      }}
      onSelect={it => choose(railSelection(it))} onRange={id => { const next = chooseRange(id, timeframe); setTimeframe(next.timeframe); setRange(next.range); setSwitchNote(next.note); }}
      onTimeframe={tf => { const next = chooseTimeframe(tf, range); setRange(next.range); setTimeframe(next.timeframe); setSwitchNote(next.note); }} switchNote={switchNote}
      chainLink={chainLink(view)} onRefresh={() => read.refetch()} onToggleTable={() => setShowTable(v => !v)}
      focusedLevel={canvas.focusedLevel?.label || ''}
      chartSlot={<div ref={canvas.containerRef} className="liveChartCanvas" data-testid="live-chart-canvas" data-vwap-line-style={VWAP_LINE_STYLE === 2 ? 'dashed' : 'other'}
        role="group" aria-roledescription="chart" aria-label={chartAriaLabel(view.title, timeframe, shownLines)} aria-busy={read.loading} style={{width: '100%', height: '100%'}}>
        {read.loading && !d.closed.length ? <span style={{position: 'absolute', left: 12, top: 12}}>Loading candles…</span> : null}
        <ChartZoom onZoom={canvas.onZoom} />
      </div>} />
  </>);
}
