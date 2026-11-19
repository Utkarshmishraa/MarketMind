// T-4015 / T-3930 (17 Nov 2026 click audit, Trades > History, account B: 'SENSEX 12 Nov 82600 Call ... Out 0.05 ...
// Fri 13 Nov 08:51 ... Net not known'): a trade held into its expiry is now booked at its settlement. Its file says so
// in plain words (it was not sold), names the index close it settled on and, when its fills were not kept, says the
// entry charges are an estimate. Fixed SIMULATED rows, fixed clock; behaviour, not layout.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query.jsx';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {ClosedFileView} = await import('../components/trades/TradeFile.jsx');

const NOW = Date.parse('2026-11-19T11:20:00+05:30');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
const ROW = {id: 'b1', rev: 'r1', name: 'SENSEX 12th w NOV 82600 CE', symbol: 'SENSEX26N1282600CE', side: 'BUY', qty: 60,
  entry: 15.4, exit: 0, net: -946.12, pct: -100, r: null, exit_at: '2026-11-12T15:40:00+05:30', day: '2026-11-12', word: 'lost'};
const NOTE = 'Entry charges are an estimate: this trade\'s fills were not kept, so its entry is counted as one order at your average price. An expiry has no exit order.';
const ITEM = {fills: null, fills_reason: 'not kept', events: [], review: {checks: []}, close_kind: 'EXPIRY_SETTLEMENT',
  entry_price: 15.4, exit_price: 0, exit_at: '2026-11-12T10:10:00+00:00', gross_since_entry: -924, charges_since_entry: 22.12,
  net_since_entry: -946.12, exit_source: 'UNKNOWN', expiry_settlement: {state: 'EXPIRED_WORTHLESS', final_price: 82410.35}};

describe('T-4015 a trade held into expiry reads settled', () => {
  it('says it was settled, on which index close, and labels estimated entry charges', () => {
    const t = text(renderWithQuery(<ClosedFileView row={ROW} item={{...ITEM, charges_since_entry_note: NOTE}} error="" now={NOW} />));
    expect(t).toContain('Expired and settled: the index closed at 82,410.35.');
    expect(t).toContain('Entry charges are an estimate');
    expect(t).not.toContain('Net not known');
  });
  it('a trade closed by its own sale shows no settlement line', () => {
    const html = renderWithQuery(<ClosedFileView row={ROW} item={{...ITEM, close_kind: 'EXIT_FILLS', expiry_settlement: null}} error="" now={NOW} />);
    expect(html).not.toContain('data-testid="settled-note"');
  });
});
