// T-2433: the monthly comparison of outside calls. Before it there was no per-month model, request parameter or section.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {compareView, fetchOutsideCalls} from '../components/paper-ledger/outside-calls.js';
import {useOutsideCallCards} from '../components/paper-ledger/OutsideCalls.jsx';

// T-2491: the outside calls are grid cards of the Paper page; their bodies render here
const OutsideCalls = () => <>{useOutsideCallCards().map(c => <section key={c.id}>{c.chip}{c.body}</section>)}</>;

const BASE = '/mia-backend/orchestrator/api/orchestrator/outside-calls';
const ok = body => ({ok: true, json: async () => body});
const side = (over = {}) => ({calls: 2, entered: 2, not_entered: 0, no_data: 0, t1_first: 1, stop_first: 1, expired: 0, open: 0,
  net_rupees_1_lot_total: 950.5, net_rupees_1_lot_average: 475.25, priced: 2, withdrawn: 0, watch_only: 0, not_followed_yet: 0,
  hit_rate_words: 'hit rate not shown: 2 decided, it needs at least 30', overlap: {same_contract: 1, same_day: 1},
  score: null, ...over});
const data = {status: 'OK', weeks: 4, months: 2, since: '2026-09-01', calls: [], sources: [], month_note: 'Per calendar month.',
  marketmind: {live: null, held: null},
  monthly: [{month: '2026-10', sources: [{source: 'Channel A', ...side({withdrawn: 1, watch_only: 2})}],
    marketmind: {live: side(), held: null}}, {month: '2026-09', sources: [], marketmind: {live: null, held: null}}]};

describe('outside calls: per month', () => {
  it('asks the server for months only when a month span is chosen', async () => {
    const fetcher = vi.fn().mockResolvedValue(ok({status: 'OK'}));
    vi.stubGlobal('window', {});
    try {
      await fetchOutsideCalls(fetcher, 4);
      await fetchOutsideCalls(fetcher, 4, 3);
    } finally { vi.unstubAllGlobals(); }
    expect(fetcher.mock.calls[0][0]).toBe(`${BASE}?weeks=4`);
    expect(fetcher.mock.calls[1][0]).toBe(`${BASE}?weeks=4&months=3`);
  });

  it('names the month, withholds the hit rate, and names withdrawn and watch-only calls', () => {
    const view = compareView(data);
    expect(view.months.map(m => m.title)).toEqual(['October 2026', 'September 2026']);
    const text = view.months[0].sides[0].lines.join(' | ');
    expect(text).toContain('hit rate not shown: 2 decided, it needs at least 30');
    expect(text).toContain('2 watch-only calls: not scored');
    expect(text).toContain('1 withdrawn call: left out');
    expect(text).toContain('same contract for 1 of these calls, on the same day for 1');
    expect(view.months[0].sides[1].name).toBe('MarketMind ideas (paper)');
    expect(view.months[0].sides[2].lines).toEqual(['No paper rows yet']);
  });

  it('has no month blocks in the weeks view', () => {
    expect(compareView({...data, monthly: null, month_note: null}).months).toBeNull();
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><OutsideCalls /></QueryClientProvider>);
    expect(html).toContain('Last 3 months');
    expect(html).not.toContain('data-testid="outside-monthly"');
  });
});
