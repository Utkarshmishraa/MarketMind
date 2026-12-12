import {describe, expect, it} from 'vitest';
import {HEALTH_ITEMS, healthSummary, jobsFigure, servicesFigure} from '../components/system/health-summary';
import {servedReadiness} from './support/served-readiness.js';
import {pageNameFor, pageTabs} from '../components/shell/nav';
import {OLD_VIEWS, SYSTEM_VIEWS, redirectFor, viewOf} from '../components/system/system-tabs';
import {internalTokens} from '../lib/ui-core/plain-words.js';
import BOARD_LIVE from './fixtures/t1623-board-live-24-oct.json';
import STORAGE from './fixtures/t1516-storage-view.json';

// T-2445 System › Health: one ranked screen of plain-word answers. T-2509 W: the readiness items (Kite, ban list,
// calendar, today's data, services, jobs) are the server's header.readiness on the operations board, shown as served;
// backups, incidents and AI come from the storage view and the board's own sections. SIMULATED bodies shaped like the
// real payloads (the board and storage are the live-shaped fixtures).
const clone = x => JSON.parse(JSON.stringify(x));
const byId = items => Object.fromEntries(items.map(x => [x.id, x]));

/** A calm board: every service OK, no incidents, AI on, the server's readiness all fine. */
function calmBoard() {
  const b = clone(BOARD_LIVE);
  b.header.overall = 'OK';
  b.header.incidents_today = {status: 'OK', count: 0, needs_human: 0, latest: []};
  b.header.readiness = servedReadiness();
  b.cards = b.cards.map(c => ({...c, health: 'OK', message: undefined, restarts_24h: 0, stack_restarts_24h: 0, degrading: false, degrading_reasons: []}));
  b.ai.runtime = {...b.ai.runtime, runtime_reachable: true, text_ready: true};   // T-2474: ai names its model runtime
  return b;
}
const chainOk = {session: '2026-10-30', done: true, verdict: 'OK', finished_at: '2026-10-30T13:40:00Z', counts: {ok: 12, failed: 0, waiting: 0, not_run: 0},
  jobs: Array.from({length: 12}, (_, i) => ({job: `job_${i}`, status: 'SUCCESS'})), failed: [], waiting: [], retrying: [], critical_not_ok: []};
const storageOk = {...STORAGE, backups: STORAGE.backups.map(b => ({...b, level: 'ok', word: 'Done'}))};
const calm = () => ({board: calmBoard(), batch: {chain: chainOk}, storage: storageOk});

describe('T-2445 health summary', () => {
  it('says everything is fine in plain words when every read is fine; nothing is act or watch', () => {
    const s = healthSummary(calm());
    expect([s.act, s.watch, s.fine, s.tone]).toEqual([0, 0, 12, 'ok']);   // T-2514: + market data, cash read, recorder; T-3202: + machine memory; T-3409: AI is its own page
    expect(s.items.map(x => x.id)).toEqual(HEALTH_ITEMS.filter(id => id !== 'readiness'));
    expect(s.items.every(x => x.urgency === 'info' && !x.todo && !x.action)).toBe(true);
    const all = byId(s.items);
    // T-2532: the row's state is the server's glance; the served words are the sentence
    expect(all.kite).toMatchObject({state: 'OK until 06:00', text: 'Kite OK until 06:00'});
    expect(all.services).toMatchObject({state: 'All up', text: 'All services answering', figure: {value: '7 of 7', change: 'all up'}});
    expect(all.jobs).toMatchObject({state: 'Fine', text: 'Nightly jobs fine', figure: {value: '12 of 12', change: 'Fri 30 Oct'}});
    expect(all.backups.text).toBe('All 4 kinds of backup are current.');
    expect(all.incidents.text).toBe('None today.');
    expect(all.ai).toBeUndefined();
  });

  it('ranks act now first, then watch, then info, and every item that is not fine says what to do', () => {
    const r = calm();
    r.board.header.readiness = servedReadiness({kite: {level: 'act', words: 'Kite login needed: the token has expired'}});
    r.storage = STORAGE;                                           // nightly snapshot failed (act), drive waiting (check)
    r.board.ai = {state: 'UNAVAILABLE', message: 'AI is off (on demand; trading never waits on it)'};   // the AI page's, not Health's
    const s = healthSummary(r);
    expect(s.items.map(x => [x.id, x.urgency])).toEqual([
      ['kite', 'act'], ['backups', 'act'], ['ban', 'info'], ['cal', 'info'], ['data', 'info'],
      ['market', 'info'], ['cash', 'info'], ['jobs', 'info'], ['services', 'info'], ['rec', 'info'], ['machine', 'info'], ['incidents', 'info']]);
    expect([s.act, s.watch]).toEqual([2, 0]);
    for (const x of s.items.filter(i => i.urgency !== 'info')) {
      expect(x.todo, x.id).toMatch(/\w/);
      expect(x.action?.label, x.id).toMatch(/\w/);
    }
    const all = byId(s.items);
    expect(all.kite).toMatchObject({word: 'Act now', text: 'Kite login needed: the token has expired', action: {kind: 'login', label: 'Log in on Kite'}});
    expect(all.backups.action).toMatchObject({kind: 'link', href: '/system#storage-act'});   // UI refinement ST5: the stores are Health's
  });

  it('points capture and calendar warnings to the relevant checks', () => {
    const r = calm();
    r.board.header.readiness = servedReadiness({
      data: {level: 'watch', glance: 'Capture gap'},
      market: {level: 'watch', glance: 'Collection gap'},
      cal: {level: 'watch', glance: 'Ends soon'},
    });

    const items = byId(healthSummary(r).items);
    expect(items.data.todo).toBe('Check Data collection for missing ticks or bars.');
    expect(items.market.todo).toBe('Check Data collection for stale or missing market data.');
    expect(items.cal).toMatchObject({
      todo: 'Check holiday calendar coverage in Jobs.',
      action: {kind: 'link', href: '/system#jobs-chain', label: 'Open Jobs'},
    });
  });

  it('says a read that did not answer plainly (could not check), never as fine', () => {
    const s = healthSummary({failed: {board: true, storage: true}});
    expect(s.items.every(x => x.level === 'unknown' && x.word === 'Could not check' && x.urgency === 'watch')).toBe(true);
    expect(byId(s.items).readiness.text).toBe('Could not check: the operations board did not answer.');
    expect(byId(s.items).backups.text).toBe('Could not check: the storage view did not answer.');
    expect(s.items.every(x => x.todo)).toBe(true);
    // the board has not answered yet: checking, never fine and never act now
    expect(healthSummary({}).items.find(x => x.id === 'readiness')).toMatchObject({level: 'info', state: 'Checking…'});
  });

  it('the Services and jobs KPI figures count the cards and the chain; a resting service is not up', () => {
    const b = calmBoard();
    b.cards.find(c => c.id === 'trades').resting = true;
    b.cards.find(c => c.id === 'ideas').health = 'FAULT';
    expect(servicesFigure(b)).toEqual({value: '5 of 7', change: '1 down'});
    expect(jobsFigure({chain: {...chainOk, counts: {ok: 11}}})).toEqual({value: '11 of 12', change: 'Fri 30 Oct'});
    expect(jobsFigure({chain: null})).toEqual({value: 'Not run', change: 'after close'});
    expect(jobsFigure(null)).toBeNull();
  });

  it('incidents: one that needs you is act now; handled ones are information', () => {
    const r = calm();
    r.board.header.incidents_today = {count: 3, needs_human: 1, latest: [{title: 'decisions: restart budget used up', at: '2026-10-30T05:00:00Z'}]};
    const inc = byId(healthSummary(r).items).incidents;
    expect(inc).toMatchObject({urgency: 'act', text: expect.stringMatching(/^1 open incident needs you/)});
    r.board.header.incidents_today = {count: 3, needs_human: 0, latest: []};
    expect(byId(healthSummary(r).items).incidents).toMatchObject({urgency: 'info', text: '3 today, all handled by the watchdog; none needs you.'});
  });

  it('prints no internal code on screen', () => {
    const r = calm();
    r.storage = STORAGE;
    r.board = clone(BOARD_LIVE);   // the live 24 Oct board: FAULT, WARN jobs card, incidents (and no readiness block)
    for (const x of healthSummary(r).items) expect(internalTokens(`${x.text} ${x.todo || ''} ${x.state} ${x.meta} ${x.sub}`), x.id).toEqual([]);
  });

  // T-2867 (live 5 Nov 09:13: the session calendar drawer named a holiday and expiries but no pre-open, open or close).
  // Old code: no session times; healthSummary took no session answer.
  it('the session calendar says today\'s pre-open, open and close from the session answer\'s schedule', () => {
    const schedule = {segments: {CM_CAS: {preopen: ['09:00', '09:08'], continuous: ['09:15', '15:30']}, FO: {continuous: ['09:15', '15:30']}}};
    const cal = s => byId(healthSummary({...calm(), session: s}).items).cal;
    expect(cal({mode: 'PRE_OPEN', schedule}).lines[0]).toBe('Pre-open 09:00 to 09:08 · opens 09:15 · closes 15:30');
    const special = {segments: {CM_CAS: {continuous: ['18:15', '19:15']}, FO: {continuous: ['18:15', '19:25']}}};
    expect(cal({mode: 'CLOSED', schedule: special}).lines[0]).toBe('Opens 18:15 · closes 19:15 (F&O 19:25)');
    expect(cal(null).lines).toEqual(byId(healthSummary(calm()).items).cal.lines);   // no answer: nothing guessed
  });
  // T-2867 again (live check failed 6 Nov 09:59: "Opens 09:15 · closes 15:15 (F&O 15:40)"): the session answer sends only
  // the continuous windows. Old code: no pre-open, and 15:15 (F&O stocks' continuous end) called the close.
  it('the era in the served schedule gives the pre-open, the auction and the cash close', () => {
    const answer = {era: 'CAS', segments: {CM_CAS: {continuous: ['09:15', '15:15']}, CM_NONCAS: {continuous: ['09:15', '15:30']}, FO: {continuous: ['09:15', '15:40']}}};
    const served = {eras: [{id: 'CAS', segments: {CM_CAS: {preopen: ['09:00', '09:15'], continuous: ['09:15', '15:15'], auction: ['15:15', '15:35']},
      CM_NONCAS: {preopen: ['09:00', '09:15'], continuous: ['09:15', '15:30']}, FO: {continuous: ['09:15', '15:40']}}}]};
    const cal = (session, schedule) => byId(healthSummary({...calm(), session, schedule}).items).cal.lines[0];
    expect(cal({schedule: answer}, served)).toBe('Pre-open 09:00 to 09:15 · opens 09:15 · closes 15:30 (F&O stocks: auction 15:15 to 15:35; F&O 15:40)');
    // the served schedule not read yet: the answer's own times, no pre-open guessed
    expect(cal({schedule: answer}, null)).toBe('Opens 09:15 · closes 15:30 (F&O 15:40)');
    // a special session with other times keeps its own, nothing borrowed from a regular day
    const special = {era: 'CAS', segments: {CM_CAS: {continuous: ['18:15', '19:15']}, FO: {continuous: ['18:15', '19:25']}}};
    expect(cal({schedule: special}, served)).toBe('Opens 18:15 · closes 19:15 (F&O 19:25)');
  });
});

describe('T-2445 System tabs', () => {
  // T-3409 (owner 12 Nov 2026: "consolidate the System pages", like Backtest): three pages, not seven tabs; every old
  // address lands on its new page and card; System › AI is the AI page (/ai)
  it('two pages: Health (with the logs) and Settings (with Kite and accounts), then the local Dev board; every old address lands on its new home', () => {
    expect(pageTabs('/system', '', true).map(t => t.label)).toEqual(['Health', 'Settings', 'Dev board']);   // owner 12 Dec 2026
    expect(pageNameFor('/system', 'view=setup')).toBe('System · Settings');
    expect(viewOf('setup')).toBe('setup');
    expect(viewOf('kite')).toBe('health');   // an old address: redirectFor moves it to Settings first
    for (const old of ['jobs', 'storage', 'settings', 'strategies', 'nope']) expect(viewOf(old), old).toBe('health');
    expect(SYSTEM_VIEWS.map(([id]) => id)).toEqual(['health', 'setup']);
    expect(redirectFor({view: 'jobs'})).toBe('/system#jobs-chain');
    expect(redirectFor({view: 'storage'})).toBe('/system#storage-act');   // UI refinement ST5
    expect(redirectFor({view: 'settings'})).toBe('/system?view=setup#settings');
    expect(redirectFor({view: 'strategies'})).toBe('/system?view=setup#strategy-now');
    expect(redirectFor({view: 'checks'})).toBe('/system');
    expect(redirectFor({view: 'services', kite_error: 'x'})).toBe('/system?kite_error=x');
    expect(redirectFor({view: 'accounts'})).toBe('/system?view=setup');
    expect(redirectFor({view: 'kite', kite_error: 'x'})).toBe('/system?view=setup&kite_error=x#kite');
    expect(redirectFor({view: 'kite'})).toBe('/system?view=setup#kite');
    expect(redirectFor({view: 'setup'})).toBeNull();
    expect(redirectFor({})).toBeNull();
    // each old address names a card its new page draws (the anchors the pages scroll to)
    expect(Object.values(OLD_VIEWS).filter(o => o.at).map(o => o.at)).toEqual(['kite', 'jobs-chain', 'storage-act', 'settings', 'strategy-now']);
  });
});
