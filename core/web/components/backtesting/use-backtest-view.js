'use client';
// T-3273: the Backtest page's one prepared read per tab (GET /api/ideas/backtest/view/<tab>, core/ideas/backtest_view.py),
// one React Query key per tab. The server keeps every part in memory and rebuilds it when its data changes, so a read is
// fast; a part being rebuilt is answered from its last build and polled again shortly.
import {useQuery} from '@tanstack/react-query';
import {getBacktestView} from '@/lib/api-client';

export const VIEW_KEY = tab => ['orchestrator', 'backtest-view', tab];
const REBUILD_POLL_MS = 15_000;

export function useBacktestView(tab) {
  return useQuery({queryKey: VIEW_KEY(tab), queryFn: ({signal}) => getBacktestView(tab, {signal}), staleTime: 60_000,
    retry: false, refetchOnWindowFocus: false,
    refetchInterval: q => ((q.state.data?.rebuilding || []).length || q.state.data?.parts?.curves?.state === 'BUILDING' ? REBUILD_POLL_MS : false)});
}
