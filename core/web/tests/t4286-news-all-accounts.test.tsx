// @vitest-environment node
// T-4286 (review 20 Nov 2026): an open BAJAJFINSV call in account B was missing from News "Your trades and holdings" and
// tagged Idea on Insights, because News read GET /kite/positions (the primary account only). Root cause: two sources of
// "what I hold". The open positions now come from the trades service's view for BOTH accounts, the rows Home and Trades list.
// Behaviour on SIMULATED rows; never pixels. Fails on the old code: the News read asked /kite/positions and never the
// both-accounts view, so a position held only in account B gave no symbol.
import {afterEach, describe, expect, it, vi} from 'vitest';
import {QueryClient, QueryObserver} from '@tanstack/react-query';
import {openTradeRowsQuery} from '../hooks/useTradesView';
import {positionSymbols} from '../components/ai/news/priority';

const rowA = {id: 1, symbol: 'NIFTY25NOV25400CE', underlying: 'NIFTY', qty: 75, account: {account: 'a'}};
const rowB = {id: 2, symbol: 'BAJAJFINSV25DEC1880CE', underlying: 'BAJAJFINSV', qty: 250, account: {account: 'b'}};
const view = (open: unknown) => ({rev: 'r1', built_at: '2026-11-20T04:30:00+05:30', full: true, parts: {open}, account_choices: [], accounts: []});
const answer = (body: unknown) => ({ok: true, status: 200, json: async () => body}) as unknown as Response;

afterEach(() => { vi.unstubAllGlobals(); });

describe('T-4286 News reads the open positions of every account', () => {
  it('asks the both-accounts view, never the primary-account Kite positions, and finds a position held only in account B', async () => {
    const asked: string[] = [];
    vi.stubGlobal('fetch', async (url: string) => { asked.push(String(url)); return answer(view({state: 'ok', rows: [rowA, rowB], groups: []})); });
    const client = new QueryClient();
    const observer = new QueryObserver(client, openTradeRowsQuery(client));
    const result = await observer.refetch();
    expect(asked).toHaveLength(1);
    expect(asked[0]).toContain('/api/trades/personal/view');
    expect(asked[0]).toContain('account=both');
    expect(asked.some((u) => u.includes('/kite/positions'))).toBe(false);
    expect(result.data?.ok).toBe(true);
    expect(positionSymbols(result.data?.rows)).toEqual(['NIFTY', 'BAJAJFINSV']);
  });

  it('an open part that could not be read is not a read of "no positions"', async () => {
    vi.stubGlobal('fetch', async () => answer(view({state: 'unreadable', reason: 'could not be read'})));
    const client = new QueryClient();
    const result = await new QueryObserver(client, openTradeRowsQuery(client)).refetch();
    expect(result.data?.ok).toBe(false);
    expect(positionSymbols(result.data?.rows)).toEqual([]);
  });

  it('names the underlying of a row, or the contract name of a row without one, and skips a closed (zero) leg', () => {
    expect(positionSymbols([{symbol: 'RELIANCE26NOVFUT', qty: 250}, {symbol: 'SBIN26NOV800CE', underlying: 'SBIN', qty: 0}])).toEqual(['RELIANCE']);
    expect(positionSymbols(undefined)).toEqual([]);
  });
});
