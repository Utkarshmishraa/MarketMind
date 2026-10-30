import {describe, expect, it} from 'vitest';
import {HEALTH_ITEMS, RELIABILITY_SLOT, healthSummary, jobsItem, kiteItem, marketItem, servicesItem, summaryKpis, withBanList} from '../components/system/health-summary';
import {pageNameFor, pageTabs} from '../components/shell/nav';
import {SYSTEM_VIEWS, viewOf} from '../components/system/system-tabs';
import {internalTokens} from '../lib/ui-core/plain-words.js';
import BOARD_LIVE from './fixtures/t1623-board-live-24-oct.json';
import STORAGE from './fixtures/t1516-storage-view.json';

// T-2445 System › Health: one ranked screen of plain-word answers from the reads the page already makes (operations
// board, batch-health chain, Kite status, storage backups, data collection). SIMULATED bodies shaped like the real
// payloads (the board and storage are the live-shaped fixtures); a fixed clock.
const NOW = Date.parse('2026-10-30T20:00:00+05:30');
const clone = x => JSON.parse(JSON.stringify(x));
const byId = items => Object.fromEntries(items.map(x => [x.id, x]));

/** A calm board: every service OK, market closed, no incidents, AI on. */
function calmBoard() {
  const b = clone(BOARD_LIVE);
  b.header.overall = 'OK';
  b.header.incidents_today = {status: 'OK', count: 0, needs_human: 0, latest: []};
  b.cards = b.cards.map(c => ({...c, health: 'OK', message: undefined, restarts_24h: 0}));
  b.ai.runtime = {...b.ai.runtime, runtime_reachable: true, text_ready: true};   // T-2474: AIAD names its model runtime
  return b;
}
const chainOk = {session: '2026-10-30', done: true, verdict: 'OK', finished_at: '2026-10-30T13:40:00Z', counts: {ok: 12, failed: 0, waiting: 0, not_run: 0},
  jobs: Array.from({length: 12}, (_, i) => ({job: `job_${i}`, status: 'SUCCESS'})), failed: [], waiting: [], retrying: [], critical_not_ok: [], close_line: 'Machine can close at ~19:10 IST.'};
const storageOk = {...STORAGE, backups: STORAGE.backups.map(b => ({...b, level: 'ok', word: 'Done'}))};
const calm = () => ({board: calmBoard(), batch: {chain: chainOk}, kite: {hasApiKey: true, connected: true, connectedSince: '2026-10-30T03:10:00Z'},
  storage: storageOk, collection: {level: 'ok'}, now: NOW});

describe('T-2445 health summary', () => {
  it('says everything is fine in plain words when every read is fine; nothing is act or watch', () => {
    const s = healthSummary(calm());
    expect(s.headline).toBe('Everything is fine.');
    expect(s.items.map(x => x.id)).toEqual(HEALTH_ITEMS);
    expect(s.items.every(x => x.urgency === 'info' && !x.todo)).toBe(true);
    const all = byId(s.items);
    expect(all.kite.text).toMatch(/^Logged in since .* Good until 06:00 tomorrow/);
    expect(all.market.text).toMatch(/^Market closed: last update \d+ h ago/);
    expect(all.jobs.text).toMatch(/^All 12 after-close jobs for Fri 30 Oct succeeded\. Ended 19:10 IST\./);
    expect(all.backups.text).toBe('All 4 kinds of backup are current.');
    expect(all.services.text).toBe('All 7 services are running.');
    expect(all.incidents.text).toBe('None today.');
    expect(all.ai.text).toMatch(/^Ready/);
  });

  it('ranks act now first, then watch, then info, and every item that is not fine says what to do', () => {
    const r = calm();
    r.kite = {hasApiKey: true, connected: false};                 // logged out: act
    r.storage = STORAGE;                                           // nightly snapshot failed (act), drive waiting (check)
    r.board.ai = {state: 'UNAVAILABLE', message: 'AI is off (on demand; trading never waits on it)'};   // watch
    const s = healthSummary(r);
    expect(s.items.map(x => [x.id, x.urgency])).toEqual([
      ['kite', 'act'], ['backups', 'act'], ['ai', 'watch'], ['market', 'info'], ['services', 'info'], ['incidents', 'info'], ['jobs', 'info']]);
    expect(s.headline).toBe('2 things need you now, 1 to watch.');
    for (const x of s.items.filter(i => i.urgency !== 'info')) expect(x.todo, x.id).toMatch(/\w/);
    const all = byId(s.items);
    expect(all.kite).toMatchObject({word: 'Act now', text: 'Logged out: no live prices, fills or positions until you log in.'});
    expect(all.backups.text).toMatch(/Nightly snapshot failed \(the last run at 23 Oct 04:30 failed/);
    expect(all.ai.text).toBe('AI is off (on demand; trading never waits on it).');   // AI is never act now
  });

  it('says a read that did not answer plainly (could not check), never as fine', () => {
    const s = healthSummary({failed: {board: true, batch: true, kite: true, storage: true}, now: NOW});
    expect(s.items.every(x => x.level === 'unknown' && x.word === 'Could not check' && x.urgency === 'watch')).toBe(true);
    expect(byId(s.items).market.text).toBe('Could not check: the operations board did not answer.');
    expect(byId(s.items).jobs.text).toBe('Could not check: the nightly job status did not answer.');
    expect(byId(s.items).backups.text).toBe('Could not check: the storage view did not answer.');
    expect(s.items.every(x => /Reload/.test(x.todo))).toBe(true);
    expect(s.headline).toBe('Nothing needs you now; 7 to watch.');
  });

  it('market data in session: live with its age, late over its limit (act), down when the service faults', () => {
    const board = calmBoard();
    const md = board.cards.find(c => c.id === 'market-data');
    md.freshness = {age_seconds: 4, budget_seconds: 60, market_trading: true, over_budget: false};
    expect(marketItem({board})).toMatchObject({urgency: 'info', text: 'Live: last update 4 s ago.'});
    md.freshness = {age_seconds: 300, budget_seconds: 60, market_trading: true, over_budget: true};
    expect(marketItem({board})).toMatchObject({urgency: 'act', text: 'Late: last update 5 min ago, it should be within 60 s.'});
    expect(marketItem({board}).todo).toMatch(/Kite login first/);
    md.health = 'FAULT';
    expect(marketItem({board}).text).toMatch(/^The market data service is not answering/);
    md.health = 'OK';
    md.freshness.over_budget = false;
    expect(marketItem({board, collection: {level: 'act', headline: 'Option chain snapshots stopped at 11:05'}}))
      .toMatchObject({urgency: 'watch', text: 'Live: last update 5 min ago. Data collection: Option chain snapshots stopped at 11:05.'});
  });

  it('tonight\'s jobs: failed is act now with the names, still running is watch, not run yet is info', () => {
    const failed = {...chainOk, done: true, verdict: 'FAILED', counts: {ok: 11, failed: 1}, failed: ['backtest_fetch']};
    expect(jobsItem({batch: {chain: failed}})).toMatchObject({urgency: 'act', text: expect.stringMatching(/11 of 12 succeeded; failed or held: backtest fetch\./)});
    const running = {...chainOk, done: false, verdict: 'INCOMPLETE', finished_at: null, counts: {ok: 5, not_run: 7}};
    expect(jobsItem({batch: {chain: running}})).toMatchObject({urgency: 'watch', text: expect.stringMatching(/still running: 5 of 12 done, 7 not run yet\./)});
    expect(jobsItem({batch: {chain: null}})).toMatchObject({urgency: 'info', text: expect.stringMatching(/has not run yet/)});
  });

  it('services: a down service is act now, a warning is watch; restarts and a silent watchdog are said', () => {
    const board = calmBoard();
    board.cards.find(c => c.id === 'trades').restarts_24h = 2;
    expect(servicesItem({board})).toMatchObject({urgency: 'info', text: 'All 7 services are running. Restarted in the last 24 h: Trade Tracker 2×.'.replace('Trade Tracker', board.cards.find(c => c.id === 'trades').label)});
    board.cards.find(c => c.id === 'jobs').health = 'WARN';
    expect(servicesItem({board}).urgency).toBe('watch');
    board.header.watchdog.status = 'FAULT';
    expect(servicesItem({board}).text).toMatch(/watchdog .* is not reporting/);
    board.cards.find(c => c.id === 'decisions').health = 'FAULT';
    expect(servicesItem({board})).toMatchObject({urgency: 'act', text: expect.stringMatching(/^Down: /)});
  });

  it('incidents: one that needs you is act now; handled ones are information', () => {
    const r = calm();
    r.board.header.incidents_today = {count: 3, needs_human: 1, latest: [{title: 'decisions: restart budget used up', at: '2026-10-30T05:00:00Z'}]};
    const inc = byId(healthSummary(r).items).incidents;
    expect(inc).toMatchObject({urgency: 'act', text: expect.stringMatching(/^1 open incident needs you/)});
    r.board.header.incidents_today = {count: 3, needs_human: 0, latest: []};
    expect(byId(healthSummary(r).items).incidents).toMatchObject({urgency: 'info', text: '3 today, all handled by the watchdog; none needs you.'});
  });

  it('Kite: never logged in on the dev PC; unverified is watch; a missing ban list makes the card act now', () => {
    expect(kiteItem({dev: true}).urgency).toBe('info');
    expect(kiteItem({kite: {hasApiKey: true, tokenUnverified: true}}).urgency).toBe('watch');
    expect(kiteItem({kite: {hasApiKey: false}}).todo).toMatch(/save the key/);
    const banned = withBanList(kiteItem({kite: {hasApiKey: true, connected: true}, now: NOW}), true);
    expect(banned).toMatchObject({urgency: 'act', todo: 'Load today’s F&O ban list with the button in this card.'});
  });

  it('prints no internal code on screen', () => {
    const r = calm();
    r.storage = STORAGE;
    r.board = clone(BOARD_LIVE);   // the live 24 Oct board: FAULT, WARN jobs card, incidents
    for (const x of healthSummary(r).items) expect(internalTokens(`${x.text} ${x.todo || ''}`), x.id).toEqual([]);
  });

  it('the KPI strip counts act now / watch / fine and names them; loading until the cards are placed', () => {
    const r = calm();
    r.kite = {hasApiKey: true, connected: false};
    const k = summaryKpis(healthSummary(r));
    expect(k.map(x => [x.id, x.value, x.state])).toEqual([['act', '1', 'crit'], ['watch', '0', 'ok'], ['fine', '6', 'ok']]);
    expect(k[0].help).toBe('Items that need you now: Kite login.');
    expect(summaryKpis(healthSummary(r), false).every(x => x.loading && x.value === null)).toBe(true);
  });

  it('keeps a named slot for the daily reliability numbers (T-2443)', () => {
    expect(RELIABILITY_SLOT).toBe('reliability');
  });
});

describe('T-2445 System tabs', () => {
  it('Health is the first tab; the per-service page moves one level down to Services', () => {
    expect(pageTabs('/system', '', true).map(t => t.label).slice(0, 2)).toEqual(['Health', 'Services']);
    expect(pageNameFor('/system', 'view=services')).toBe('System · Services');
    expect(viewOf('services')).toBe('services');
    expect(SYSTEM_VIEWS.map(([id]) => id)).toEqual(expect.arrayContaining(['overview', 'services', 'checks', 'settings', 'jobs', 'storage']));
  });
});
