// T-2446: Trades > Holdings page model: order (act now / watch / info), shares of the portfolio, sector wording, news match.
import {describe, expect, it} from 'vitest';
import {buildHoldingsView, knownSector, SECTOR_UNAVAILABLE} from '../components/portfolio/holdings-view.js';

const ROWS = [
  {symbol: 'AAA', quantity: 10, ltp: 100, avgPrice: 120, pnl: -200, dayChangePct: -2.5, sector: 'Unknown'},   // value 1000, down, underwater
  {symbol: 'BBB', quantity: 20, ltp: 100, avgPrice: 80, pnl: 400, dayChangePct: 1, sector: 'Banks'},          // value 2000
  {symbol: 'CCC', quantity: 10, ltp: 200, avgPrice: 150, pnl: 500, dayChangePct: -1, sector: 'Banks'},        // value 2000, down but in profit
  {symbol: 'DDD', quantity: 5, ltp: 100, avgPrice: 90, pnl: 50, dayChangePct: 0.5, sector: ''},               // value 500
];
const STORIES = [{title: 'DDD wins order', url: 'https://x.test/1', symbols: ['DDD', 'ZZZ'], published: '10:00', outlet: 'Wire'},
  {title: 'Other', symbols: ['QQQ']}];

describe('T-2446 holdings view', () => {
  it('orders act now, then watch, then info; biggest first inside a tier', () => {
    const v = buildHoldingsView({rows: ROWS, stories: STORIES, closed: false});
    expect(v.holdings.map((h) => [h.symbol, h.tier])).toEqual([['AAA', 'act'], ['CCC', 'watch'], ['DDD', 'watch'], ['BBB', 'info']]);
    expect(v.actNow.map((h) => h.symbol)).toEqual(['AAA']);
  });

  it('a fall while the market is closed is watch, not act now', () => {
    expect(buildHoldingsView({rows: ROWS, closed: true}).actNow).toEqual([]);
  });

  it('gives each holding its total P&L percent and share of the portfolio', () => {
    const v = buildHoldingsView({rows: ROWS});
    const aaa = v.holdings.find((h) => h.symbol === 'AAA');
    expect(aaa.pnlPct).toBeCloseTo(-100 * 200 / 1200, 5);
    expect(aaa.weightPct).toBeCloseTo(1000 / 5500 * 100, 5);
    expect(v.concentration.largest.pct).toBeCloseTo(2000 / 5500 * 100, 5);
    expect(v.concentration.topThreePct).toBeCloseTo(5000 / 5500 * 100, 5);
  });

  it('sectors use only a real sector; the rest says sector not available', () => {
    const v = buildHoldingsView({rows: ROWS});
    expect(v.sectors).toEqual([{sector: 'Banks', pct: expect.closeTo(4000 / 5500 * 100, 5)}]);
    expect(v.holdings.find((h) => h.symbol === 'AAA').sectorText).toBe(SECTOR_UNAVAILABLE);
    expect(v.sectorNote).toContain(SECTOR_UNAVAILABLE);
    const none = buildHoldingsView({rows: [ROWS[0]]});
    expect(none.sectorsKnown).toBe(false);
    expect(none.sectorNote).toContain(SECTOR_UNAVAILABLE);
    expect(knownSector({sector: 'Unknown'})).toBeNull();
  });

  it('T-2454: the server\'s NSE industry and its source are shown; "Sector not known" is counted, never a sector', () => {
    const SRC = 'NSE NIFTY 50 constituent list, Industry (https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv, 2026-10-01, FRESH)';
    const rows = [
      {symbol: 'INFY', quantity: 10, ltp: 100, pnl: 0, sector: 'Information Technology', sectorSource: SRC},   // 1000
      {symbol: 'SHIPWAVES', quantity: 10, ltp: 50, pnl: 0, sector: 'Sector not known', sectorSource: null},    // 500
      {symbol: 'XYZ', quantity: 5, ltp: 100, pnl: 0, sector: 'Sector not known'},                              // 500
    ];
    const v = buildHoldingsView({rows});
    expect(knownSector({sector: 'Sector not known'})).toBeNull();    // old code: "Sector not known" became a sector
    expect(v.sectors).toEqual([{sector: 'Information Technology', pct: expect.closeTo(50, 5)}]);
    expect(v.sectorSources).toEqual([SRC]);
    expect(v.sectorNote).toBe('Sector not known: 2 holdings, 50.0% of the portfolio');
    expect(v.holdings.find((h) => h.symbol === 'INFY').sectorSource).toBe(SRC);
    expect(v.holdings.find((h) => h.symbol === 'XYZ').sectorText).toBe('Sector not known');
  });

  it('says facts, never advice: down from cost, down today, news, rank', () => {
    const v = buildHoldingsView({rows: ROWS, stories: STORIES});
    expect(v.holdings.find((h) => h.symbol === 'AAA').why).toBe('down 16.7% from cost, down 2.5% today, 3rd largest holding');
    expect(v.holdings.find((h) => h.symbol === 'DDD').why).toBe('1 news story, 4th largest holding');
    const all = v.holdings.map((h) => h.why).join(' ');
    expect(all).not.toMatch(/exit|redeploy|rotate|buy|sell|add more|trim/i);
  });

  it('counts holdings left out for a missing price', () => {
    const v = buildHoldingsView({rows: [...ROWS, {symbol: 'NOPRICE', quantity: 3, ltp: null, avgPrice: null, pnl: null, dayChangePct: null}]});
    expect(v.excluded).toBe(1);
  });

  it('matches news to the symbols you hold only', () => {
    const v = buildHoldingsView({rows: ROWS, stories: STORIES});
    expect(v.withNews.map((h) => h.symbol)).toEqual(['DDD']);
    expect(v.withNews[0].news[0]).toMatchObject({title: 'DDD wins order', url: 'https://x.test/1'});
  });
});
