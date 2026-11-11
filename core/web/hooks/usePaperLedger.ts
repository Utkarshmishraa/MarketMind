'use client';

import {useQuery} from '@tanstack/react-query';
import {fetchLedger, fetchPaperScorecard, fetchPaperToday} from '@/components/paper-ledger/model';
import {QUERY_KEYS, POLL_DEFAULTS} from '@/hooks/query-core';

export type PaperLedgerKind = 'LIVE' | 'REPLAY';

export function paperLedgerQuery(kind: PaperLedgerKind) {
  return {
    queryKey: QUERY_KEYS.paperLedger(kind),
    queryFn: () => fetchLedger(fetch, kind),
    staleTime: 30_000,
    refetchInterval: 30_000,
    ...POLL_DEFAULTS,
  } as const;
}

/** The paper ledger is a read-only endpoint; the same key/cache is shared by Backtest and Paper Ledger. */
export const usePaperLedger = (kind: PaperLedgerKind) => useQuery(paperLedgerQuery(kind));

/** T-3068: the session's paper trades, polled like the page's other paper reads. */
export const usePaperToday = () => useQuery({
  queryKey: QUERY_KEYS.paperToday,
  queryFn: () => fetchPaperToday(fetch),
  staleTime: 30_000,
  refetchInterval: 30_000,
  ...POLL_DEFAULTS,
});

/** Owner 12 Nov 2026: the options lane's session scorecard (a nightly file: polled slowly). */
export const usePaperScorecard = () => useQuery({
  queryKey: QUERY_KEYS.paperScorecard,
  queryFn: () => fetchPaperScorecard(fetch),
  staleTime: 300_000,
  refetchInterval: 300_000,
  ...POLL_DEFAULTS,
});
