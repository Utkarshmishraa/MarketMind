import {describe, expect, it} from 'vitest';
import {overallKpi, serviceCards, overallChange, overallParts} from '../components/system/system-screens';
import {kiteAccountsKpis, kiteUseFigure} from '../components/system/kite-accounts-model';
import {kiteUsageRows} from '../components/system/kite-usage';
import {familyKpis, familyCards, resultWord, shortDay} from '../components/backtesting/backtest-screens';
import {paperKpi} from '../components/paper-ledger/paper-board';
import {newsKpis} from '../components/ai/news/news-screens';
import {chartKpis, INDEX_PRICE_REASON} from '../components/chart/chart-kpis';
import {candleSession} from '../lib/market-day.js';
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
    const k = byId(kiteAccountsKpis({state: {code: 'CONNECTED', tone: 'ok', validUntil: '06:00 tomorrow', line: 'x'}, usage, accounts: [{id: 1, nickname: 'Main', active: true}]}));
    expect(Object.keys(k)).toEqual(['login', 'use', 'accounts']);
    expect(k.login).toMatchObject({value: 'Logged in', change: 'until 06:00 tomorrow'});
    expect(k.use).toMatchObject({value: fig.value, state: 'act'});
    expect(k.accounts).toMatchObject({value: '1', change: 'Main'});
    expect(kiteUsageRows(usage).map(r => r.id)).toEqual(['quote', 'historical', 'other']);
    expect(byId(kiteAccountsKpis({state: null, usage: null, boardFailed: true, accounts: null, accountsFailed: true})).use.reason).toBe('the operations board did not answer');
  });
});

describe('Backtest', () => {
  const fam = (family, side, trades, rs) => ({family, side, trades, expectancy_rs: rs, t1_rate: 0.5, from_session: '2016-10-21', to_session: '2026-10-01', certification: 'NOT_CERTIFIED'});
  const body = {state: 'OK', run: {finished_at: '2026-10-22T20:00:00Z'}, freshness: {state: 'CURRENT', stale: false, covered_through: '2026-10-21'},
    families: [fam('A', 'CE', 10, -390), fam('B', 'PE', 5, 140), fam('C', 'CE', 0, null)]};
  it('T-2491 / T-2507 five KPIs: Make money, Lose money, Passed all tests, Trades tested, Results as of (paper figures are Paper\'s)', () => {
    const v = byId(familyKpis({families: body}));
    expect(Object.keys(v)).toEqual(['made', 'lost', 'passed', 'trades', 'through']);
    expect(Object.values(v).map(k => k.label)).toEqual(['Make money', 'Lose money', 'Passed all tests', 'Trades tested', 'Results as of']);
    expect(v.made).toMatchObject({value: '1', unit: 'of 2', state: 'ok'});
    expect(v.lost).toMatchObject({value: '1', unit: 'of 2', state: 'info'});   // T-1535: a past loss is a fact, not the red act-now state
    expect(v.passed).toMatchObject({value: '0', unit: 'of 3', state: 'info'});
    expect(v.trades).toMatchObject({value: '15', change: '2016-2026'});
    expect(v.through).toMatchObject({value: '21 Oct', change: 'current', state: 'ok'});
    expect(byId(familyKpis({families: {...body, state: 'OLDER_VERSION'}})).through).toMatchObject({change: 'rules changed', state: 'act'});
  });
  it('an unreadable result says why; a paper ledger that did not answer says so', () => {
    expect(byId(familyKpis({families: {state: 'UNAVAILABLE', reason: 'no cache'}})).made.reason).toBe('Backtest results unavailable: no cache');
    expect(paperKpi(null, {paper: true}).reason).toBe('the paper ledger did not answer');
  });
  it('T-1434 separates scored trades from the minimum sample and names the family count', () => {
    const cells = Array.from({length: 22}, (_, i) => ({n: i < 2 ? 40 : i < 6 ? 8 : 7, status: i < 2 ? 'OK' : 'INSUFFICIENT_SAMPLE'}));
    const kpi = paperKpi({status: 'OK', min_n: 30, cells});
    expect(kpi).toMatchObject({value: '224', unit: 'trades', change: 'minimum 30 to judge', state: 'info'});
    expect(kpi.help).toContain('2 of 22 idea types have enough');
    expect(paperKpi({status: 'OK', cells: [{n: 3, status: 'INSUFFICIENT_SAMPLE'}]}))
      .toMatchObject({value: '3', change: 'minimum not reported', state: 'act'});
    expect(paperKpi({status: 'OK', min_n: 30, cells: []}))
      .toMatchObject({value: '0', change: 'minimum 30 to judge', state: 'act'});
  });
  it('one card per family and side: rupees after costs first, "Lost money in testing" (never "Unproven"), untested stays untested', () => {
    const {cards} = familyCards(body, () => '22 Oct');
    expect(cards.map(c => [c.id, c.value, c.tone])).toEqual([['fam-A-CE', '−₹390', 'loss'], ['fam-B-PE', '+₹140', 'gain'], ['fam-C-CE', 'Not tested', 'none']]);
    expect(resultWord(-1)).toBe('Lost money in testing');
    expect(shortDay('2026-10-21')).toBe('21 Oct');
  });
  it('T-1478: an idea type card says it is the idea type total over every cell, never one Desk card\'s cell', () => {
    const {cards} = familyCards({...body, families: [{...body.families[0], cells: 50}, {...body.families[1], cells: undefined}]}, () => '22 Oct');
    expect(cards[0].line).toMatch(/ · idea type total over 50 cells \(all regimes and symbols\)$/);
    expect(cards[1].line).toMatch(/ · idea type total over every cell \(all regimes and symbols\)$/);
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
    expect(v.volume).toMatchObject({value: '30', unit: 'contracts'});
    expect(v.candle).toBeUndefined();   // T-2507: the newest candle's time is the chart corner's age
    expect(candleSession(closed)).toMatchObject({open: 100, high: 105, low: 99, volume: 30});
  });
  it('T-1478: the Price now change names its basis (from the open), never a bare % beside the strip\'s prev-close %', () => {
    const v = byId(chartKpis({d: {closed, lastPrice: 103, age: {tone: 'LIVE', secs: 3}}, view: {option: true, trade}, staleSeconds: 60}));
    expect(v.price.change).toBe('+3.0 % from the open');
    expect(v.price.detail).toMatch(/Change: from the shown session's first candle open to the price now \(not the previous close the market strip uses\)\.$/);
  });
  it('no trade: the levels say so; an index shows no price (the header has it) and no volume; a stop already passed is red', () => {
    const v = byId(chartKpis({d: {closed, lastPrice: 103, age: {}, indexSeries: true}, view: {option: false, trade: null}}));
    // T-2907: the tile says why on its face (old: value null, drawn as a bare "Not available"); the reason stays its tooltip
    expect(v.price).toMatchObject({label: 'Price now', value: 'Top strip', reason: INDEX_PRICE_REASON});   // T-2620: the tile stays
    expect([v.stop.value, v.t1.value, v.volume.value]).toEqual(['No trade', 'No trade', 'None']);
    expect(byId(chartKpis({d: {closed, lastPrice: 103, age: {}}, view: {option: true, trade: {...trade, status: 'CLOSED'}}})).stop)
      .toMatchObject({value: 'Trade shut', reason: 'your trade on this symbol is closed'});
    expect(byId(chartKpis({d: {closed, lastPrice: 103, age: {}}, view: {option: false, trade: null}})).price.label).toBe('Price now');
    expect(v.stop.reason).toBe('no trade of yours on this symbol today');
    expect(v.volume.reason).toBe('indices have no traded volume');
    expect(byId(chartKpis({d: {closed, lastPrice: 97, age: {}}, view: {option: true, trade}})).stop).toMatchObject({unit: 'past', state: 'crit'});
    expect(byId(chartKpis({d: {closed, lastPrice: 97, age: {tone: 'CLOSED'}}, view: {option: true, trade}})).stop).toMatchObject({unit: 'past', state: 'info', closed: true});
    expect(chartKpis({d: {closed: [], lastPrice: null, age: {}}, view: {}, loading: true}).every(k => k.loading)).toBe(true);
  });
  // T-2620: the strip added "Price now" once the subject was decided (an index while nothing is picked, then the open
  // trade's option): phone CLS 0.22. The tile set is the same before and after the subject is known, loading or not.
  it('T-2620: the same five tiles in the same order before and after the subject is known', () => {
    const ids = kpis => kpis.map(k => k.id);
    const five = ['price', 'stop', 't1', 'range', 'volume'];
    const undecided = chartKpis({d: {closed: [], lastPrice: null, age: {}, indexSeries: true}, view: {option: false, trade: null, indexSeries: true}, loading: true});
    expect(ids(undecided)).toEqual(five);
    expect(undecided.every(k => k.loading)).toBe(true);
    for (const d of [{closed, lastPrice: 103, age: {}, indexSeries: true}, {closed, lastPrice: 103, age: {}}, {closed: [], lastPrice: null, age: {}}]) {
      for (const view of [{option: true, trade}, {option: false, trade: null}]) {
        expect(ids(chartKpis({d, view, staleSeconds: 60})), JSON.stringify({index: d.indexSeries, option: view.option})).toEqual(five);
        expect(ids(chartKpis({d: {...d, closed: [], lastPrice: null}, view, loading: true}))).toEqual(five);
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
    expect(feed).toMatchObject({value: 'Partial', change: '4 failed'});
    expect(feed.failures).toEqual([
      {source: 'Reuters RSS', error: 'timeout', at},
      {source: 'ET RSS', error: 'HTTP 503', at},
      {source: 'News source', error: 'plain', at},
      {source: 'News source', error: 'Request failed', at}]);
  });
  it('no failures: an empty list and "all sources read"', () => {
    const feed = byId(newsKpis([{fetchedAt: at, ingestion: {sourceCount: 4}, items: []}], {...EMPTY, now: NOW})).feed;
    expect(feed).toMatchObject({value: 'OK', failures: []});
  });
});
