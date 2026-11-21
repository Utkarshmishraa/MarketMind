// D-41 (owner 21 Nov 2026): a trade entered on a live idea has the idea's stop as its stop at entry, and the Trades file says
// so in the one stop phrase the trades service sends ("stop from the idea's signal"); with the fallback to the fill-time stop
// its reason. Behaviour on a fixed SIMULATED row and clock (no pixels). Fails on the old file: it showed the stop alone.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query.jsx';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {OpenFile, ClosedFileView} = await import('../components/trades/TradeFile.jsx');

const NOW = Date.parse('2026-11-21T11:00:00+05:30');
const text = html => html.replace(/<(script|style)[\s\S]*?<\/\1>/g, ' ').replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&')
  .replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();
const OPEN = {id: 'o1', name: 'Midcap Nifty Nov 14375 call (simulated)', symbol: 'MIDCPNIFTY26NOV14375CE', side: 'BUY', qty: 120, lots: 1,
  entry: 127.95, now: {price: 130, at: '2026-11-21T10:59:00+05:30', word: 'live', help: 'live · Kite stream'}, pnl: 246, pnl_pct: 1.6,
  stop: 111.2, target: 150, word: 'hold', file: {}};
const CLOSED_ROW = {id: 'c1', rev: 'r1', name: OPEN.name, symbol: OPEN.symbol, side: 'BUY', qty: 120, entry: 127.95, exit: 140, net: 1400, pct: 9,
  r: 0.8, entry_at: '2026-11-21T10:37:00+05:30', exit_at: '2026-11-21T10:50:00+05:30', day: '2026-11-21', word: 'won', help: null};

describe('the stop the trade file shows says where it came from', () => {
  it('an open trade: the stop tile carries "stop from the idea\'s signal"; with no basis it says nothing more', () => {
    const t = text(renderWithQuery(<OpenFile row={{...OPEN, stop_note: "stop from the idea's signal"}} now={NOW} />));
    expect(t).toContain("Stop 111.20 stop from the idea's signal");
    expect(text(renderWithQuery(<OpenFile row={OPEN} now={NOW} />))).not.toContain('stop from');
  });
  it('a closed trade: the Stop line carries the phrase, the fallback its reason', () => {
    const item = {entry_price: 127.95, exit_price: 140, entry_at: '2026-11-21T10:37:00+05:30', exit_at: '2026-11-21T10:50:00+05:30',
      stop: 111.2, quantity: 120, net_since_entry: 1400, review: {checks: []}, fills: [], events: [], stop_note: "stop from the idea's signal"};
    expect(text(renderWithQuery(<ClosedFileView row={CLOSED_ROW} item={item} error="" now={NOW} />))).toContain("Stop at entry 111.20 · stop from the idea's signal");
    const reason = "stop from your fill (the idea's stop 130.00 is at or above your entry 127.95: a stop for a long sits below it)";
    expect(text(renderWithQuery(<ClosedFileView row={CLOSED_ROW} item={{...item, stop: 87.25, stop_note: reason}} error="" now={NOW} />))).toContain(`Stop at entry 87.25 · ${reason}`);
    expect(text(renderWithQuery(<ClosedFileView row={CLOSED_ROW} item={{...item, stop_note: null}} error="" now={NOW} />))).not.toContain('stop from');
  });
});
