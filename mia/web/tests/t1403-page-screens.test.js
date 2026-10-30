import {describe, expect, it} from 'vitest';
import {healthKpis, serviceCards, jobsCard, kiteUseRows, jobsHealth, incidentsState, overallChange, overallParts} from '../components/system/system-screens';
import {familyKpis, familyCards, paperKpi, resultWord, shortDay} from '../components/backtesting/backtest-screens';
import {newsKpis} from '../components/ai/news/news-screens';
import {chartKpis, sessionOf} from '../components/chart/chart-kpis';
import {BOARD_AI_ON} from './e2e/support/ops-board-fixture';
import LIVE_BOARD from './fixtures/t1623-board-live-24-oct.json';

// T-1403 P5-P8 (T-1394 sections 6.5-6.8): the pure KPI / card mappers of System › Health, Backtest, News and Charts.
// SIMULATED bodies shaped like the real payloads; each KPI names its source field; unknown stays unknown (never 0).
const byId = list => Object.fromEntries(list.map(k => [k.id, k]));
const NOW = Date.parse('2026-10-23T12:03:00+05:30');

describe('System › Health', () => {
  const batch = {observed_at: '2026-10-23T06:30:00Z', jobs: [{job: 'a', status: 'SUCCESS'}, {job: 'b', status: 'FAILED'}],
    minute_history_data: {state: 'PARTIAL', files_with_session: 200, files_total: 235}, backtest_results: {state: 'CURRENT'}};
  it('six KPIs in the spec order from their fields', () => {
    const k = healthKpis({board: BOARD_AI_ON, batch, kite: {connected: true}, now: NOW});
    expect(k.map(x => x.label)).toEqual(['Overall', 'Kite login good until', 'Nightly jobs', 'Incidents today', 'Kite API use', 'Data']);
    const v = byId(k);
    expect(v.overall).toMatchObject({value: 'Slow', state: 'act', change: 'Market data'});
    expect(v.kite).toMatchObject({value: '06:00', change: 'tomorrow', state: 'ok'});
    // T-1623: the board's Jobs card says WARN, so the tile is amber too (was red: the tile had its own rule)
    expect(v.jobs).toMatchObject({value: '1 / 2', change: '1 failed', state: 'act'});
    expect(v.incidents).toMatchObject({value: '2', change: '1 needs you', state: 'crit'});
    expect(v.kiteuse).toMatchObject({value: 'Near limit', state: 'act'});
    expect(v.data).toMatchObject({value: 'Partial', change: '200 of 235 files'});
    for (const x of k) expect(String(x.value ?? '').length, `${x.id} value`).toBeLessThanOrEqual(10);
  });
  it('T-1623: one status answer per item: jobs tile = Jobs card, incidents by who must act, Overall names the part', () => {
    const jobsCardOf = health => ({...BOARD_AI_ON, cards: BOARD_AI_ON.cards.map(c => (c.id === 'jobs' ? {...c, health} : c))});
    for (const [health, tone] of [['OK', 'ok'], ['WARN', 'act'], ['FAULT', 'crit']]) {
      const board = jobsCardOf(health);
      expect(jobsHealth(board, batch)).toBe(health);
      expect(byId(healthKpis({board, batch, kite: {connected: true}, now: NOW})).jobs.state).toBe(tone);
      expect(jobsCard(batch, board).health).toBe(health);
    }
    // no Jobs card on the board: the server's rule on the batch rows (a failed latest round = WARN)
    expect(jobsHealth({cards: []}, batch)).toBe('WARN');
    expect(jobsHealth(null, {jobs: [{job: 'a', status: 'SUCCESS'}, {job: 'b', status: 'NEVER_RUN'}]})).toBe('OK');
    // incidents: red only while one needs you; handled ones are information; none is green
    expect([incidentsState(9, 0), incidentsState(9, 1), incidentsState(0, 0)]).toEqual(['info', 'crit', 'ok']);
    const calm = {...BOARD_AI_ON, header: {...BOARD_AI_ON.header, incidents_today: {status: 'WARN', count: 9, needs_human: 0, latest: []}}};
    expect(byId(healthKpis({board: calm, batch, now: NOW})).incidents).toMatchObject({value: '9', change: 'none need you', state: 'info'});
    // Overall: the slow part's name, more than one as "+N"; not OK but nothing slowing -> the cards to check
    const head = over => ({...BOARD_AI_ON, header: {...BOARD_AI_ON.header, ...over}});
    expect(overallChange(head({degrading: ['market-data', 'server', 'web']}))).toBe('Market data +2');
    expect(overallChange(head({degrading: []}))).toBe('Market data +2');   // the WARN / FAULT cards: market data, jobs, web
    expect(overallChange({header: {overall: 'OK', degrading: []}, cards: []})).toBe('all parts OK');
    for (const b of [head({degrading: ['market-data']}), head({degrading: ['live-signals', 'web']})]) expect(overallChange(b).length).toBeLessThanOrEqual(15);
    // live 24 Oct: FAULT from the expired Kite login (header.causes), cards OK but slowing -> the Kite login, not a card
    expect(overallChange(LIVE_BOARD)).toBe('Kite login');
    expect(overallParts(LIVE_BOARD)).toMatchObject({heading: 'Fault', reasons: ['Kite login: Kite rejected the access token: log in again']});
    // T-2232 (live 29 Oct: tile "Slow · no part named", drawer "No part is slow"): DEGRADED with every card OK and nothing
    // slowing names the server's own WARN causes, tile and drawer from the one overallParts. Old code: 'no part named'.
    const okCards = BOARD_AI_ON.cards.map(c => ({...c, health: 'OK'}));
    const causes = [{id: 'http_5xx', label: 'Server errors', status: 'WARN', reason: '9 HTTP 5xx answer(s) in the window'},
      {id: 'slow', label: 'Slow pages and APIs', status: 'WARN', reason: 'Market data: Option quotes answers in 2.0 s (budget 500 ms)'}];
    const degraded = {...BOARD_AI_ON, cards: okCards, header: {...BOARD_AI_ON.header, overall: 'DEGRADED', degrading: [], causes}};
    expect(overallChange(degraded)).toBe('Server errors +1');
    expect(overallParts(degraded)).toMatchObject({heading: 'To check', names: ['Server errors', 'Slow pages and APIs'],
      reasons: ['Server errors: 9 HTTP 5xx answer(s) in the window', 'Slow pages and APIs: Market data: Option quotes answers in 2.0 s (budget 500 ms)']});
    const bare = {...degraded, header: {...degraded.header, causes: []}};
    expect([overallChange(bare), overallParts(bare).none]).toEqual(['no part named', 'no part named']);   // one text, tile and drawer
  });
  it('a logged-out Kite is red; the development PC never reads it; reads not answered yet are loading, failed ones say why', () => {
    expect(byId(healthKpis({board: BOARD_AI_ON, batch, kite: {connected: false}, now: NOW})).kite).toMatchObject({value: 'Logged out', state: 'crit'});
    expect(byId(healthKpis({board: BOARD_AI_ON, batch, dev: true, now: NOW})).kite.reason).toMatch(/Development PC/);
    const pending = healthKpis({now: NOW});
    expect(pending.every(x => x.loading || x.reason)).toBe(true);
    const failed = byId(healthKpis({board: null, batch: null, kite: null, errors: {board: true, batch: true, kite: true}, now: NOW}));
    expect(failed.overall).toMatchObject({value: null, reason: 'the operations board did not answer'});
    expect(failed.jobs.reason).toBe('nightly job status did not answer');
  });
  it('one card per platform service (not AI), the answer first; jobs and the Kite API rows', () => {
    const cards = serviceCards(BOARD_AI_ON);
    expect(cards.map(c => c.id)).not.toContain('svc-ai');
    expect(cards.find(c => c.id === 'svc-market-data')).toMatchObject({degrading: true});
    expect(cards.every(c => ['Running', 'Check', 'Fault', 'Unavailable'].includes(c.word))).toBe(true);
    expect(jobsCard({alerts: [{kind: 'BACKTEST_RESULTS_STALE', summary: 'old'}], jobs: [{job: 'x_y', status: 'SUCCESS'}]}))
      .toMatchObject({staleBacktest: {text: 'old'}, rows: [{name: 'x y'}]});
    expect(kiteUseRows(BOARD_AI_ON).map(r => r.id)).toEqual(['quote', 'historical', 'other']);
  });
});

describe('Backtest', () => {
  const fam = (family, side, trades, rs) => ({family, side, trades, expectancy_rs: rs, t1_rate: 0.5, from_session: '2016-10-21', to_session: '2026-10-01', certification: 'NOT_CERTIFIED'});
  const body = {state: 'OK', run: {finished_at: '2026-10-22T20:00:00Z'}, freshness: {state: 'CURRENT', stale: false, covered_through: '2026-10-21'},
    families: [fam('A', 'CE', 10, -390), fam('B', 'PE', 5, 140), fam('C', 'CE', 0, null)]};
  it('six KPIs: families, made / lost money, trades tested, results through, paper results', () => {
    const v = byId(familyKpis({families: body, paper: {status: 'OK', min_n: 30, cells: [{n: 3, status: 'INSUFFICIENT_SAMPLE'}]}}));
    expect(v.families.value).toBe('3');
    expect(v.made).toMatchObject({value: '1', state: 'ok'});
    expect(v.lost).toMatchObject({value: '1', state: 'info'});   // T-1535: a past loss is a fact, not the red act-now state
    expect(v.trades).toMatchObject({value: '15', change: '2016-2026'});
    expect(v.through).toMatchObject({value: '21 Oct', change: 'current', state: 'ok'});
    expect(v.paper).toMatchObject({value: '3', unit: 'trades', change: 'minimum 30 to judge', state: 'act'});
    expect(byId(familyKpis({families: {...body, state: 'OLDER_VERSION'}})).through).toMatchObject({change: 'rules changed', state: 'act'});
  });
  it('an unreadable result says why; a paper ledger that did not answer says so', () => {
    expect(byId(familyKpis({families: {state: 'UNAVAILABLE', reason: 'no cache'}})).families.reason).toBe('Backtest results unavailable: no cache');
    expect(paperKpi(null, {paper: true}).reason).toBe('the paper ledger did not answer');
  });
  it('T-1434 separates scored trades from the minimum sample and names the family count', () => {
    const cells = Array.from({length: 22}, (_, i) => ({n: i < 2 ? 40 : i < 6 ? 8 : 7, status: i < 2 ? 'OK' : 'INSUFFICIENT_SAMPLE'}));
    const kpi = paperKpi({status: 'OK', min_n: 30, cells});
    expect(kpi).toMatchObject({value: '224', unit: 'trades', change: 'minimum 30 to judge', state: 'info'});
    expect(kpi.help).toContain('2 of 22 families have enough');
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
  it('T-1478: a family card says it is the family total over every cell, never one Desk card\'s cell', () => {
    const {cards} = familyCards({...body, families: [{...body.families[0], cells: 50}, {...body.families[1], cells: undefined}]}, () => '22 Oct');
    expect(cards[0].line).toMatch(/ · family total over 50 cells \(all regimes and symbols\)$/);
    expect(cards[1].line).toMatch(/ · family total over every cell \(all regimes and symbols\)$/);
  });
});

describe('News', () => {
  const iso = ms => new Date(NOW - ms).toISOString();
  const pages = [{fetchedAt: iso(60_000), ingestion: {sourceCount: 4, errors: [{source: 'x'}]}, items: [
    {id: 'a', title: 'A', region: 'IN', publishedAt: iso(20 * 60_000), tickers: ['SBIN'], indiaImpact: [{channel: 'rates'}], verification: {sourceCount: 3}},
    {id: 'b', title: 'B', region: 'IN', publishedAt: iso(26 * 3600_000)},
    {id: 'c', title: 'C', region: 'Global', publishedAt: iso(5 * 60_000)},
  ]}];
  it('India KPIs count only India stories; World only the rest', () => {
    const v = byId(newsKpis(pages, {tab: 'india', now: NOW}));
    expect(v.today).toMatchObject({value: '1', change: '+1 in 1 h'});
    expect(v.stocks).toMatchObject({value: '1', change: 'SBIN'});
    expect(v.newest).toMatchObject({value: '20', unit: 'min ago'});
    expect(v.india.value).toBe('1');
    expect(v.outlets).toMatchObject({value: '4', change: '3 on the top story'});
    expect(v.feed).toMatchObject({value: 'Partial', change: '1 source failed', state: 'act'});
    expect(byId(newsKpis(pages, {tab: 'world', now: NOW})).newest.value).toBe('5');
  });
  it('uses the shared closed-market age treatment only when the shell confirms the market is closed', () => {
    expect(newsKpis(pages, {tab: 'india', now: NOW, closed: true}).every(k => k.closed === true)).toBe(true);
    expect(newsKpis(pages, {tab: 'india', now: NOW}).every(k => !k.closed)).toBe(true);
  });
  it('AI off: stored headlines; nothing read yet: loading; a failed read says so', () => {
    expect(byId(newsKpis(pages, {tab: 'india', aiOff: true, now: NOW})).feed.value).toBe('Stored');
    expect(newsKpis([undefined], {tab: 'india'}).every(k => k.loading)).toBe(true);
    expect(newsKpis([undefined], {tab: 'india', failed: true}).every(k => k.reason === 'the news feed did not answer')).toBe(true);
  });
});

describe('Charts', () => {
  const t0 = Math.floor(Date.parse('2026-10-08T09:15:00+05:30') / 1000);
  const closed = [0, 1, 2].map(i => ({time: t0 + i * 300, open: 100 + i, high: 103 + i, low: 99 + i, close: 101 + i, volume: 10}));
  // T-2376: the Tracker sends the stop in force (level_sources.in_force, T-2050); raw levels are never read for the stop
  const trade = {status: 'OPEN', side: 'BUY', quantity: 130, levels: {status: 'AVAILABLE', current_stop: 98, targets: [110]},
    level_sources: {in_force: {stop: 98, source: 'MIA_RULE'}, mia: {stop: 98}}};
  it('Premium now, rupees to the stop and to Target 1 for the quantity, day range, volume, last candle', () => {
    const v = byId(chartKpis({d: {closed, lastPrice: 103, age: {tone: 'LIVE', secs: 3}}, view: {option: true, trade}, staleSeconds: 60}));
    expect(v.price).toMatchObject({label: 'Premium now', value: '103.00', state: 'ok', ageS: 3});
    expect(v.stop).toMatchObject({value: '5.00', unit: 'away', change: '-₹650'});
    expect(v.t1).toMatchObject({value: '7.00', unit: 'to go', change: '+₹910'});
    expect(v.range.value).toBe('6.00');
    expect(v.volume).toMatchObject({value: '30', unit: 'contracts'});
    expect(v.candle).toMatchObject({value: '09:25', unit: 'IST'});
    expect(sessionOf(closed)).toMatchObject({open: 100, high: 105, low: 99, volume: 30});
  });
  it('T-1478: the Price now change names its basis (from the open), never a bare % beside the strip\'s prev-close %', () => {
    const v = byId(chartKpis({d: {closed, lastPrice: 103, age: {tone: 'LIVE', secs: 3}}, view: {option: true, trade}, staleSeconds: 60}));
    expect(v.price.change).toBe('+3.0 % from open');
    expect(v.price.help).toMatch(/Change: from the shown session's first candle open to the price now \(not the previous close the market strip uses\)\.$/);
  });
  it('no trade: the levels say so; an index has no volume; a stop already passed is red', () => {
    const v = byId(chartKpis({d: {closed, lastPrice: 103, age: {}, indexSeries: true}, view: {option: false, trade: null}}));
    expect(v.price.label).toBe('Price now');
    expect(v.stop.reason).toBe('no trade of yours on this symbol today');
    expect(v.volume.reason).toBe('indices have no traded volume');
    expect(byId(chartKpis({d: {closed, lastPrice: 97, age: {}}, view: {option: true, trade}})).stop).toMatchObject({unit: 'past', state: 'crit'});
    expect(byId(chartKpis({d: {closed, lastPrice: 97, age: {tone: 'CLOSED'}}, view: {option: true, trade}})).stop).toMatchObject({unit: 'past', state: 'info', closed: true});
    expect(chartKpis({d: {closed: [], lastPrice: null, age: {}}, view: {}, loading: true}).every(k => k.loading)).toBe(true);
  });
});

// T-1435: the Feed KPI carries every failed source by name (reason, when), not only a count.
describe('News failed sources (T-1435)', () => {
  const at = new Date(NOW - 60_000).toISOString();
  const body = {fetchedAt: at, ingestion: {sourceCount: 4, errors: [{source: 'Reuters RSS', error: 'timeout'}, {name: 'ET RSS', message: 'HTTP 503'}, 'plain', {}]}, items: []};
  it('names each source, reads other key names, and falls back to the feed read time', () => {
    const feed = byId(newsKpis([body], {tab: 'india', now: NOW})).feed;
    expect(feed).toMatchObject({value: 'Partial', change: '4 sources failed'});
    expect(feed.failures).toEqual([
      {source: 'Reuters RSS', error: 'timeout', at},
      {source: 'ET RSS', error: 'HTTP 503', at},
      {source: 'News source', error: 'plain', at},
      {source: 'News source', error: 'Request failed', at}]);
  });
  it('no failures: an empty list and "all sources read"', () => {
    const feed = byId(newsKpis([{fetchedAt: at, ingestion: {sourceCount: 4}, items: []}], {tab: 'india', now: NOW})).feed;
    expect(feed).toMatchObject({value: 'OK', failures: []});
  });
});
