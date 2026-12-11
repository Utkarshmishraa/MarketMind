'use client';
// Owner 8 Nov 2026 (Trades rebuild): the Trades page's one read (lib/trades-view.ts) on React Query. The first read is the
// whole view; every later read asks only for the parts changed since the rev it holds. When re-read: at once on the
// browser's one event stream's change or resync frame (lib/data-hub.js), every second in session while a position is
// open (the price changes), every 15 s in session otherwise, and off-market at the slow off-market period (lib/poll-cadence).
// Paused while the tab is hidden. Writes: Sync now (the tracker reads Kite at once) and your own plan of an open position.
import {useEffect} from 'react';
import {keepPreviousData, useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import {backendFetch} from '@/lib/api-client';
import {getDataHub} from '@/lib/data-hub';
import {syncPersonal} from '@/lib/personal-trades';
import {sessionPeriod} from '@/lib/poll-cadence';
import {getTradesView, hasOpen, mergeView, rowsOf} from '@/lib/trades-view';
import {DEFAULT_ACCOUNT} from '@/lib/account-choice';

export const TRADES_VIEW_KEY = ['trades', '/api/trades/personal/view'] as const;
export const OPEN_PERIOD_MS = 1000;      // owner 8 Nov 2026: price changes at most once a second
export const QUIET_PERIOD_MS = 15_000;   // in session with nothing open

type View = {rev: string | null; builtAt: string | null; parts: Record<string, any>; choices?: any[]};

/** The change frame's type (the stream sends JSON text or an object). */
export function changeType(data: unknown): string | null {
  let c: unknown = data;
  if (typeof data === 'string') { try { c = JSON.parse(data); } catch { return null; } }
  return c && typeof c === 'object' && typeof (c as {type?: unknown}).type === 'string' ? (c as {type: string}).type : null;
}

/** T-3419: `account` = the viewer's Kite account choice (a, b or both); each choice is its own held view, so a delta
 *  read never mixes two choices' parts. */
function viewQueryFn(client: ReturnType<typeof useQueryClient>, key: readonly unknown[], account: string) {
  return async () => {
    const held = client.getQueryData<View | null>(key) || null;
    return mergeView(held, await getTradesView(held?.rev || null, backendFetch, account));
  };
}

/** T-3590: the Desk's "Take this?" reads only the view's results part, through the same held view (same key, so the
 *  Trades page and the Desk share one read), without the Trades page's fast poll: re-read at most once a minute.
 *  `enabled`: only once the shell said the owner (the front door refuses anyone else). */
export function useTradesResults(account: string = DEFAULT_ACCOUNT, enabled = true) {
  const client = useQueryClient();
  const key = [...TRADES_VIEW_KEY, account];
  const query = useQuery<View | null>({queryKey: key, queryFn: viewQueryFn(client, key, account), enabled,
    staleTime: 60_000, refetchOnWindowFocus: false, retry: false});
  return query.data?.parts?.results ?? null;
}

/** T-4286: the open positions of EVERY Kite account (the rows Home and Trades list), through the same held view as the
 *  Trades page ('both'). The News page and Insights read their own symbols here, never the primary account's Kite
 *  positions alone. `ok` is false while the open part could not be read (its own state line says why on Trades). */
export function openTradeRowsQuery(client: ReturnType<typeof useQueryClient>, account: string = 'both', enabled = true) {
  const key = [...TRADES_VIEW_KEY, account];
  return {queryKey: key, queryFn: viewQueryFn(client, key, account), enabled,
    select: (view: View | null) => ({ok: view?.parts?.open?.state === 'ok', rows: rowsOf(view?.parts?.open) as Array<Record<string, any>>}),
    refetchInterval: () => sessionPeriod(QUIET_PERIOD_MS), refetchIntervalInBackground: false, refetchOnWindowFocus: false,
    retry: false, staleTime: 12_000};
}
export function useOpenTradeRows(account: string = 'both', enabled = true) {
  return useQuery(openTradeRowsQuery(useQueryClient(), account, enabled));
}

/** The page's read of one account choice (React Query options). */
export function tradesViewQuery(client: ReturnType<typeof useQueryClient>, account: string) {
  const key = [...TRADES_VIEW_KEY, account];
  return {
    queryKey: key,
    queryFn: viewQueryFn(client, key, account),
    refetchInterval: (q: {state: {data?: View | null}}) => sessionPeriod(hasOpen(q.state.data) ? OPEN_PERIOD_MS : QUIET_PERIOD_MS),
    refetchIntervalInBackground: false, refetchOnWindowFocus: true, retry: false, staleTime: 0,
    // T-4056 (owner 17 Nov 2026: a choice made the cards show and hide): another account's first read keeps the last
    // view on screen, marked Updating (updating), until it answers; never a page with no cards between two answers
    placeholderData: keepPreviousData,
  };
}

export function useTradesView(account: string = DEFAULT_ACCOUNT) {
  const client = useQueryClient();
  const query = useQuery<View | null>(tradesViewQuery(client, account));
  useEffect(() => {
    const off = getDataHub()?.onEvent((type: string, ev: {data?: unknown}) => {
      if (type === 'resync' || (type === 'change' && changeType(ev?.data) === 'position_changed')) {
        client.invalidateQueries({queryKey: TRADES_VIEW_KEY});
      }
    });
    return () => { if (typeof off === 'function') off(); };
  }, [client]);
  const sync = useMutation({mutationFn: () => syncPersonal(backendFetch),
    onSuccess: () => client.invalidateQueries({queryKey: TRADES_VIEW_KEY})});
  return {
    view: query.data ?? null,
    loading: query.isLoading,
    updating: query.isPlaceholderData,
    error: query.error ? (query.error as Error).message || 'could not be read' : '',
    at: query.dataUpdatedAt || null,
    reload: () => query.refetch(),
    sync: () => sync.mutateAsync(),
    syncing: sync.isPending,
  };
}
