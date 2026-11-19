// Live 19 Nov 2026 (Trades under Both, follow-ups of T-4223 / T-4221): (1) "Closed · Thu 19 Nov" listed 301 trades of many
// days while Account B alone said 23: under Both the totals have no top-level week, so the list had no session and
// filtered nothing; (2) the strip draws at most kpiMax tiles and Both's six were each account's P&L from entry, Kite M2M
// and Open P&L, so no account's "Today after charges" showed.
// Fixed SIMULATED rows; behaviour, not layout. Fails on the old code: all three closed rows listed; no after-charges tile.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query.jsx';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {afterSource, sessionOf, totalsKpis} = await import('../lib/trade-totals');
const {default: TradesList} = await import('../components/trades/TradesList.jsx');
const {phoneOrder} = await import('../components/trades/TradesPage.jsx');

const today = over => ({net: 1200, open: 300, m2m: 650, m2m_source: 'kite', charges: 40, after_charges: 610, is_today: true,
  label: 'Thu 19 Nov', ...over});
const block = (letter, label) => ({account: {id: letter, letter, label}, today: today(), week: {net: 900, trades: 5, to: '2026-11-19'}});
const BOTH = {state: 'ok', accounts: [block('a', 'Account A'), block('b', 'Account B (main)')]};
const row = (id, day) => ({id, name: 'NIFTY NOV 25150 CE', day, net: 100, word: 'won', exit_at: `${day}T10:00:00+05:30`, qty: 65});

describe('Trades under Both', () => {
  it('the figures\' session is the accounts\' own week end', () => {
    expect(sessionOf(BOTH)).toBe('2026-11-19');
    expect(sessionOf(block('a', 'Account A'))).toBe('2026-11-19');
    expect(sessionOf({state: 'ok', accounts: []})).toBeNull();
    expect(sessionOf(null)).toBeNull();
  });

  it('Today lists the closed trades of that day only', () => {
    const view = {parts: {open: {state: 'ok', rows: [], groups: []}, sync: {word: 'ok'}, totals: BOTH,
      closed: {state: 'ok', rows: [row('t1', '2026-11-19'), row('t2', '2026-11-18'), row('t3', '2026-10-26')]}}};
    const html = renderWithQuery(<TradesList view={view} now={Date.parse('2026-11-19T10:10:00+05:30')} selectedId={null}
      onSelect={() => {}} onSync={() => {}} />);
    expect((html.match(/data-testid="closed-row"/g) || []).length).toBe(1);   // old: 3 (no session under Both)
  });

  it('the six tiles Both draws include each account\'s Today after charges', () => {
    const ids = phoneOrder(totalsKpis(BOTH)).slice(0, 6).map(t => t.id);
    expect(ids).toEqual(['today-a', 'today-b', 'm2m-a', 'm2m-b', 'after-a', 'after-b']);   // old: ... 'open-a', 'open-b'
  });

  it('zero charges are said as "no orders today", not as an unread figure', () => {
    expect(afterSource({after_charges: 47045.75, m2m_source: 'kite', charges: 0})).toBe('Kite M2M · no orders today, so no charges');
    expect(afterSource({after_charges: 610, m2m_source: 'kite', charges: 40})).toMatch(/^Kite M2M less ₹40/);   // unchanged
  });

  it('one account keeps its order', () => {
    const ids = phoneOrder(totalsKpis({state: 'ok', ...block('b', 'Account B (main)')})).map(t => t.id);
    expect(ids.slice(0, 4)).toEqual(['today', 'after', 'm2m', 'open']);   // T-4300: the day after charges leads the phone's four
  });
});
