'use client';
// Owner 8 Nov 2026 (Trades rebuild): the Trades page's one read (lib/trades-view.js) on React Query. The first read is the
// whole view; every later read asks only for the parts changed since the rev it holds. When re-read: at once on the
// browser's one event stream's change or resync frame (lib/data-hub.js), every second in session while a position is
// open (the price changes), every 15 s in session otherwise, and off-market at the slow off-market period (lib/poll-cadence).
// Paused while the tab is hidden. Writes: Sync now (the tracker reads Kite at once) and your own plan of an open position.
import {useEffect} from 'react';
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import {backendFetch} from '@/lib/api-client';
import {getDataHub} from '@/lib/data-hub';
import {setPersonalPlan, syncPersonal} from '@/lib/personal-trades';
import {sessionPeriod} from '@/lib/poll-cadence';
import {getTradesView, hasOpen, mergeView} from '@/lib/trades-view';

export const TRADES_VIEW_KEY = ['trades', '/api/trades/personal/view'] as const;
export const OPEN_PERIOD_MS = 1000;      // owner 8 Nov 2026: price changes at most once a second
export const QUIET_PERIOD_MS = 15_000;   // in session with nothing open

type View = {rev: string | null; builtAt: string | null; parts: Record<string, any>};

/** The change frame's type (the stream sends JSON text or an object). */
export function changeType(data: unknown): string | null {
  let c: unknown = data;
  if (typeof data === 'string') { try { c = JSON.parse(data); } catch { return null; } }
  return c && typeof c === 'object' && typeof (c as {type?: unknown}).type === 'string' ? (c as {type: string}).type : null;
}

export function useTradesView() {
  const client = useQueryClient();
  const query = useQuery<View | null>({
    queryKey: TRADES_VIEW_KEY,
    queryFn: async () => {
      const held = client.getQueryData<View | null>(TRADES_VIEW_KEY) || null;
      return mergeView(held, await getTradesView(held?.rev || null, backendFetch));
    },
    refetchInterval: q => sessionPeriod(hasOpen(q.state.data) ? OPEN_PERIOD_MS : QUIET_PERIOD_MS),
    refetchIntervalInBackground: false, refetchOnWindowFocus: true, retry: false, staleTime: 0,
  });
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
  // your own plan for an open position (stop, targets, exit time); the service rebuilds the view after the write
  const plan = useMutation({mutationFn: ({id, value}: {id: string; value: Record<string, unknown>}) => setPersonalPlan(id, value, backendFetch),
    onSuccess: () => client.invalidateQueries({queryKey: TRADES_VIEW_KEY})});
  return {
    setPlan: (id: string, value: Record<string, unknown>) => plan.mutateAsync({id, value}),
    view: query.data ?? null,
    loading: query.isLoading,
    error: query.error ? (query.error as Error).message || 'could not be read' : '',
    at: query.dataUpdatedAt || null,
    reload: () => query.refetch(),
    sync: () => sync.mutateAsync(),
    syncing: sync.isPending,
  };
}
