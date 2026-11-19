// T-3739 (reopened 19 Nov 2026): a closed trade carried over a night showed "booked earlier" money with only its last
// two fills. The tracker now lists the fills of the lots sold on earlier days first, so the trade file's Fills table
// is every fill of the trade; a trade stored before the fix says in plain words that those fills were not kept.
// A fill bought in one order and sold over two days appears twice with one trade id (its sold and its held part):
// each is its own table row. Fixed SIMULATED rows, fixed clock; behaviour, not layout.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query.jsx';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {ClosedFileView} = await import('../components/trades/TradeFile.jsx');

const NOW = Date.parse('2026-11-19T11:20:00+05:30');
const ROW = {id: 'c1', rev: 'r1', name: 'NIFTY NOV 24800 CE', symbol: 'NIFTY26NOV24800CE', side: 'BUY', qty: 65, entry: 370.2,
  exit: 493.25, net: 51789.63, pct: 33.2, r: 3.7, exit_at: '2026-11-09T10:00:00+05:30', day: '2026-11-09', word: 'won'};
const FILLS = [
  {time: '2026-11-05T09:03:38+00:00', side: 'BUY', qty: 65, price: 201.6, trade_id: 't1', session: '2026-11-05', earlier_session: true},
  {time: '2026-11-06T06:56:45+00:00', side: 'SELL', qty: 65, price: 290, trade_id: 'f1', session: '2026-11-06', earlier_session: true},
  {time: '2026-11-06T08:44:24+00:00', side: 'BUY', qty: 30, price: 370.2, trade_id: 'f5', session: '2026-11-06', earlier_session: true},
  {time: '2026-11-06T08:44:24+00:00', side: 'BUY', qty: 35, price: 370.2, trade_id: 'f5', session: '2026-11-06', carried: true},
  {time: '2026-11-09T04:30:00+00:00', side: 'SELL', qty: 65, price: 493.25, trade_id: 'm1'}];
const item = extra => ({fills: FILLS, events: [], review: {checks: []}, ...extra});
const rows = html => (html.match(/data-testid="trade-fills"[\s\S]*?<\/table>/)?.[0].match(/<tr>/g) || []).length - 1;

describe('T-3739 a carried trade lists every fill', () => {
  it('shows the earlier days\' fills with the last day\'s, one row per fill part', () => {
    const html = renderWithQuery(<ClosedFileView row={ROW} item={item({})} error="" now={NOW} />);
    expect(rows(html)).toBe(5);
    expect(html).toContain('201.60');
    expect(html).not.toContain('data-testid="fills-earlier-note"');
  });
  it('says when the earlier days\' fills were not kept', () => {
    const why = 'the fills of the lots this trade sold on earlier days were not kept with it';
    const html = renderWithQuery(<ClosedFileView row={ROW} item={item({fills: FILLS.slice(3), fills_earlier_reason: why})} error="" now={NOW} />);
    expect(html).toContain(`data-testid="fills-earlier-note">Earlier days: ${why}.<`);   // old: nothing said
  });
});
