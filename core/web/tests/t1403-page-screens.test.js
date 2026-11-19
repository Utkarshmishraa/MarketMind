import {describe, expect, it} from 'vitest';
import {overallKpi, serviceCards, overallChange, overallParts} from '../components/system/system-screens';
import {kiteAccountsKpis, kiteUseFigure} from '../components/system/kite-accounts-model';
import {kiteUsageRows} from '../components/system/kite-usage';
import {paperKpi} from '../components/paper-ledger/paper-board';
import {newsKpis} from '../components/ai/news/news-screens';
import {chartKpis} from '../components/chart/chart-kpis';
import {candleSession} from '../lib/market-day';
import {BOARD_AI_ON} from './e2e/support/ops-board-fixture';
import LIVE_BOARD from './fixtures/t1623-board-live-24-oct.json';

// T-1403 P5-P8 (T-1394 sections 6.5-6.8): the pure KPI / card mappers of System › Health, Backtest, News (feed failures; the
// rest of News: t2490-news-view.test.tsx) and Charts.
// SIMULATED bodies shaped like the real payloads; each KPI names its source field; unknown stays unknown (never 0).
const byId = list => Object.fromEntries(list.map(k => [k.id, k]));
const NOW = Date.parse('2026-10-23T12:03:00+05:30');

describe('System › Services and jobs (T-2507: Jobs joined it; Kite API use is on Kite and accounts)', () => {
  it('its own tile is Overall (the jobs tiles are jobs-model.js); Nightly jobs, Incidents, Kite API use and Data tiles are gone', () => {
    expect(overallKpi({board: BOARD_AI_ON})).toMatchObject({id: 'overall', value: 'Slow', state: 'act', change: 'Market data'});
    expect(overallKpi({board: undefined})).toMatchObject({value: null, loading: true});
    expect(overallKpi({board: null, failed: true})).toMatchObject({value: null, reason: 'the operations board did not answer'});
  });
  it('T-1623: Overall names the part', () => {
    const head = over => ({...BOARD_AI_ON, header: {...BOARD_AI_ON.header, ...over}});
    expect(overallChange(head({degrading: ['market-data', 'broker', 'web']}))).toBe('Market data +2');
    expect(overallChange(head({degrading: []}))).toBe('Market data +2');   // the WARN / FAULT cards: market data, jobs, web
    expect(overallChange({header: {overall: 'OK', degrading: []}, cards: []})).toBe('all parts OK');
    for (const b of [head({degrading: ['market-data']}), head({degrading: ['collector', 'web']})]) expect(overallChange(b).length).toBeLessThanOrEqual(15);
    // live 24 Oct: FAULT from the expired Kite login (header.causes), cards OK but slowing -> the Kite login, not a card
    expect(overallChange(LIVE_BOARD)).toBe('Kite login');
    expect(overallParts(LIVE_BOARD)).toMatchObject({heading: 'Fault', reasons: ['Kite login: Kite rejected the access token: log in again']});
    // T-2232: DEGRADED with every card OK and nothing slowing names the server's own WARN causes
    const okCards = BOARD_AI_ON.cards.map(c => ({...c, health: 'OK'}));
    const causes = [{id: 'http_5xx', label: 'Server errors', status: 'WARN', reason: '9 HTTP 5xx answer(s) in the window'},
      {id: 'slow', label: 'Slow pages and APIs', status: 'WARN', reason: 'Market data: Option quotes answers in 2.0 s (budget 500 ms)'}];
    const degraded = {...BOARD_AI_ON, cards: okCards, header: {...BOARD_AI_ON.header, overall: 'DEGRADED', degrading: [], causes}};
    expect(overallChange(degraded)).toBe('Server errors +1');
    expect(overallParts(degraded)).toMatchObject({heading: 'To check', names: ['Server errors', 'Slow pages and APIs']});
    const bare = {...degraded, header: {...degraded.header, causes: []}};
    expect([overallChange(bare), overallParts(bare).none]).toEqual(['no part named', 'no part named']);
  });
  it('one card per platform service (not AI), the answer first; "Slow replies", never p95, on the card face', () => {
    const cards = serviceCards(BOARD_AI_ON);
    expect(cards.map(c => c.id)).not.toContain('svc-ai');
    expect(cards.find(c => c.id === 'svc-market-data')).toMatchObject({degrading: true});
    expect(cards.every(c => ['Running', 'Check', 'Fault', 'Unavailable'].includes(c.word))).toBe(true);
    const withLatency = cards.filter(c => /Slow replies/.test(c.line));
    expect(withLatency.length).toBeGreaterThan(0);
    for (const c of cards) expect(c.line).not.toMatch(/\bp95\b/);
  });
  it('Kite and accounts: Kite API use shows the busiest family against its limit ("x of n/s"); the rows per family', () => {
    const usage = {status: 'NEAR_LIMIT', families: {
      quote: {status: 'NEAR_LIMIT', limit_per_second: 1, last_minute: {per_second: 0.9, percent_of_limit: 90}},
      historical: {status: 'OK', limit_per_second: 3, last_minute: {per_second: 0.3, percent_of_limit: 10}}}};
    const fig = kiteUseFigure(usage);
    expect(fig).toMatchObject({value: '0.9 of 1/s', family: 'Quotes', percent: 90});
    expect(kiteUseFigure(BOARD_AI_ON.header.kite_usage).value).toBe('0 of ?/s');   // no last-minute counts: never a made-up limit
    expect(kiteUseFigure(null)).toBeNull();
    const k = byId(kiteAccountsKpis({state: {code: 'CONNECTED', tone: 'ok', validUntil: '06:00 tomorrow', line: 'x'}, usage}));
    expect(Object.keys(k)).toEqual(['login', 'use']);   // UI refinement K4: the broker accounts are their card's
    expect(k.login).toMatchObject({value: 'Logged in', change: 'until 06:00 tomorrow'});
    expect(k.use).toMatchObject({value: fig.value, state: 'act'});
    expect(kiteUsageRows(usage).map(r => r.id)).toEqual(['quote', 'historical', 'other']);
    expect(byId(kiteAccountsKpis({state: null, usage: null, boardFailed: true})).use.reason).toBe('the operations board did not answer');
  });
});

describe('Charts', () => {
  const t0 = Math.floor(Date.parse('2026-10-08T09:15:00+05:30') / 1000);
  const closed = [0, 1, 2].map(i => ({time: t0 + i * 300, open: 100 + i, high: 103 + i, low: 99 + i, close: 101 + i, volume: 10}));
  // T-2376: the Tracker sends the stop in force (level_sources.in_force, T-2050); raw levels are never read for the stop
  const trade = {status: 'OPEN', side: 'BUY', quantity: 130, levels: {status: 'AVAILABLE', current_stop: 98, targets: [110]},
    level_sources: {in_force: {stop: 98, source: 'MIA_RULE'}, mia: {stop: 98}}};
  it('Price now, rupees to the stop and to Target 1 for the quantity, chart high-low, volume (T-2507: five tiles, no Last candle)', () => {
    const kpis = chartKpis({d: {closed, lastPrice: 103, age: {tone: 'LIVE', secs: 3}}, view: {option: true, trade}, staleSeconds: 60});
    expect(kpis.map(k => k.label)).toEqual(['Price now', 'To your stop', 'To Target 1', 'Chart high-low', 'Volume today']);
    const v = byId(kpis);
    expect(v.price).toMatchObject({label: 'Price now', value: '103.00', unit: 'premium', state: 'ok', ageS: 3});
    expect(v.stop).toMatchObject({value: '5.00', unit: 'away', change: '−₹650'});
    expect(v.t1).toMatchObject({value: '7.00', unit: 'to go', change: '+₹910'});
    expect(v.range.value).toBe('6.00');
    expect(v.volume).toMatchObject({value: '30', unit: 'units'});   // T-3989: F&O volume is units, not contracts
    expect(v.candle).toBeUndefined();   // T-2507: the newest candle's time is the chart corner's age
    expect(candleSession(closed)).toMatchObject({open: 100, high: 105, low: 99, volume: 30});
  });
  it('T-1478: the Price now change names its basis (from the open), never a bare % beside the strip\'s prev-close %', () => {
    const v = byId(chartKpis({d: {closed, lastPrice: 103, age: {tone: 'LIVE', secs: 3}}, view: {option: true, trade}, staleSeconds: 60}));
    expect(v.price.change).toBe('+3.0 % from the open');
    expect(v.price.detail).toMatch(/Change: from the shown session's first candle open to the price now \(not the previous close the market strip uses\)\.$/);
  });
  // UI WP-2 (spec CH1, owner review 17 Nov 2026): no "Top strip", "No trade" or "None" tiles: an index shows its price and
  // its change from the open; without an open trade the stop and Target 1 tiles are the nearest levels above and below
  const lines = [{title: 'PDH 108', price: 108, group: 'prev'}, {title: 'PDL 96', price: 96, group: 'prev'}, {title: 'ORH 105', price: 105, group: 'orb'},
    {title: 'RNG H 104', price: 104, group: 'range'}];
  it('no open trade: the nearest level above and below; an index shows its price and its change from the open', () => {
    const v = byId(chartKpis({d: {closed, lastPrice: 103, age: {}, indexSeries: true, lines}, view: {option: false, trade: null}}));
    expect(v.price).toMatchObject({label: 'Price now', value: '103.00'});
    expect(v.price.change).toBeUndefined();
    expect(v.change).toMatchObject({label: 'From the open', value: '+3.00 %'});
    expect(v.above).toMatchObject({label: 'Level above', value: '2.00', change: '105.00', detail: 'Opening range high at 105.00'});
    expect(v.below).toMatchObject({label: 'Level below', value: '7.00', detail: 'Yesterday low at 96.00'});
    expect(v.stop).toBeUndefined();
    expect(v.volume).toBeUndefined();
    const all = chartKpis({d: {closed, lastPrice: 103, age: {}, indexSeries: true, lines}, view: {trade: null}});
    for (const k of all) expect(String(k.value)).not.toMatch(/^(Top strip|No trade|None|Trade shut)$/);
    const shut = byId(chartKpis({d: {closed, lastPrice: 103, age: {}, lines}, view: {option: true, trade: {...trade, status: 'CLOSED'}}}));
    expect(shut.stop).toBeUndefined();
    expect(shut.above.value).toBe('2.00');
    expect(byId(chartKpis({d: {closed, lastPrice: 120, age: {}, lines}, view: {trade: null}})).above).toMatchObject({value: null, reason: 'no level drawn above the price'});
    expect(byId(chartKpis({d: {closed, lastPrice: 97, age: {}}, view: {option: true, trade}})).stop).toMatchObject({unit: 'past', state: 'crit'});
    expect(byId(chartKpis({d: {closed, lastPrice: 97, age: {tone: 'CLOSED'}}, view: {option: true, trade}})).stop).toMatchObject({unit: 'past', state: 'info', closed: true});
    expect(chartKpis({d: {closed: [], lastPrice: null, age: {}}, view: {}, loading: true}).every(k => k.loading)).toBe(true);
  });
  // T-2620: the strip added "Price now" once the subject was decided (an index while nothing is picked, then the open
  // trade's option): phone CLS 0.22. The strip has five tiles before and after the subject is known, loading or not.
  it('T-2620: five tiles before and after the subject is known', () => {
    const undecided = chartKpis({d: {closed: [], lastPrice: null, age: {}, indexSeries: true}, view: {option: false, trade: null, indexSeries: true}, loading: true});
    expect(undecided).toHaveLength(5);
    expect(undecided.every(k => k.loading)).toBe(true);
    for (const d of [{closed, lastPrice: 103, age: {}, indexSeries: true}, {closed, lastPrice: 103, age: {}}, {closed: [], lastPrice: null, age: {}}]) {
      for (const view of [{option: true, trade}, {option: false, trade: null}]) {
        expect(chartKpis({d, view, staleSeconds: 60}), JSON.stringify({index: d.indexSeries, option: view.option})).toHaveLength(5);
        expect(chartKpis({d: {...d, closed: [], lastPrice: null}, view, loading: true})).toHaveLength(5);
      }
    }
  });
});

// T-1435: the Feed KPI carries every failed source by name (reason, when), not only a count.
describe('News failed sources (T-1435)', () => {
  const EMPTY = {stories: [], view: {mine: [], watch: [], other: [], market: []}};
  const at = new Date(NOW - 60_000).toISOString();
  const body = {fetchedAt: at, ingestion: {sourceCount: 4, errors: [{source: 'Reuters RSS', error: 'timeout'}, {name: 'ET RSS', message: 'HTTP 503'}, 'plain', {}]}, items: []};
  it('names each source, reads other key names, and falls back to the feed read time', () => {
    const feed = byId(newsKpis([body], {...EMPTY, now: NOW})).feed;
    expect(feed).toMatchObject({value: 'Partial', change: '4 failed', reason: 'Failed: Reuters RSS, ET RSS, News source +1 more (4 outlets) · open for each source and what it costs'});
    expect(feed.failures).toMatchObject([
      {source: 'Reuters RSS', error: 'timeout', at, why: 'did not answer in time'},
      {source: 'ET RSS', error: 'HTTP 503', at, why: 'had an error on its side'},
      {source: 'News source', error: 'plain', at},
      {source: 'News source', error: 'Request failed', at}]);
  });
  it('no failures: an empty list and "all sources read"', () => {
    const feed = byId(newsKpis([{fetchedAt: at, ingestion: {sourceCount: 4}, items: []}], {...EMPTY, now: NOW})).feed;
    expect(feed).toMatchObject({value: 'OK', failures: []});
  });
});
