'use client';
// T-1475: the ONE data hook of the Contract quick view (components/chart/ContractQuickView.jsx). It adds no endpoint and
// no server logic; it reuses the reads the pages already share:
// - your legs: the Tracker positions read (the positions dataset, query-core DATASETS: the same React Query key as Trades,
//   so an open Trades page and the quick view make one request), with each leg's `price` (T-1327) and `level_sources`
//   (T-1311) blocks;
// - the shell's alerts feed (monitor-feed.js, view=alerts: no new read): the leg's link to an idea, a queue item's
//   liquidity verdict;
// - the ideas list GET {orchestrator}/api/ideas/ideas?mode=live (the Charts page's read), only while open;
// - today's 5-minute candles GET {server}/zerodha/candles/history (model.historyQuery, the Charts page's read), every 60 s;
// - the Kite stream for this contract (the forming 5-minute bar and the last tick, as the Charts pair panel).
// T-1510: the contract's underlying pane of the paired chart reads its own candles inside PairedChart (same read as Charts).
// Every read runs only while the quick view is open (the component mounts only then). Read-only: no order call.
import {useEffect, useMemo, useRef, useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {liveQueryOptions} from '@/lib/use-live-query';
import {getJson} from '@/lib/get-json';
import {orchestratorBaseUrl, serverBaseUrl} from '@/lib/backend-transport';
import {subscribeLivePricesStream} from '@/lib/api-client';
import {istDateKey} from '@/lib/ist-format';
import {useMonitorFeed} from '@/components/alerts-global/monitor-feed';
import {datasetQuery} from '@/hooks/query-core';
import {cleanHistory, tickFor, withLiveCandle} from '@/components/chart/pane-data';
import {liveBar, nextLiveCandle} from '@/components/chart/live-candle';
import {HISTORY_EXCHANGES, HISTORY_TIMEOUT_MS, historyRequest, splitForming} from '@/components/chart/model';
import {findIdea, findMonitor, findPosition, quickViewModel} from '@/components/chart/quick-view-model';

export const QUICK_VIEW_TIMEFRAME = '5minute';
export const QUICK_VIEW_RANGE = '1D';
export const QUICK_VIEW_POLL_MS = 60_000;

/** The candle read of one contract: today, 5-minute candles, the contract's exchange when the server accepts it. */
export function quickViewHistoryQuery(contract) {
  const symbol = contract?.symbol || '';
  const exchange = HISTORY_EXCHANGES.includes(contract?.exchange) ? contract.exchange : null;
  return liveQueryOptions({key: ['quick-view-history', symbol, exchange], enabled: Boolean(symbol), intervalMs: QUICK_VIEW_POLL_MS, market: true,
    queryFn: async ({signal}) => {
      const body = await getJson(`${serverBaseUrl()}/zerodha/candles/history?${historyRequest({symbol, exchange}, {timeframe: QUICK_VIEW_TIMEFRAME, range: QUICK_VIEW_RANGE})}`,
        signal, HISTORY_TIMEOUT_MS);
      return {candles: cleanHistory(body), error: body?.error || '', source: body?.source || body?.provider || 'source unavailable'};
    }});
}

/** The live ideas of today's session (the Charts page's read and shape). */
export function quickViewIdeasQuery(session) {
  return liveQueryOptions({key: ['quick-view-ideas', session], intervalMs: QUICK_VIEW_POLL_MS, market: true,
    queryFn: ({signal}) => getJson(`${orchestratorBaseUrl()}/api/ideas/ideas?mode=live&limit=100&session=${encodeURIComponent(session)}`, signal)
      .then(b => (Array.isArray(b) ? b : (b?.ideas || b?.items || [])))});
}

/** One of the reads above (full query options, so each keeps its own key): last good data and the failure in words. */
function useRead(options) {
  const q = useQuery(options);
  return {data: q.data ?? null, error: q.error ? q.error.message || 'unavailable' : '', at: q.dataUpdatedAt || null, refetch: () => q.refetch()};
}

/** The forming bar and the last tick of this contract from the Kite stream (null when the stream has nothing fresh). */
function useLiveTick(symbol, exchange, staleSeconds, historyRef) {
  const [live, setLive] = useState({candle: null, tick: null});
  useEffect(() => {
    setLive({candle: null, tick: null});
    if (!symbol) return undefined;
    const market = exchange || 'NSE';
    let active = true;
    const sub = subscribeLivePricesStream(packet => {
      if (!active) return;
      const tick = tickFor(packet, symbol, market, staleSeconds ?? 120);
      if (!tick) return;
      setLive(prev => ({candle: nextLiveCandle(prev.candle, tick, 300, historyRef.current), tick}));
    }, [`${market}:${symbol}`]);
    return () => { active = false; sub.close(); };
  }, [symbol, exchange, staleSeconds, historyRef]);
  return live;
}

/**
 * The quick view of one contract (components/chart/quick-contract.js quickContract shape). `nowMs`: the minute clock (T-1445);
 * `staleSeconds` / `closed`: the shell's quote stale limit and whether the market is shut.
 */
export function useContractQuickViewData(contract, {nowMs, staleSeconds = null, closed = false} = {}) {
  const positions = useQuery(datasetQuery('personalPositions'));
  const feed = useMonitorFeed();
  const session = istDateKey(new Date(nowMs || Date.now()));
  const ideas = useRead(quickViewIdeasQuery(session));
  const items = positions.data?.items || [];
  const position = findPosition(items, contract);
  // an opener that named only the symbol (an alert) takes the exchange of your leg on it, so its candles resolve
  const target = position && !contract?.exchange && position.exchange ? {...contract, exchange: String(position.exchange).toUpperCase()} : contract;
  const history = useRead(quickViewHistoryQuery(target));
  const closedBars = useMemo(() => splitForming(history.data?.candles || [], QUICK_VIEW_TIMEFRAME, Math.floor((nowMs || Date.now()) / 1000)).closed,
    [history.data, nowMs]);
  // T-1452: the live bar starts from the read's forming bar (its open / high / low), so the stream gets the whole history
  const historyRef = useRef([]);
  historyRef.current = history.data?.candles || [];
  const live = useLiveTick(target?.symbol, target?.exchange, staleSeconds, historyRef);

  const monitor = findMonitor(feed.data, contract, position);
  const idea = findIdea(ideas.data, contract, position, monitor.row);
  const candles = withLiveCandle(closedBars, liveBar(live.candle, history.data?.candles || []));   // T-1452
  const view = quickViewModel({contract, position, idea, queue: monitor.queue, tick: live.tick, candles: closedBars,
    historySource: history.data?.source, nowMs, staleSeconds, closed});
  return {
    view, candles, closedBars, position, idea, target, liveTime: live.candle?.time ?? null,
    chart: {loading: !history.data && !history.error, error: history.data?.error || history.error || '', count: closedBars.length,
      at: history.at, retry: history.refetch},
    reads: {positions: positions.isPending ? 'loading' : positions.error ? 'failed' : 'ok', ideas: ideas.data ? 'ok' : ideas.error ? 'failed' : 'loading'},
  };
}
