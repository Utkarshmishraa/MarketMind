'use client';
// T-1227 (owner 22 Oct: "reusable dumb components which get data and display"): every read and write of the Backtest page
// on React Query, one key per endpoint; nothing here uses a timer of its own (T-2149: the knowledge publish and its poll
// are retired, AIAD owns knowledge). The fetchers stay in lib/
// (their timeouts and error words are unchanged). Replay / research only: nothing here approves, sizes or orders a trade.
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import {
  backendFetch, getBacktestFamilies, getBacktestRuns, getTestDayRuns, runBacktest,
} from '@/lib/api-client';

type Json = any;   // mapped by components/backtesting/model.js

export const BACKTEST_KEYS = {
  families: ['orchestrator', '/api/orchestrator/backtest/families'],
  testDay: ['orchestrator', '/api/orchestrator/test-day/runs'],
  runs: (symbol: string, limit: number) => ['next', '/api/backtest/runs', symbol, limit],
} as const;

const ONCE = {retry: false, refetchOnWindowFocus: false} as const;

/** T-1021: the nightly backtest's latest run per idea family and side. */
export const useBacktestFamilies = () => useQuery<Json>({queryKey: BACKTEST_KEYS.families, queryFn: getBacktestFamilies, staleTime: 60_000, ...ONCE});

/** T-1392: the Test-a-day runs (summary card only; the runner lives on Desk › Review). */
export const useTestDayRuns = () => useQuery<Json>({queryKey: BACKTEST_KEYS.testDay, queryFn: getTestDayRuns, staleTime: 60_000, ...ONCE});

/** Saved runs of one symbol (T-427: nothing is asked for until a symbol is typed). */
export function backtestRunsQuery(symbol: string, limit: number) {
  const trimmed = String(symbol || '').trim();
  return {
    queryKey: BACKTEST_KEYS.runs(trimmed, limit), queryFn: () => getBacktestRuns({symbol: trimmed, limit}),
    enabled: Boolean(trimmed), staleTime: 0, ...ONCE,
  };
}
export const useBacktestRuns = (symbol: string, limit: number) => useQuery<Json>(backtestRunsQuery(symbol, limit));

export function useRunBacktest() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (request: Json) => runBacktest(request),
    onSuccess: () => client.invalidateQueries({queryKey: ['next', '/api/backtest/runs']}),
  });
}

export async function getBacktestRun(id: string | number): Promise<Json> {
  const response = await backendFetch(`/api/backtest/runs/${encodeURIComponent(String(id))}`, {cache: 'no-store'});
  if (!response.ok) throw new Error('Saved run details are unavailable.');
  return response.json();
}
/** One saved run's full result, read when the user opens it. */
export const useOpenBacktestRun = () => useMutation({mutationFn: (id: string | number) => getBacktestRun(id)});
