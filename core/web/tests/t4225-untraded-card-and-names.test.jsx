// T-4225 (live 19 Nov 2026, after the release): the Option chain 'Positions over time' card still stated 'Most put positions
// at 71700 · clear lead' and 'Puts vs calls 1.14' on the untraded BANKEX chain while the top tiles were right (the one
// read-marks rule, lib/read-marks.js); Charts named a leg 'NIFTY NOV 25400 CE' where Trades says 'NIFTY Nov 25400 Call';
// a stock chart has no candle from the closing auction's start and its footer did not say why. Fails on the old code.
// SIMULATED fixtures (the shared market-insight ones), fixed clock; visible text only.
import {describe, expect, it} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {OiSymbolBlock, oiFigures} from '../components/market-insight/OiAnalyticsTab.jsx';
import {contractLabel} from '../components/chart/model';
import {freezeFooter} from '../components/chart/teaching';
import * as F from './market-insight-fixtures.js';

const seen = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');
const row = (strike, ce, pe) => ({strike, ce_oi: ce, pe_oi: pe, ce_ltp: 400, pe_ltp: 1200});
const BANKEX = {...F.OI, symbol: 'BANKEX', atm_strike: 70300, spot_price: 70259, pcr: 1.14,
  walls: {...F.OI.walls, support_strike: 71700, support_strength: 'CLEAR', resistance_strike: 70000},
  strike_comparison: [row(70000, 5460, 1320), row(70100, 0, 0), row(70200, 60, 0), row(70300, 0, 0), row(70400, 0, 0), row(70500, 1620, 0), row(71700, 0, 18000)]};
const render = data => seen(renderWithQuery(<OiSymbolBlock symbol="BANKEX" data={data} loading={false} session={F.OPEN} now={F.NOW} />));

describe('T-4225: the Positions over time card follows the one read-marks rule', () => {
  it('an untraded chain states no walls, no ratio and no share, only that it is not traded', () => {
    expect(oiFigures(BANKEX).untraded).toBe(true);
    const text = render(BANKEX);
    expect(text).toContain('Not traded');
    expect(text).toMatch(/Puts vs calls · all recorded strikes Not traded/);   // old: 'Puts vs calls … 1.14'
    expect(text).toMatch(/Most put positions at Not traded/);   // old: 'Most put positions at 71700 · clear lead'
    expect(text).not.toMatch(/clear lead/);
  });
  it("the service's own mark (no_direction NO_TRADES) is enough, as on the tiles", () => {
    const marked = {...F.OI, no_direction: {word: 'NO_TRADES', reason: 'No trades near the price: far strikes only'}};
    expect(oiFigures(marked).untraded).toBe(true);
    expect(render(marked)).toMatch(/Most call positions at Not traded/);
  });
  it('a traded chain keeps its figures', () => {
    expect(oiFigures(F.OI).untraded).toBe(false);
    expect(render(F.OI)).toMatch(/Puts vs calls · all recorded strikes 1\.12/);
  });
});

describe('T-4225: one contract name on Charts and Trades', () => {
  it('Charts says a leg as the Trades page does', () => {
    expect(contractLabel({display_name: 'NIFTY NOV 25400 CE'})).toBe('NIFTY Nov 25400 Call');
    expect(contractLabel({tradingsymbol: 'NIFTY 17th w NOV 25200 PE'})).toBe('NIFTY 17 Nov 25200 Put');
    expect(contractLabel({display_name: 'BANKNIFTY JAN FUT'})).toBe('BANKNIFTY Jan future');
    expect(contractLabel({display_name: 'NIFTY NOV 25400 CE', kind: 'OPTION', expiry: '2026-11-25'})).toMatch(/^NIFTY Nov 25400 Call · exp /);
    expect(contractLabel({display_name: 'RELIANCE'})).toBe('RELIANCE');
  });
});

describe('T-4225: the stock chart footer says why there is no candle in the closing auction', () => {
  const zone = kind => ({kind, startText: '15:15', endText: '15:35', endsAtNow: false});
  it('a stock with no candle in the auction: no stock candle, stocks trade only in the auction', () => {
    expect(freezeFooter(zone('cas'), 0)).toBe('No stock candle 15:15–15:35: stocks trade only in the closing auction');
    expect(freezeFooter({...zone('cas'), endsAtNow: true}, 0)).toMatch(/^No stock candle from 15:15/);
  });
  it('the index keeps its flat candles, and a stock chart that has candles there keeps the plain footer', () => {
    expect(freezeFooter(zone('index'), 3)).toBe('Closing auction 15:15–15:35: hatched candles');
    expect(freezeFooter(zone('cas'), 2)).toBe('Closing auction 15:15–15:35: hatched candles');
    expect(freezeFooter(null)).toBe('');
  });
});
