// T-3178: off-market and before the open, the Trades page's closed list and Net tile detail belong to the session its figures
// are from (the Tracker's day.view, shared.session), never to the calendar day. Fails on the old code: Saturday listed Friday's
// exits under Earlier, and Friday's kept net sat over Saturday's charges table and entry count.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {buildLanes, closedLaneEmpty, closedLaneTitle} from '../components/personal/model';
import {tradesKpis} from '../components/personal/trades-kpis';
import PnlContractFigures from '../components/personal/PnlContractFigures';

const SATURDAY = Date.parse('2026-11-07T05:00:00Z');   // Sat 7 Nov 10:30 IST
const VIEW = {session: '2026-11-06', is_today: false, words: 'Fri 6 Nov'};
const closedAt = at => ({id: at, status: 'CLOSED', exit_at: at});
const FRIDAY_EXIT = '2026-11-06T09:30:00Z', THURSDAY_EXIT = '2026-11-05T09:30:00Z';

describe('Closed list by session', () => {
  const trades = {items: [closedAt(FRIDAY_EXIT), closedAt(THURSDAY_EXIT)]};

  it("lists the view's session on a day with no session", () => {
    const lanes = buildLanes({positions: {items: [], day: {view: VIEW}}, trades, now: SATURDAY});
    expect(lanes.closedToday.map(r => r.id)).toEqual([FRIDAY_EXIT]);
    expect(lanes.earlier.map(r => r.id)).toEqual([THURSDAY_EXIT]);
  });

  it('keeps to the calendar day while the page has no view, and in session the two are one day', () => {
    expect(buildLanes({positions: {items: []}, trades, now: SATURDAY}).closedToday).toEqual([]);
    const friday = Date.parse('2026-11-06T10:00:00Z');
    const lanes = buildLanes({positions: {items: [], day: {view: {session: '2026-11-06', is_today: true}}}, trades, now: friday});
    expect(lanes.closedToday.map(r => r.id)).toEqual([FRIDAY_EXIT]);
  });

  it('names the session it lists', () => {
    expect(closedLaneTitle(VIEW)).toBe('Closed · Fri 6 Nov');
    expect(closedLaneEmpty(VIEW)).toBe('No trades closed on Fri 6 Nov');
    expect(closedLaneTitle({session: '2026-11-06', is_today: true})).toBe('Closed today');
    expect(closedLaneEmpty(null)).toBe('No trades closed today');
  });
});

describe('Net tile detail', () => {
  const detail = (dayNet, view) => {
    const day = {date: '2026-11-07', trades: 0, charges_breakdown: {brokerage: 40}, day_net: dayNet};
    const strip = {view, trades: {value: 0}};
    const net = tradesKpis({day, strip, lanes: {open: [], closedToday: []}, ctx: {strip, day}})[0];
    return renderToStaticMarkup(net.detail);
  };
  const FIGS = {value: 900, gross: 1000, closed_gross: 1000, open_gross: 0, charges: 100, charges_closed: 100, charges_open: 0, legs: 2, date: '2026-11-06'};

  it("a kept figure's detail is that session's: no calendar day's table or count under it", () => {
    const html = detail({...FIGS, state: 'MARKET_CLOSED', kept: true, label: 'Closed · 6 Nov'}, VIEW);
    expect(html).toContain('Charges paid on Fri 6 Nov');
    expect(html).not.toContain('charges-breakdown');
    expect(html).not.toContain('Trades opened today');
  });

  it('a live figure keeps its breakdown and the count', () => {
    const html = detail({...FIGS, state: 'OPEN'}, {session: '2026-11-06', is_today: true, words: 'Fri 6 Nov'});
    expect(html).toContain('Charges paid today');
    expect(html).toContain('charges-breakdown');
    expect(html).toContain('Trades opened today');
  });
});

describe("A row's day figures", () => {
  const row = {pnl_today: 500, charges_today: 20, net_today: 480};

  it('carry the session name off-market and "today" in session', () => {
    expect(renderToStaticMarkup(<PnlContractFigures items={row} scope="today" dayWords="Fri 6 Nov" />)).toContain('P&amp;L · Fri 6 Nov');
    const live = renderToStaticMarkup(<PnlContractFigures items={row} scope="today" />);
    expect(live).toContain('P&amp;L today');
    expect(live).not.toContain('Fri 6 Nov');
  });
});
