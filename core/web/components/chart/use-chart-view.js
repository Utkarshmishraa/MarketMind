'use client';
// Charts rebuild (owner 8 Nov 2026): the ONE read of a chart view, GET {server}/zerodha/chart/view (the owner's own leg:
// /zerodha/chart/view/mine, which adds his recorded fills). One answer carries the candles, the pair's underlying pane,
// the ideas priced on this chart and, when an option-chain switch is on, the OI figures. The broker prepares it once
// per chart and serves it from memory (services/chart_view.py). Read just after each whole minute in session (a bar
// closes), once an hour for day candles; a failed read is retried 5 s, 10 s, 20 s, then at the normal pace. Dragging
// back past the oldest bar reads one older page of candles (the only other read, and only on demand).
import {useCallback, useMemo, useRef, useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {serverBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {PAGE_DAYS, mergeCandles, serverInterval} from '@/lib/chart-history';
import {marketPhase} from '@/lib/poll-cadence';
import {HISTORY_EXCHANGES, HISTORY_TIMEOUT_MS, historyRequest, historyRetryDelay, isIntraday, nextCandleReadMs} from './model';

/** The view's query string. `view`: model.resolveView; `pair`: pairing.resolvePair (its underlying is the top pane). Pure. */
export function viewRequest(view, pair, {timeframe, range, oi = ''}) {
  const q = {symbol: view?.chartSymbol || '', interval: serverInterval(timeframe), range};
  if (HISTORY_EXCHANGES.includes(view?.exchange)) q.exchange = view.exchange;
  if (pair?.mode === 'pair') {
    q.underlying = pair.underlying.symbol;
    if (HISTORY_EXCHANGES.includes(pair.underlying.exchange)) q.underlying_exchange = pair.underlying.exchange;
  }
  if (oi) q.oi = oi;
  return new URLSearchParams(q).toString();
}

/** The address of the view: the owner's own leg (`opts.mine`) reads the private route with his fills. Pure. */
export function viewUrl(base, view, pair, opts) {
  return `${base}/zerodha/chart/view${opts?.mine ? '/mine' : ''}?${viewRequest(view, pair, opts)}`;
}

/** A part of the answer that could not be read -> its words ("could not be read" and the reason); '' when fine. */
export function partProblem(part, what) {
  if (!part || part.status === 'AVAILABLE') return '';
  return `${what} could not be read${part.reason ? ` (${part.reason})` : ''}`;
}

export function useChartView({view, pair, timeframe, range, oi = '', mine = false, enabled = true}) {
  const base = serverBaseUrl();
  const url = viewUrl(base, view, pair, {timeframe, range, oi, mine});
  const failures = useRef(0);
  const q = useQuery({
    queryKey: ['chart', 'view', url],
    enabled: Boolean(enabled && view?.chartSymbol),
    queryFn: async ({signal}) => {
      try {
        const body = await getJson(url, signal, HISTORY_TIMEOUT_MS);
        failures.current = 0;
        return {...body, receivedSec: Math.floor(Date.now() / 1000)};
      } catch (error) {
        failures.current += 1;
        throw error;
      }
    },
    retry: false, staleTime: 0, refetchOnWindowFocus: 'always', refetchIntervalInBackground: false,
    refetchInterval: read => (read.state.error
      ? historyRetryDelay(failures.current - 1, isIntraday(timeframe) ? 60_000 : 3_600_000)
      : nextCandleReadMs(timeframe, {nowMs: Date.now(), phase: marketPhase(), candles: read.state.data?.chart?.candles,
        tailPending: read.state.data?.chart?.tail_pending === true})),
  });
  // older candles read by a drag back, kept for this view only
  const [older, setOlder] = useState({url: '', candles: [], exhausted: false, note: ''});
  const olderOwn = older.url === url ? older : {url, candles: [], exhausted: false, note: ''};
  const loadingOlder = useRef(false);
  const body = q.data || null;
  const chart = useMemo(() => {
    if (!body?.chart) return null;
    return olderOwn.candles.length ? {...body.chart, candles: mergeCandles(olderOwn.candles, body.chart.candles)} : body.chart;
  }, [body, olderOwn.candles]);
  const loadOlder = useCallback(async () => {
    const first = chart?.candles?.[0]?.time;
    if (loadingOlder.current || olderOwn.exhausted || !Number.isFinite(first)) return;
    loadingOlder.current = true;
    try {
      const page = await getJson(`${base}/zerodha/candles/history?${historyRequest({symbol: view.chartSymbol, exchange: view.exchange},
        {timeframe, range: 'MAX', before: first, days: PAGE_DAYS[timeframe] || 30})}`, HISTORY_TIMEOUT_MS);
      setOlder(prev => {
        const own = prev.url === url ? prev : {url, candles: [], exhausted: false, note: ''};
        return page?.candles?.length ? {...own, candles: mergeCandles(page.candles, own.candles), note: ''}
          : {...own, exhausted: true, note: 'Oldest candles reached.'};
      });
    } catch (error) {
      setOlder(prev => ({...(prev.url === url ? prev : {url, candles: []}), note: `Older candles could not be read (${error.message || 'unavailable'}).`}));
    } finally {
      loadingOlder.current = false;
    }
  }, [base, chart, olderOwn.exhausted, view?.chartSymbol, view?.exchange, timeframe, url]);
  const errorAt = q.errorUpdatedAt || null;
  const retryAt = q.error && errorAt ? errorAt + historyRetryDelay(Math.max(0, failures.current - 1), isIntraday(timeframe) ? 60_000 : 3_600_000) : null;
  return {
    key: url, body, chart, underlying: body?.underlying || null, alerts: body?.alerts || null, journal: body?.journal || null, oi: body?.oi || null,
    receivedSec: body?.receivedSec ?? null, loading: q.isFetching && !body, fetching: q.isFetching,
    error: q.error && !body ? q.error.message || 'request failed' : '', refreshError: q.error && body ? q.error.message || 'request failed' : '',
    retryAt, refetch: () => q.refetch(), loadOlder, olderNote: olderOwn.note,
  };
}
