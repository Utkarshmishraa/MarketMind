// T-3772 (Roadmap Phase 1): the carry check of the selected open position on Trades. The trades service builds it once a
// session at its carry time (core/trades/carry_check.py) and serves it in the open row's file; the card shows four facts
// (gap tonight, events before the next open, decay to the open, your hold rule) with the read's time and account, "not
// measured" where it is, and decides nothing (no carry-or-close line, no button). Fails on the old code: no CarryCheck
// component and no card. Fixed SIMULATED reads, static render, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {default: CarryCheck, carryFacts, carryWhen} = await import('../components/trades/CarryCheck.jsx');
const {tradesCards} = await import('../components/trades/TradesPage.jsx');

const AT = '2026-11-18T14:50:00+05:30';
const READ = {
  position_id: 'A', name: 'NIFTY 29 Dec 25000 CE', account: {id: 'second', letter: 'B', label: 'Account B'}, as_of: AT,
  session: '2026-11-18', current: true, label: 'Carry check: facts and your own hold rule for tonight. Information only: it decides nothing, never blocks and places no order',
  gap: {state: 'MEASURED', as_of: AT, gap_pct: 0.5, up: 1210.5, down: -1150.25, value_now: 15000, up_share_pct: 8.1, down_share_pct: -7.7,
    text: 'Gap risk tonight: NIFTY moving its typical overnight gap of 0.5% = +₹1,210 up, −₹1,150 down', basis: 'the median of 60 sessions'},
  events: {state: 'MEASURED', as_of: AT, events: [{name: 'US CPI release', line: 'US CPI release 18 Nov 19:00 IST'}],
    text: 'Events before the next open: US CPI release 18 Nov 19:00 IST'},
  theta: {state: 'MODELLED', as_of: AT, trading_clock: -95.4, calendar_clock: -310.2, text: 'Time decay to the next open: −₹95'},
  hold: {state: 'MEASURED', as_of: AT, span: [2, 3], day: 2, days_left: 1, owner_rule: true, advisory: true,
    text: 'Your rule (advisory): a monthly option 2-3 days; today is day 2; up to 1 more day within it'},
};
const NOT_MEASURED = {...READ, current: false, as_of: '2026-11-17T14:45:00+05:30',
  gap: {state: 'NOT_MEASURED', as_of: AT, gap_pct: null, text: 'Gap risk tonight: not measured (only 12 of the 60 sessions needed are recorded)'},
  events: {state: 'UNAVAILABLE', as_of: AT, events: [], text: 'Events before the next open: not read (the event read could not be reached)'},
  theta: {state: 'NOT_MEASURED', as_of: AT, text: 'Time decay to the next open: not measured (no implied volatility)'},
  hold: {state: 'NOT_APPLICABLE', as_of: AT, text: 'Your hold rule: it covers options only'}};

describe('T-3772 the carry check card', () => {
  it('shows the four facts as figures with the time and the account', () => {
    const html = renderToStaticMarkup(<CarryCheck read={READ} />);
    expect(html).toContain('today 14:50');
    expect(html).toMatch(/data-account="B"[^>]*>.*Account B/);
    const facts = Object.fromEntries(carryFacts(READ).map(f => [f.key, f]));
    expect(facts.gap.value).toBe('−₹1,150 / +₹1,211');
    expect(facts.gap.sub).toBe('0.5% gap down / up · -7.7% of the position');
    expect(facts.events).toMatchObject({value: '1 event', sub: 'US CPI release'});
    expect(facts.theta).toMatchObject({value: '−₹95', sub: 'model'});
    expect(facts.hold).toMatchObject({value: 'day 2 of 2-3', sub: '1 more day in your rule'});
    expect(facts.hold.help).toContain('Your rule (advisory)');
    expect(facts.gap.help).toContain('As of today 14:50');
  });

  it('says not measured, not read and not covered where the service says so, and labels an older read', () => {
    expect(carryWhen(NOT_MEASURED)).toBe('last read 17 Nov, 14:45');
    const facts = Object.fromEntries(carryFacts(NOT_MEASURED).map(f => [f.key, f.value]));
    expect(facts).toEqual({gap: 'not measured', events: 'not read', theta: 'not measured', hold: 'not covered'});
    const html = renderToStaticMarkup(<CarryCheck read={NOT_MEASURED} />);
    expect(html).toContain('data-current="false"');
    expect(html).not.toMatch(/₹/);   // no figure invented
  });

  it('an intraday product says it is not carried', () => {
    const html = renderToStaticMarkup(<CarryCheck read={{...READ, intraday: true, text: 'Intraday product (MIS): the broker squares it off before the close; it is not carried'}} />);
    expect(html).toContain('carry-intraday');
    expect(carryFacts({...READ, intraday: true})).toEqual([]);
  });

  it('decides nothing: no button, no carry-or-close words', () => {
    const html = renderToStaticMarkup(<CarryCheck read={READ} />).replace(/<[^>]+>/g, ' ');
    expect(html).not.toMatch(/\b(carry or close|close tonight|should|exit now|buy|sell)\b/i);
    expect(renderToStaticMarkup(<CarryCheck read={READ} />)).not.toContain('<button type="submit"');
  });

  it('is a Trades card of the selected open position only when a read is served', () => {
    const row = {id: 'A', name: 'NIFTY 29 Dec 25000 CE', file: {carry_check: READ}};
    const view = {parts: {open: {state: 'ok', rows: [row]}}};
    const cards = tradesCards({view, selected: {kind: 'open', row}, now: Date.parse(AT)});
    expect(cards.map(c => c.id)).toContain('carry');
    expect(cards.find(c => c.id === 'carry').title).toBe('Carry check');
    const none = tradesCards({view, selected: {kind: 'open', row: {...row, file: {}}}, now: Date.parse(AT)});
    expect(none.map(c => c.id)).not.toContain('carry');
  });
});
