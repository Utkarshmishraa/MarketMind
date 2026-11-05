// T-2791 + T-2794 (5 Nov 2026, Trades). Fixed data; fails on the old code.
// T-2791: off-market "Net today" said "Closed · 4 Nov · last price 02:56" (02:56 was the positions READ, not a price
// time). Now the change line is "Closed · 4 Nov" and the tooltip names the prices' basis and the read: "prices: Wed 4 Nov
// close · read 02:56". T-2794: the Events list said "Personal opened · 514.80" (the price that traded when the position
// was first seen) while the entry was 519.60; it now says the entry the page uses.
import {describe, expect, it} from 'vitest';
import {dayNetKpi} from '../lib/personal-trades.js';

const NET = {version: 'DAY_NET_V2', value: 7767.4, gross: 8403, closed_gross: -3800.75, open_gross: 12203.75, charges: 635.6,
  legs: 8, open_legs: 4, date: '2026-11-04', state: 'MARKET_CLOSED', stale: false, as_of: '2026-11-04T21:26:00Z',
  label: 'Closed · 4 Nov', price_basis: 'Wed 4 Nov close', price_time: 'read 02:56', source: 'Trade Tracker'};

describe('T-2791: the closed day net says the session, the read time only in the tooltip', () => {
  it('change line is the session; the tooltip source names the price basis and the read', () => {
    const kpi = dayNetKpi({day_net: NET});
    expect(kpi.change).toBe('Closed · 4 Nov');
    expect(kpi.change).not.toMatch(/\d\d:\d\d/);
    expect(kpi.source).toContain('prices: Wed 4 Nov close · read 02:56');   // old: no price basis at all
    expect(kpi.source).not.toContain('last price');
  });

  it('in the session there is no price-basis line', () => {
    const kpi = dayNetKpi({day_net: {...NET, state: 'LIVE', label: 'live'}});
    expect(kpi.source).not.toContain('prices:');
  });
});

describe('T-2794: the opened event says the entry the page uses', () => {
  it('Opened · BUY 65 · average ₹519.60, never the first-seen 514.80', async () => {
    const {eventLine} = await import('../components/personal/TradeFile.jsx');
    const e = {type: 'PERSONAL_OPENED', at: '2026-11-03T08:23:09Z', price: 514.8, traded: 514.8, level: null, entry: 519.6,
      side: 'BUY', quantity: 65, message: 'Opened 3 Nov 13:53 · BUY 65 · traded ₹514.80 when first seen; average now ₹519.60.'};
    expect(eventLine(e)).toBe('Opened · BUY 65 · average ₹519.60');            // old: "Personal opened · 514.80"
    expect(eventLine({...e, entry: undefined})).toBe('Personal opened · 514.80');   // an older service: unchanged
  });
});
