// T-3934 (17 Nov 2026 click audit, Trades > Open, in session): every position's Position now card had the row
// "GIFT NIFTY read —". Root cause: the open file always drew the row and put a dash for a leg the trades service sent
// no GIFT read for (gift null: the read is a before-the-open estimate). Now the row is drawn only with a read, as the
// list row does. Fixed SIMULATED row, fixed clock; behaviour, not layout. Fails on the old code: the dash row is drawn.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query.jsx';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {OpenFile} = await import('../components/trades/TradeFile.jsx');

const NOW = Date.parse('2026-11-17T11:20:00+05:30');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
const ROW = {id: 'o1', name: 'NIFTY 17th w NOV 25200 CE', symbol: 'NIFTY26N1725200CE', underlying: 'NIFTY', side: 'BUY', qty: 130, lots: 2,
  entry: 100, now: {price: 110, at: '2026-11-17T11:19:00+05:30', word: 'live'}, pnl: 1300, pnl_pct: 10, stop: 92, target: 120,
  opened_at: '2026-11-17T09:40:00+05:30', word: 'hold', keep: null, alert: null, gift: null, file: {targets: []}};

describe('T-3934 the GIFT NIFTY read row of an open position', () => {
  it('is left out when the service sent no read for the leg (in session)', () => {
    const html = renderWithQuery(<OpenFile row={ROW} now={NOW} />);
    expect(html).not.toContain('data-testid="gift-read"');
    expect(text(html)).not.toContain('GIFT NIFTY read');            // old: "GIFT NIFTY read —"
    expect(text(html)).toContain('Last alert');                     // the other signal rows stay
  });
  it('is drawn with its word and its sentence when there is a read', () => {
    const html = renderWithQuery(<OpenFile row={{...ROW, gift: {word: 'against', help: 'Against this bought call: NIFTY is read to open lower.'}}} now={NOW} />);
    expect(text(html)).toContain('GIFT NIFTY read against');
    expect(html).toContain('title="Against this bought call: NIFTY is read to open lower."');
  });
});
