// T-4187 (live 19 Nov 2026, Trades > Open): 'NIFTY NOV 25150 CE', 195 qty, in 220.5167, out 126.65, closed at 09:29:33, was
// listed four times: one row with its net (-19,458.51) and three 'not known' rows with other ids. The trades service
// served four rows for one close (reported); the list draws one. Real shape of the live rows, fixed clock, no pixels.
// Fails on the old code: the Closed list drew every served row and counted four.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query.jsx';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}), useSearchParams: () => new URLSearchParams('')}));
const {distinctTrades} = await import('../components/trades/trades-extras.js');
const {default: TradesList} = await import('../components/trades/TradesList.jsx');

const NOW = Date.parse('2026-11-19T13:00:00+05:30');
const close = (id, extra = {}) => ({id, name: 'NIFTY NOV 25150 CE', side: 'BUY', qty: 195, entry: 220.5167, exit: 126.65, day: '2026-11-19',
  exit_at: '2026-11-19T03:59:33+00:00', net: -19458.51, pct: -42.6, word: 'lost', ...extra});
const unknown = id => close(id, {net: null, pct: null, word: 'not known', help: 'its fills were not read'});
const other = close('8eabd44b82f2', {qty: 455, entry: 221.5286, exit: 204.0643, exit_at: '2026-11-19T05:00:18+00:00', net: -8287.95});

describe('one close is one row', () => {
  it('four served rows of the same close are one, the one with its net first or kept', () => {
    const rows = [unknown('6d71d4f407c3'), close('9ed20798e411'), unknown('6b2f8987523c'), unknown('15a57fe77239'), other];
    const one = distinctTrades(rows);
    expect(one.map(r => r.id)).toEqual(['9ed20798e411', '8eabd44b82f2']);   // the row with its net replaces the 'not known' one
    expect(distinctTrades([close('a'), unknown('b')]).map(r => r.id)).toEqual(['a']);
  });

  it('different fills, quantities, exit times or contracts stay separate rows', () => {
    const rows = [close('a'), close('b', {qty: 130}), close('c', {exit_at: '2026-11-19T04:00:33+00:00'}), close('d', {name: 'NIFTY NOV 25150 PE'}),
      close('e', {exit: 126.7}), close('f', {side: 'SELL'})];
    expect(distinctTrades(rows)).toHaveLength(6);
    expect(distinctTrades([close('x', {exit: null}), close('y', {exit: null})])).toHaveLength(2);   // no exit to compare: never merged
    expect(distinctTrades(null)).toEqual([]);
  });

  it('the Closed list draws the close once and counts one', () => {
    const view = {parts: {open: {state: 'ok', rows: []},
      closed: {state: 'ok', rows: [close('9ed20798e411'), unknown('6d71d4f407c3'), unknown('6b2f8987523c'), unknown('15a57fe77239'), other]},
      totals: {state: 'ok', today: {label: 'Thu 19 Nov', is_today: true}, week: {to: '2026-11-19'}}}};
    const html = renderWithQuery(<TradesList view={view} now={NOW} selectedId={null} onSelect={() => {}} onSync={() => {}} syncing={false} syncMsg="" tab="today" />);
    expect((html.match(/data-testid="closed-row"/g) || []).length).toBe(2);   // old: 5
    expect(html).not.toContain('Net not known');
  });
});
