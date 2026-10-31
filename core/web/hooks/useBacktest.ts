'use client';
// T-1227 (owner 22 Oct: "reusable dumb components which get data and display"): every read and write of the Backtest page
// on React Query, one key per endpoint; nothing here uses a timer of its own (T-2149: the knowledge publish and its poll
// are retired, AIAD owns knowledge). The fetchers stay in lib/
// (their timeouts and error words are unchanged). Replay / research only: nothing here approves, sizes or orders a trade.
import {useQuery} from '@tanstack/react-query';
import {getBacktestFamilies} from '@/lib/api-client';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {REGISTER_PATH} from '@/lib/strategy-register';

type Json = any;   // mapped by components/backtesting/model.js

export const BACKTEST_KEYS = {
  families: ['orchestrator', '/api/orchestrator/backtest/families'],
  register: ['orchestrator', REGISTER_PATH],
} as const;

const ONCE = {retry: false, refetchOnWindowFocus: false} as const;

/** T-1021: the nightly backtest's latest run per idea family and side. */
export const useBacktestFamilies = () => useQuery<Json>({queryKey: BACKTEST_KEYS.families, queryFn: getBacktestFamilies, staleTime: 60_000, ...ONCE});

/** Owner 22 Oct / T-2507 (design 3: the register's home is Backtest > My strategies): every rule and strategy with its
 *  results (GET /api/orchestrator/strategy-register). */
export const useStrategyRegister = () => useQuery<Json>({queryKey: BACKTEST_KEYS.register,
  queryFn: () => getJson(`${orchestratorBaseUrl()}${REGISTER_PATH}`, 15_000), staleTime: 60_000, ...ONCE});
