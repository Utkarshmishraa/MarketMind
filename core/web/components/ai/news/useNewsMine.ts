'use client';
// T-3109: your own symbols for the News page and a story's briefing, from the reads other pages already make (one React Query
// key each, so the drawer asks for nothing new). Moved here from NewsBoard so both use the one copy.
import {useQuery} from '@tanstack/react-query';
import {getKiteHoldingsResult} from '@/lib/api-client';
import {useOpenTradeRows} from '@/hooks/useTradesView';
import {QUERY_KEYS, useDataset} from '@/hooks/query-core';
import {holdingSymbols, ideaSymbols, positionSymbols} from './priority';

export function useNewsMine() {
  const open = useOpenTradeRows();   // T-4286: the open positions of every account, as Home and Trades list them
  const positionsRead = {isPending: open.isPending, isError: open.isError || open.data?.ok === false, data: open.data,
    dataUpdatedAt: open.dataUpdatedAt, refetch: open.refetch};
  const holdingsRead = useQuery({queryKey: QUERY_KEYS.portfolioKiteHoldings, queryFn: () => getKiteHoldingsResult(), staleTime: 60_000, refetchOnWindowFocus: false});
  const ideasRead = useDataset('deskIdeas');
  const holdingRows = holdingsRead.data?.ok ? holdingsRead.data.rows : [];
  const mine = {positions: positionSymbols(open.data?.rows), holdings: holdingSymbols(holdingRows), ideas: ideaSymbols(ideasRead.data)};
  return {positionsRead, holdingsRead, ideasRead, holdingRows, mine};
}
