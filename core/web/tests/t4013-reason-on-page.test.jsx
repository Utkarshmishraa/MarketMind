// T-4013 reopened (live 19 Nov 2026, Account B after a same-day re-entry): 'Today after charges', 'Net P&L from entry'
// and 'Open P&L' read "Not available" and the reason was only in each tile's tooltip; the Open P&L tile's own reason
// said "A position has no price yet" beside a live price. The page now says what is not known and why in plain sight
// (the list, under the plan line), in the service's words, and the Open P&L tile takes the service's reason.
// Fixed SIMULATED totals; behaviour, not layout. Fails on the old code: no such line, the wrong tile reason.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query.jsx';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {totalsKpis, unknownToday} = await import('../lib/trade-totals');
const {default: TradesList} = await import('../components/trades/TradesList.jsx');

const WEEK = {net: 900, trades: 5};
const today = over => ({net: 1200, open: 300, m2m: 650, m2m_source: 'kite', charges: 40, after_charges: 610, is_today: true, ...over});
const FILLS = 'NIFTY NOV 25150 CE: its Kite fills are not read yet.';

describe('T-4013 a figure of today that is not known says why on the page', () => {
  it('one line per account: which figures, and the service\'s reason', () => {
    const part = {state: 'ok', today: today({net: null, open: null, after_charges: null, help: 'NIFTY call: entry fills unknown for this leg',
      open_reason: FILLS, after_charges_reason: "today's charges are not known"}), week: WEEK};
    expect(unknownToday(part)).toEqual([`Net P&L from entry, Today after charges and Open P&L are not known yet: ${FILLS}`]);
    expect(totalsKpis(part).find(t => t.id === 'open').reason).toBe(FILLS);   // old: 'A position has no price yet.'
  });
  it('nothing to say when today is known, or when the strip shows an earlier session', () => {
    expect(unknownToday({state: 'ok', today: today(), week: WEEK})).toEqual([]);
    expect(unknownToday({state: 'ok', today: today({net: null, help: 'x', is_today: false}), week: WEEK})).toEqual([]);
    expect(unknownToday(null)).toEqual([]);
  });
  it('Both accounts: the line names its account', () => {
    const block = (letter, label, over) => ({account: {id: letter, letter, label}, today: today(over), week: WEEK});
    expect(unknownToday({state: 'ok', accounts: [block('a', 'Account A', {}),
      block('b', 'Account B (main)', {after_charges: null, after_charges_reason: "today's charges are not known (x)"})]}))
      .toEqual(["Account B (main): Today after charges is not known yet: today's charges are not known (x)."]);
  });
  it('the list shows the line in plain sight', () => {
    const view = {parts: {open: {state: 'ok', rows: [], groups: []}, closed: {state: 'ok', rows: []}, sync: {word: 'ok'},
      totals: {state: 'ok', today: today({open: null, open_reason: FILLS}), week: WEEK}}};
    const html = renderWithQuery(<TradesList view={view} now={Date.parse('2026-11-19T10:10:00+05:30')} selectedId={null} onSelect={() => {}} onSync={() => {}} />);
    expect(html).toMatch(/data-testid="today-unknown"[^>]*>Open P&amp;L is not known yet: NIFTY NOV 25150 CE: its Kite fills are not read yet\.</);
    const known = {parts: {...view.parts, totals: {state: 'ok', today: today(), week: WEEK}}};
    expect(renderWithQuery(<TradesList view={known} now={0} selectedId={null} onSelect={() => {}} onSync={() => {}} />)).not.toContain('today-unknown');
  });
});
