'use client';
// T-1214: the AI admin board's one read, GET /api/ideas/operations/board on the Orchestrator (T-1216, core/orchestrator/
// ops_board.py: one cached single-flight aggregation). Typed from that response (schema mm.operations_board.v1): a
// header (overall, degrading ids, Kite usage, watchdog, incidents), one card per system (the AI card included) and the
// AI section. The server decides every state, including DEGRADING and UNAVAILABLE; pages only show them. A body with
// another schema is an error, so the page says "board unavailable", never green.
import {useQuery} from '@tanstack/react-query';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {OPS_BOARD_SCHEMA} from '@/lib/shell-health';
import {POLL_DEFAULTS, QUERY_KEYS} from './query-core';

export type BoardHealth = 'OK' | 'WARN' | 'FAULT' | 'UNAVAILABLE';

export interface OpsFreshness {
  age_seconds: number | null;
  budget_seconds: number | null;
  market_trading: boolean;
  over_budget: boolean;
}

/** One system card (decisions, live-signals, market-data, server, trades, jobs, ai, web). */
export interface OpsSystemCard {
  id: string;
  label: string;
  service: string;
  health: BoardHealth;
  degrading: boolean;
  degrading_reasons: string[];
  p50_ms?: number | null;
  p95_ms?: number | null;
  rate_5xx?: number | null;
  error_rate?: number | null;
  throughput_per_min?: number | null;
  requests_24h?: number | null;
  freshness?: OpsFreshness | null;
  cpu_percent?: number | null;
  rss_bytes?: number | null;
  restarts_24h?: number | null;
  batch_failures_24h?: number | null;
  /** Hourly points, oldest first; null = no data that hour. */
  sparkline: Array<number | null>;
  baseline?: Record<string, unknown>;
  baseline_comparable?: boolean;
  /** Set when the card is UNAVAILABLE (e.g. AI off). */
  message?: string;
  window?: string;
  [extra: string]: unknown;
}

export interface OpsBoardHeader {
  overall: 'OK' | 'DEGRADED' | 'FAULT' | 'UNAVAILABLE';
  degrading: string[];
  market_session: string | null;
  market_open: boolean | null;
  kite_usage: Record<string, unknown> | null;
  watchdog: {status: BoardHealth | null; observed_at: string | null; age_seconds: number | null; reason: string | null};
  incidents_today: {status: BoardHealth | null; count: number | null; needs_human: number | null; latest: Array<{title?: string; at?: string; needs_human?: boolean; file?: string}>};
}

export interface OpsBoardAi {
  state: BoardHealth;
  message?: string;
  reason?: string;
  fetched_at?: string;
  runtime?: Record<string, unknown> | null;
  queue?: Record<string, unknown> | null;
  requests?: Record<string, unknown> | null;
  latency?: Record<string, unknown> | null;
  errors?: Record<string, unknown> | null;
  usefulness?: Record<string, unknown> | null;
  knowledge?: Record<string, unknown> | null;
  retrieval?: Record<string, unknown> | null;   // T-2143: Desk answers that used the knowledge library (AIAD retrieval_view)
  pullback?: Record<string, unknown> | null;   // T-3623: the pullback read's record against saying 'fails' every time
  jobs?: unknown;
}

export interface OpsBoard {
  schema: 'mm.operations_board.v1';
  computed_at: string;
  read_only: true;
  cache_ttl_seconds: number;
  cache_age_seconds: number;
  refreshing: boolean;
  header: OpsBoardHeader;
  cards: OpsSystemCard[];
  ai: OpsBoardAi;
  thresholds: Record<string, number>;
  sources: Record<string, string>;
}

export const OPS_BOARD_POLL_MS = 15_000;

export async function fetchOpsBoard(): Promise<OpsBoard> {
  const body = await getJson<OpsBoard>(`${orchestratorBaseUrl()}/api/ideas/operations/board`, {maxAgeMs: OPS_BOARD_POLL_MS * 0.8});
  if (!body || body.schema !== OPS_BOARD_SCHEMA) throw new Error('Operations board answered an unknown schema');
  return body;
}

export function opsBoardQuery<T = OpsBoard>(select?: (board: OpsBoard) => T) {
  return {
    queryKey: QUERY_KEYS.opsBoard,
    queryFn: fetchOpsBoard,
    refetchInterval: OPS_BOARD_POLL_MS,
    staleTime: 10_000,
    ...POLL_DEFAULTS,
    // Like the page's other polls (T-1269): a failed read is UNAVAILABLE at once and the next poll is the retry, so the
    // footer System pill (T-1330) and System's board never sit on "loading" through a retry delay.
    retry: false,
    select,
  };
}

/** Pass a stable `select` for a slice, e.g. `b => b.ai` for the AI section. */
export function useOpsBoard<T = OpsBoard>(select?: (board: OpsBoard) => T) {
  return useQuery(opsBoardQuery(select));
}
