// T-1811 (live check Sun 1 Nov 2026, /trades?tab=holdings): the KPI tiles said "Closed · 11:43" while the cards Keep an eye on,
// Concentration and sectors and Kite holdings said "STALE · 1 h" and each row "Quote time unavailable · snapshot read
// 1 h 35 min ago". The cards built their own age (no session answer). Now tiles, cards and rows share one age
// (holdingsAge) and one session answer: off-market the settled snapshot is "Closed" / "Last close", in session the
// 5-minute rule still marks it STALE. SIMULATED rows, fixed clocks. Fails on the old code (cards had no `closed`).
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {holdingsAge, holdingsKpis, kiteFigures} from '../components/portfolio/holdings-template.jsx';
import {buildHoldingsView} from '../components/portfolio/holdings-view.js';
import {holdingsViewCards} from '../components/portfolio/holdings-cards.jsx';
import QuoteAge from '../components/portfolio/QuoteAge';
import {ageChip} from '../lib/ui-core/age.js';

const {NOW} = vi.hoisted(() => ({NOW: Date.parse('2026-11-01T07:48:00Z')}));   // Sun 1 Nov 13:18 IST
vi.mock('../components/ui/use-now', () => ({useNow: () => NOW}));

const READ_AT = '2026-11-01T11:43:00+05:30';   // the snapshot was read 1 h 35 min earlier
const ROWS = [
  {symbol: 'SHIPWAVES', exchange: 'BSE', quantity: 20000, avgPrice: 12, ltp: 3.1, pnl: -178000, dayChangePct: -2},
  {symbol: 'RELIANCE', exchange: 'NSE', quantity: 3, avgPrice: 100, ltp: 125, pnl: 75, dayChangePct: 1.25},
  {symbol: 'TCS', exchange: 'NSE', quantity: 2, avgPrice: 3000, ltp: 3100, pnl: 200, dayChangePct: -0.5},
];
const chips = items => items.filter(c => c.asOf !== undefined).map(c => [c.id || c.title, ageChip({asOf: c.asOf, now: NOW, staleAfterS: c.staleAfterS, closed: c.closed}).chip]);
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();

describe('Holdings off-market: tiles, cards and rows say the same (T-1811)', () => {
  const view = buildHoldingsView({rows: ROWS, stories: [], closed: true});
  const kpis = holdingsKpis({kite: kiteFigures(ROWS), kiteAt: READ_AT, needsLook: view.actNow.length, showRupees: true, closed: true});
  const cards = holdingsViewCards(view, {showRupees: true, kiteAt: READ_AT, closed: true});
  it('no card or tile with an age shows a chip off-market (the top bar says the time), as the tiles; none is STALE', () => {
    const all = [...chips(kpis), ...chips(cards)];
    expect(cards.map(c => c.title)).toEqual(expect.arrayContaining(['Keep an eye on', 'Concentration and sectors']));
    expect(all.length).toBeGreaterThanOrEqual(6);
    all.forEach(([, chip]) => expect(chip).toBe(''));
  });
  it('the tiles and the cards take the one age', () => {
    expect(holdingsAge(READ_AT, true)).toEqual({asOf: READ_AT, staleAfterS: 300, closed: true});
    kpis.forEach(k => expect({asOf: k.asOf, staleAfterS: k.staleAfterS, closed: k.closed}).toEqual(holdingsAge(READ_AT, true)));
  });
  it('a row without a quote time says it is the last close and when it was read', () => {
    expect(text(renderToStaticMarkup(<QuoteAge checkedAt={READ_AT} closed />))).toBe('Last close · read 1 Nov, 11:43');
  });
});

describe('Holdings in session: the freshness rule stays (T-1811)', () => {
  it('a snapshot read 1 h 35 min ago is STALE on the cards and the tiles alike', () => {
    const view = buildHoldingsView({rows: ROWS, stories: [], closed: false});
    const kpis = holdingsKpis({kite: kiteFigures(ROWS), kiteAt: READ_AT, needsLook: view.actNow.length, showRupees: true, closed: false});
    const cards = holdingsViewCards(view, {showRupees: true, kiteAt: READ_AT, closed: false});
    [...chips(kpis), ...chips(cards)].forEach(([, chip]) => expect(chip).toBe('STALE · 1 h'));
    expect(text(renderToStaticMarkup(<QuoteAge checkedAt={READ_AT} />))).toBe('Quote time unavailable · snapshot read 1 h 35 min ago');
  });
});
