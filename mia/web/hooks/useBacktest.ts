'use client';
// T-1227 (owner 22 Oct: "reusable dumb components which get data and display"): every read and write of the Backtest page
// on React Query, one key per endpoint. Polls run only while the server says a job is running (the replay of a day, the
// knowledge publish) and stop by themselves when it ends; nothing here uses a timer of its own. The fetchers stay in lib/
// (their timeouts and error words are unchanged). Replay / research only: nothing here approves, sizes or orders a trade.
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import {
  backendFetch, getBacktestFamilies, getBacktestRuns, getKnowledgeSyncStatus, getReplayCheck, runBacktest, startReplayCheck,
  syncKnowledge,
} from '@/lib/api-client';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from './query-core';

type Json = any;   // mapped by components/backtesting/model.js

export const BACKTEST_KEYS = {
  families: ['orchestrator', '/api/orchestrator/backtest/families'],
  replay: ['orchestrator', '/api/orchestrator/replay/alert-check'],
  testReplayReport: ['orchestrator', '/api/orchestrator/replay/ideas/report'],
  runs: (symbol: string, limit: number) => ['next', '/api/backtest/runs', symbol, limit],
  knowledgeSync: ['next', '/api/knowledge/sync/status'],
} as const;

export const REPLAY_POLL_MS = 3_000;      // T-1049: the replay card re-reads every 3 s while a day is replaying
export const PUBLISH_POLL_MS = 2_000;     // the knowledge publish runs in the background; read until it finishes
const ONCE = {retry: false, refetchOnWindowFocus: false} as const;
const orch = (path: string) => getJson(`${orchestratorBaseUrl()}${path}`);

/** T-1021: the nightly backtest's latest run per idea family and side. */
export const useBacktestFamilies = () => useQuery<Json>({queryKey: BACKTEST_KEYS.families, queryFn: getBacktestFamilies, staleTime: 60_000, ...ONCE});

/** T-1049: the replay state (days, running, last result); polled only while a replay runs. */
export const useReplayCheck = () => useQuery<Json>({
  queryKey: BACKTEST_KEYS.replay, queryFn: getReplayCheck, staleTime: 0, ...ONCE,
  refetchInterval: query => (query.state.data?.running ? REPLAY_POLL_MS : false), refetchIntervalInBackground: false,
});

/** The TEST-only replay report shown on Backtest (same read as Desk Review's TEST runs). */
export const useTestReplayReport = () => useQuery<Json>({
  queryKey: BACKTEST_KEYS.testReplayReport,
  queryFn: () => orch('/api/orchestrator/replay/ideas/report'),
  staleTime: 30_000,
  ...ONCE,
});

export function useStartReplay() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (session: string) => startReplayCheck(session),
    onSuccess: () => client.invalidateQueries({queryKey: BACKTEST_KEYS.replay}),
  });
}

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

/** Publish MIA's data to AIAD now; the status is read every 2 s until the server says the publish has finished, so the
 *  counts shown are real ones, never "Unavailable". */
export function useKnowledgeSync() {
  const client = useQueryClient();
  const start = useMutation({
    mutationFn: () => syncKnowledge(),
    onMutate: () => client.removeQueries({queryKey: BACKTEST_KEYS.knowledgeSync}),
  });
  const status = useQuery<Json>({
    queryKey: BACKTEST_KEYS.knowledgeSync, queryFn: getKnowledgeSyncStatus, enabled: start.isSuccess, staleTime: 0, ...ONCE,
    refetchInterval: query => (query.state.data && !query.state.data.running ? false : PUBLISH_POLL_MS), refetchIntervalInBackground: false,
  });
  const finished = status.data && !status.data.running ? status.data : null;
  const error = start.error || status.error;
  return {
    publish: () => start.mutate(),
    syncing: start.isPending || (start.isSuccess && !finished && !status.isError),
    // what the page shows: the started publish (with its own words) until the status says it finished
    response: finished || (start.isSuccess && !status.isError ? {...start.data, status: 'publishing'} : null),
    error: error ? (error instanceof Error ? error.message : 'Publishing to AIAD failed') : '',
  };
}
