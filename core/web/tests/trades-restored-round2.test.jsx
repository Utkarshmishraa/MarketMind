// Owner 11 Nov 2026, round 2 of the Trades audit: what the old page had and the rebuilt page still lacked: a closed
// trade's execution facts (lessons, orders and the book at placement), the partial-exit line of a position partly sold,
// a free date range in History with trades older than 30 days and the range's execution pattern line, REVIEW READY on
// a trade closed today and not opened yet, and the quick view on the trade's name. Fixed SIMULATED data; no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query.jsx';
import {executionOf, executionPattern, fmtWait} from '../components/trades/execution.js';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {ClosedFileView} = await import('../components/trades/TradeFile.jsx');
const {ClosedRow} = await import('../components/trades/TradesList.jsx');
const {PlanChips} = await import('../components/trades/OpenFacts.jsx');
const {RANGE_PATH, defaultRange, rangeView} = await import('../components/trades/history/RangeTrades.jsx');
const {historyCards} = await import('../components/trades/history/history-cards.jsx');

const NOW = Date.parse('2026-11-06T15:00:00+05:30');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();
const EXEC = {status: 'AVAILABLE', lesson: 'The exit waited 3 min at a limit above the bid.', entry_lesson: 'Entry filled at the ask.',
  basis: 'your Kite order history', entries: [{side: 'BUY', order_type: 'LIMIT', placed_at: '2026-11-06T09:31:00+05:30', filled_at: '2026-11-06T09:31:20+05:30',
    wait_s: 20, limit_price: 100, book_at_placement: {bid: 99.5, ask: 100, recorded_at: '2026-11-06T09:31:00+05:30'}, modifications: 0,
    liquidity: {day_lots: 4200, final: true, band: 'LIQUID'}}],
  exits: [{side: 'SELL', order_type: 'LIMIT', placed_at: '2026-11-06T10:20:00+05:30', filled_at: '2026-11-06T10:23:00+05:30', wait_s: 180,
    limit_price: 110, final_price: 109, modifications: 2, cancelled_attempts: [], liquidity: {}}]};
const ROW = {id: 'c1', name: 'Bank nifty put (simulated)', symbol: 'BANKNIFTY26NOV52000PE', underlying: 'BANKNIFTY', word: 'won', day: '2026-11-06', net: 900};

describe('Trades round 2 (owner 11 Nov 2026)', () => {
  it('a closed trade file shows its execution facts: the lessons and, folded, each order', () => {
    const ex = executionOf({execution: EXEC});
    expect(ex.rows.map(r => [r.role, r.wait, r.limit])).toEqual([['Entry', '20 s', '₹100.00'], ['Exit', '3 min', '₹110.00 → ₹109.00']]);
    expect(executionOf({}).available).toBe(false);
    expect(executionOf({execution: {status: 'UNAVAILABLE', reason: 'no order history read'}}).reason).toBe('no order history read');
    expect(fmtWait(3700)).toBe('1 h 1 min');
    const t = text(renderWithQuery(<ClosedFileView row={ROW} now={NOW} error="" item={{execution: EXEC, review: {checks: []}, fills: [], events: []}} />));
    expect(t).toContain('Exit: The exit waited 3 min at a limit above the bid.');
    expect(t).toContain('Entry: Entry filled at the ask.');
    expect(t).toContain('Orders and the book at placement');
  });
  it('the trade name opens its quick view, as on the old page', () => {
    const html = renderWithQuery(<ClosedFileView row={ROW} now={NOW} error="" item={{review: {checks: []}, fills: [], events: []}} />);
    expect(html).toContain('data-quick-view="open"');
    expect(html).toContain('aria-label="Open');
  });
  it('a position partly sold says so in its plan chips, the figures behind its ?', () => {
    const html = renderWithQuery(<PlanChips row={{id: 'o1', file: {partial: 'held 1 of 3 lots · realised +₹2,140 net · open +₹600 gross'}}} />);
    expect(text(html)).toContain('Partly sold');
    expect(html).toContain('title="Partly sold: held 1 of 3 lots · realised +₹2,140 net · open +₹600 gross"');
  });
  it('REVIEW READY marks a trade closed today until you open it', () => {
    // T-3811: the row carries its review state; the count is said once on the fold (no chip on every row)
    expect(renderWithQuery(<ClosedRow row={ROW} now={NOW} onSelect={() => {}} ready />)).toContain('data-review="ready"');
    expect(renderWithQuery(<ClosedRow row={ROW} now={NOW} onSelect={() => {}} ready />)).not.toContain('Review ready');
    expect(renderWithQuery(<ClosedRow row={ROW} now={NOW} onSelect={() => {}} />)).not.toContain('data-review');
  });
  it('History has a free date range with trades older than 30 days, its net and the execution pattern line', () => {
    expect(RANGE_PATH('2026-06-01', '2026-08-31')).toBe('/api/trades/personal/closed?from=2026-06-01&to=2026-08-31&account=b');
    expect(defaultRange(NOW)).toEqual({from: '2026-08-08', to: '2026-11-06'});
    const v = rangeView({items: [
      {id: 'a', name: 'Old one', net_pnl: -500, exit_at: '2026-07-02T10:00:00+05:30'},
      {id: 'b', name: 'Newer', net_since_entry: 1200, net_pnl: 1100, exit_at: '2026-08-20T10:00:00+05:30'},
      {id: 'c', name: 'No fills', exit_at: '2026-08-21T10:00:00+05:30'}],
    // T-3419: the range's sums are the server's own (core/trades/personal_routes.range_by_account), never added here
    accounts: [{account: {id: 'second', letter: 'b', label: 'Account B (main)'}, trades: 3, won: 1, lost: 1, net: 700, unknown: 1}],
    execution_summary: {text: 'exits waited 2 min on average; 3 of 5 above the bid', cut_basis: 'limit vs bid at placement'}});
    expect(v.rows.map(r => r.id)).toEqual(['c', 'b', 'a']);
    expect(v.summaries.map(s => [s.trades, s.won, s.lost, s.net, s.unknown])).toEqual([[3, 1, 1, 700, 1]]);
    expect(v.pattern).toEqual({text: 'exits waited 2 min on average; 3 of 5 above the bid', title: 'limit vs bid at placement', tiles: []});   // UI spec TH5: no exit counts, no tiles
    expect(executionPattern(null)).toBeNull();
    const cards = historyCards({history: {period: 'month', data: null, error: '', setPeriod: () => {}, retry: () => {}}});
    expect(cards.map(c => c.id)).toContain('range');
  });
});
