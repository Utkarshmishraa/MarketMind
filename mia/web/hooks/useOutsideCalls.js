'use client';
// T-2447 / T-2491: the one outside-calls read (T-2218 / T-2433), shared by Backtest › Paper's KPIs (4 weeks) and its
// outside-call cards, so both read one React Query key per span. OUTSIDE CALL / PAPER figures; never an order.
import {useQuery} from '@tanstack/react-query';
import {QUERY_KEYS} from '@/hooks/query-core';
import {fetchOutsideCalls} from '@/components/paper-ledger/outside-calls';

/** `weeks` for the weeks view; `months` > 0 also asks for the per-month blocks (T-2433). */
export const useOutsideCalls = (weeks = 4, months = 0) => useQuery({queryKey: QUERY_KEYS.outsideCalls(weeks, months),
  queryFn: () => fetchOutsideCalls(fetch, weeks, months), staleTime: 60_000, retry: false, refetchOnWindowFocus: false});
