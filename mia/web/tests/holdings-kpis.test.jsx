// T-2507 C (design 8.2 Trades > Holdings): four tiles (Holdings value, Today, Total P&L, Needs a look); cash leaves the
// page (the Desk's Size card owns it) and the imported list is its own card, not a tile. The Needs a look card writes its
// rule on its face.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {holdingsKpis, kiteFigures} from '../components/portfolio/holdings-template.jsx';
import {buildHoldingsView, NEEDS_A_LOOK_RULE} from '../components/portfolio/holdings-view.js';
import {holdingsViewCards} from '../components/portfolio/holdings-cards.jsx';

const ROWS = [
  {symbol: 'SHIPWAVES', exchange: 'BSE', quantity: 20000, avgPrice: 12, ltp: 3.1, pnl: -178000, dayChangePct: -2},
  {symbol: 'RELIANCE', exchange: 'NSE', quantity: 3, avgPrice: 100, ltp: 125, pnl: 75, dayChangePct: 1.25},
];

describe('Trades > Holdings KPIs', () => {
  it('shows Holdings value, Today, Total P&L and Needs a look; no Cash, no Imported list', () => {
    const view = buildHoldingsView({rows: ROWS, stories: [], closed: false});
    const k = holdingsKpis({kite: kiteFigures(ROWS), kiteAt: '2026-10-30T10:00:00+05:30', needsLook: view.actNow.length, showRupees: true, closed: false});
    expect(k.map(t => t.label)).toEqual(['Holdings value', 'Today', 'Total P&L', 'Needs a look']);
    expect(k.map(t => t.id)).not.toContain('cash');
    expect(k.find(t => t.id === 'needs')).toMatchObject({value: '1', change: NEEDS_A_LOOK_RULE, numeric: 1});
    expect(k[0].change).toBe('2 stocks');
  });
  it('writes the rule on the Needs a look card', () => {
    const view = buildHoldingsView({rows: ROWS, stories: [], closed: false});
    const card = holdingsViewCards(view, {showRupees: true}).find(c => c.id === 'act-now');
    expect(card.title).toBe('Needs a look');
    expect(renderToStaticMarkup(card.body)).toContain('Down today and below your buy price');
  });
});
