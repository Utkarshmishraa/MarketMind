import {LAYOUT} from '../lib/ui-layout.js';
import {describe, expect, it} from 'vitest';
import {DETAIL_LINKS, HEALTH_AREAS, healthAreas, healthKpis, healthSummary, incidentsItem, loginNotice, needsFixing, plainIncident} from '../components/system/health-summary';
import {servedReadiness} from './support/served-readiness.js';
import {reliabilityCard} from '../components/system/reliability-model';
import {internalTokens} from '../lib/ui-core/plain-words.js';
import BOARD_LIVE from './fixtures/t1623-board-live-24-oct.json';
import STORAGE from './fixtures/t1516-storage-view.json';

// T-2492 (owner 30 Oct night: "all text ... user should look at the screen and understand what has to be done ... club
// them, show similar details in the same places"); T-2507 (design 8.2): System › Health grouped into Needs fixing and four
// areas (Trading readiness, Automation, Safety; T-3409: the AI is its own page), a short state per item, what to do only where something is not
// fine, the five KPIs (Ready to trade, Kite, Services, Tonight's jobs, Backups), plain incident lines, five reliability
// tiles. T-2509 W: the readiness items and the Ready verdict are the server's header.readiness. SIMULATED bodies.
const clone = x => JSON.parse(JSON.stringify(x));
function calmBoard() {
  const b = clone(BOARD_LIVE);
  b.header.overall = 'OK';
  b.header.incidents_today = {status: 'OK', count: 0, needs_human: 0, latest: []};
  b.header.readiness = servedReadiness();
  b.cards = b.cards.map(c => ({...c, health: 'OK', message: undefined, restarts_24h: 0, stack_restarts_24h: 0, degrading: false, degrading_reasons: []}));
  b.ai.runtime = {...b.ai.runtime, runtime_reachable: true, text_ready: true};
  return b;
}
const chainOk = {session: '2026-10-30', done: true, finished_at: '2026-10-30T13:40:00Z', counts: {ok: 12},
  jobs: Array.from({length: 12}, (_, i) => ({job: `job_${i}`, status: 'SUCCESS'})), failed: [], waiting: [], critical_not_ok: []};
const storageOk = {...STORAGE, backups: STORAGE.backups.map(b => ({...b, level: 'ok', word: 'Done'}))};
const calm = () => ({board: calmBoard(), batch: {chain: chainOk}, storage: storageOk});
const areaOf = (areas, id) => areas.find(a => a.id === id);

describe('T-2492 / T-2507 Health areas and Needs fixing', () => {
  it('groups every item into exactly one area, each fact once, in the design order', () => {
    const areas = healthAreas(healthSummary(calm()));
    expect(areas.map(a => [a.id, a.items.map(x => x.id)])).toEqual([
      ['trading', ['kite', 'ban', 'cal', 'data', 'market', 'cash']], ['automation', ['jobs', 'services', 'rec', 'machine']],
      ['safety', ['backups', 'incidents']]]);   // T-3409: the AI is its own page
    const all = areas.flatMap(a => a.items.map(x => x.id));
    expect(new Set(all).size).toBe(all.length);
    expect(areas.every(a => a.level === 'info' && a.fine === a.items.length && !a.needs.length && !a.moved)).toBe(true);
  });

  it('T-3202: high machine memory is a watch row of Automation with its line, never Needs fixing', () => {
    const r = calm();
    const line = 'Memory high: Windows has 2.0 GB free (keep 6 GB). New test runs wait and heavy jobs stay small until it recovers.';
    r.board.header.readiness = servedReadiness({machine: {level: 'watch', words: line, glance: 'Memory high'}});
    const s = healthSummary(r);
    expect(needsFixing(s).map(x => x.id)).toEqual([]);
    const auto = areaOf(healthAreas(s), 'automation');
    expect(auto.level).toBe('watch');
    const row = auto.items.find(x => x.id === 'machine');
    expect([row.state, row.text, row.short, Boolean(row.todo)]).toEqual(['Memory high', line, 'Memory', true]);
  });

  it('an act-now item moves to Needs fixing (its area says so); watch items lead their area with what to do', () => {
    const r = calm();
    r.storage = STORAGE;                                        // nightly snapshot failed (act), external drive waiting
    r.board.header.readiness = servedReadiness({ban: {level: 'act', words: 'Ban list missing: stock-option ideas are held', glance: 'Missing'},
      data: {level: 'watch', words: 'Capture gap: newest tick 300 s old (limit 60 s)', glance: 'Capture gap'}});
    const s = healthSummary(r);
    expect(needsFixing(s).map(x => x.id)).toEqual(['ban', 'backups']);
    const areas = healthAreas(s);
    expect(areas.map(a => [a.id, a.level, a.moved])).toEqual([['trading', 'act', 1], ['automation', 'info', 0], ['safety', 'act', 1]]);
    expect(areaOf(areas, 'trading').items.map(x => x.id)).toEqual(['data', 'kite', 'cal', 'market', 'cash']);
    for (const x of s.items) {
      if (x.urgency === 'info') expect([x.todo, x.action], x.id).toEqual([null, null]);
      else expect(x.todo, x.id).toBeTruthy();   // its action, or (the fix is on this tab) the card that says what to fix
    }
    expect(needsFixing(s)[0]).toMatchObject({id: 'ban', state: 'Missing', text: 'Ban list missing: stock-option ideas are held', action: {kind: 'ban', label: 'Fix the ban list'}});
    expect(needsFixing(s)[1]).toMatchObject({id: 'backups', state: '1 failed', meta: '2 of 4 current', sub: 'Nightly snapshot failed, External drive copy waiting'});
  });

  it('a short state and a short meta for every item; no internal code on screen', () => {
    const r = calm();
    r.board = clone(BOARD_LIVE);   // the live 24 Oct board: WARN jobs card, 3 incidents
    r.board.header.readiness = servedReadiness({jobs: {level: 'watch', words: 'A nightly job failed', glance: 'A job failed'}});
    r.storage = STORAGE;
    for (const x of healthSummary(r).items) {
      expect(x.state.length, `${x.id}: ${x.state}`).toBeLessThanOrEqual(48);
      // T-2532: the state is a glance (the sentence is the drawer's)
      expect(x.state.split(/\s+/).filter(t => /[\p{L}\p{N}]/u.test(t)).length, `${x.id}: ${x.state}`).toBeLessThanOrEqual(LAYOUT.glanceWords);
      expect(x.state, x.id).not.toBe(x.text);
      expect(x.meta.length, `${x.id}: ${x.meta}`).toBeLessThanOrEqual(24);
      expect(internalTokens(`${x.state} ${x.meta} ${x.sub}`), x.id).toEqual([]);
    }
  });

  // T-3409: the details live on Kite and accounts, Setup (the stores) or a card of Health itself (#jobs-chain, #ban)
  it('links each area to where its details live instead of repeating them; no link to a retired tab', () => {
    expect(HEALTH_AREAS.find(a => a.id === 'trading').links.map(l => l[0])).toEqual(['/system?view=kite', '/system#jobs-chain']);
    expect(DETAIL_LINKS.kite[0]).toBe('/system?view=kite');
    expect(DETAIL_LINKS.backups[0]).toBe('/system#storage-act');   // UI refinement ST5
    expect(DETAIL_LINKS.jobs[0]).toBe('/system#jobs-chain');
    expect(DETAIL_LINKS.ban[0]).toBe('/system#ban');
    expect(DETAIL_LINKS.ai).toBeUndefined();
    const all = [...Object.values(DETAIL_LINKS), ...HEALTH_AREAS.flatMap(a => a.links)].map(l => l[0]).join(' ');
    expect(all).not.toMatch(/view=(services|checks|accounts|jobs|storage|settings|strategies)|tab=ai/);
  });
});

// spec row S5: the Ready to trade tile shows the staged readiness's one verdict (readiness-stages sessionVerdict)
const STAGES_READY = {overall: {ready: true, blocked_by: null, level: 'info'}, stages: [{id: 'MARKET_READY', title: 'Ready for the session', ok: true}]};
const STAGES_KITE = {overall: {ready: false, blocked_by: 'AUTH_READY', level: 'act'},
  stages: [{id: 'AUTH_READY', title: 'Kite login verified', ok: false, level: 'act'}]};
describe('T-2507 Health KPIs: Ready to trade, Kite, Services, Tonight\'s jobs, Backups', () => {
  it('all fine: Ready, Kite good until, n of m up, n of m jobs, n of m backups', () => {
    const k = healthKpis(healthSummary(calm()), true, {body: STAGES_READY});
    expect(k.map(x => x.label)).toEqual(['Ready to trade', 'Kite', 'Services', 'Tonight’s jobs', 'Backups']);
    expect(k.map(x => [x.id, x.value, x.state])).toEqual([['ready', 'Ready', 'ok'], ['kite', 'OK until 06:00', 'ok'], ['services', '7 of 7', 'ok'],
      ['jobs', '12 of 12', 'ok'], ['backups', '4 of 4 OK', 'ok']]);   // UI refinement S8
    for (const x of k) {
      expect(String(x.value).length, x.id).toBeLessThanOrEqual(14);
      expect(String(x.change || '').length, x.id).toBeLessThanOrEqual(20);
    }
  });

  it("a dev PC: the Kite tile says Dev PC (the server's state), never OK (local copy 31 Oct showed 'OK')", () => {
    const r = calm();
    r.board.header.readiness = servedReadiness({kite: {level: 'info', state: 'dev', machine: 'dev', words: 'Dev PC: no Kite login, by design', valid_until: null}});
    const k = Object.fromEntries(healthKpis(healthSummary(r)).map(x => [x.id, x]));
    expect(k.kite).toMatchObject({value: 'Dev PC', change: 'no login, by design', state: 'ok'});
  });
  it('logged out: Ready to trade says Not ready and names the Kite login stage (the server\'s verdict); Kite is red; AI off is no KPI', () => {
    const r = calm();
    r.board.header.readiness = servedReadiness({kite: {level: 'act', words: 'Kite login needed: the token has expired'}});
    r.board.ai = {state: 'UNAVAILABLE', message: 'AI is off (on demand; trading never waits on it)'};
    const k = Object.fromEntries(healthKpis(healthSummary(r), true, {body: STAGES_KITE}).map(x => [x.id, x]));
    expect(k.ready).toMatchObject({value: 'Not ready', state: 'crit', change: 'Kite login verified'});
    expect(k.kite).toMatchObject({value: 'Act now', state: 'crit', help: 'Kite login needed: the token has expired'});
    expect(k.ai).toBeUndefined();
  });

  it('no staged readiness: Ready to trade is "Not checked", never Ready', () => {
    const r = calm();
    delete r.board.header.readiness;
    const k = Object.fromEntries(healthKpis(healthSummary(r)).map(x => [x.id, x]));
    expect(k.ready).toMatchObject({value: 'Not checked', state: 'act'});
  });

  it('loading until the cards are placed', () => {
    expect(healthKpis(healthSummary(calm()), false).every(x => x.loading && x.value === null)).toBe(true);
  });
});

describe('T-2492 incidents in plain words', () => {
  it('the newest incident is one plain line (service label + first clause); the full text stays for the drawer', () => {
    const labels = {ai: 'AI', ideas: 'Ideas', web: 'Web'};
    expect(plainIncident('ai: recreated (container recreated by a deploy or compose up: image marketmind/ai:prod, new container 999626a0cd53, star', labels))
      .toBe('AI: recreated by a deploy or compose up');
    expect(plainIncident('ideas: deploying (container created during a deploy (maintenance flag)); collector: deploying (container created ', labels))
      .toBe('Ideas: created during a deploy · +1 more');
    expect(plainIncident('web: report (container exited (Docker restarts it)); trades: report (x); live-signal', labels)).toBe('Web: exited · +2 more');
    const live = incidentsItem({board: BOARD_LIVE});
    expect(live).toMatchObject({urgency: 'info', state: '3 handled', meta: 'newest 05:59', sub: '05:59 AI: recreated by a deploy or compose up'});
    expect(live.text).toMatch(/new container/);                // the full title is kept for the drawer
    expect(live.sub).not.toMatch(/marketmind\/ai|999626a0cd53/);
  });
});

describe('T-2492 daily reliability tiles', () => {
  it('six tiles: one number, a small label, the watch level; the sentences stay for the drawer', () => {
    const card = reliabilityCard({day: '2026-10-29', measures: [
      {id: 'freshness', status: 'measured', limit_seconds: 60, moments: 7, old: 2, by_hour: []},
      {id: 'alerts', status: 'measured', firings: 4, withdrawn: 1, repeat_firings: 0},
      {id: 'capture', status: 'measured', expected_minutes: 225, gap_minutes: 2, datasets: [{name: 'A', minutes: 220, expected: 225, share: 0.9778}],
        gaps: [{from: '10:12', to: '10:13', minutes: 2, reason: 'restart'}]},
      {id: 'deploys', status: 'not_available', stack_restarts: 2},
      {id: 'restart_latency', status: 'measured', restarts: 1, services: [{service: 'ideas', over_budget: true, after: {reads: 1}, steady: {}}]},
    ]});
    expect(card.tiles.map(t => [t.id, t.value, t.label, t.level])).toEqual([
      ['freshness', '2 of 7', 'decisions made on old quotes', 'watch'], ['alerts', '1 of 4', 'alerts withdrawn after sending', 'info'], ['capture', '98%', 'session recorded', 'watch'],
      ['deploys', '2', 'app restarts that day', 'info'], ['restart_latency', '1', 'service restarts that day · 1 slow just after', 'watch'],
      ['memory', '—', 'not recorded', 'info']]);   // T-2603: the sixth measure, not in this body
    expect(card.day).toBe('Thu 29 Oct');
    expect(card.lines).toHaveLength(6);
  });

  it('not recorded is a dash with its reason, never a zero; no read yet has no tiles', () => {
    const card = reliabilityCard({day: '2026-10-29', measures: [{id: 'freshness', status: 'not_measured'}]});
    expect(card.tiles.find(t => t.id === 'freshness')).toMatchObject({value: '—', label: 'not recorded'});
    expect(card.tiles.find(t => t.id === 'capture')).toMatchObject({value: '—'});
    expect(reliabilityCard(undefined).tiles).toEqual([]);
    expect(reliabilityCard(undefined, {failed: true})).toMatchObject({level: 'watch', tiles: []});
  });
});

describe('T-2492 Kite login notice on return', () => {
  it('says why the login could not open', () => {
    expect(loginNotice('?kite_error=no_saved_key')).toMatch(/^Saved API key not found/);
    expect(loginNotice('?kite_error=x')).toMatch(/^Could not open Kite login/);
    expect(loginNotice('')).toBe('');
  });
});
