'use client';
// T-1227 (owner 22 Oct: "reusable dumb components which get data and display"): every read and write of the Backtest page
// on React Query, one key per endpoint; nothing here uses a timer of its own (T-2149: the knowledge publish and its poll
// are retired, AIAD owns knowledge). The fetchers stay in lib/
// (their timeouts and error words are unchanged). Replay / research only: nothing here approves, sizes or orders a trade.
import {useQuery} from '@tanstack/react-query';
import {getBacktestFamilies} from '@/lib/api-client';

type Json = any;   // mapped by components/backtesting/model.js

export const BACKTEST_KEYS = {
  families: ['orchestrator', '/api/orchestrator/backtest/families'],
} as const;

const ONCE = {retry: false, refetchOnWindowFocus: false} as const;

/** T-1021: the nightly backtest's latest run per idea family and side. */
export const useBacktestFamilies = () => useQuery<Json>({queryKey: BACKTEST_KEYS.families, queryFn: getBacktestFamilies, staleTime: 60_000, ...ONCE});
