import {describe, expect, it} from 'vitest';
import {DETAIL_LINKS, HEALTH_AREAS, healthAreas, healthKpis, healthSummary, incidentsItem, loginNotice, plainIncident} from '../components/system/health-summary';
import {reliabilityCard} from '../components/system/reliability-model';
import {internalTokens} from '../lib/ui-core/plain-words.js';
import BOARD_LIVE from './fixtures/t1623-board-live-24-oct.json';
import STORAGE from './fixtures/t1516-storage-view.json';

// T-2492 (owner 30 Oct night: "all text ... user should look at the screen and understand what has to be done ... club
// them, show similar details in the same places"): System › Health grouped into four areas (Trading readiness,
// Automation, Safety, AI), a 2-4 word state per item, what to do only where something is not fine, one KPI per area,
// plain incident lines, five reliability tiles. SIMULATED bodies shaped like the live payloads; a fixed clock.
const NOW = Date.parse('2026-10-30T20:00:00+05:30');
const clone = x => JSON.parse(JSON.stringify(x));
function calmBoard() {
  const b = clone(BOARD_LIVE);
  b.header.overall = 'OK';
  b.header.incidents_today = {status: 'OK', count: 0, needs_human: 0, latest: []};
  b.cards = b.cards.map(c => ({...c, health: 'OK', message: undefined, restarts_24h: 0}));
  b.ai.runtime = {...b.ai.runtime, runtime_reachable: true, text_ready: true};
  return b;
}
const chainOk = {session: '2026-10-30', done: true, finished_at: '2026-10-30T13:40:00Z', counts: {ok: 12},
  jobs: Array.from({length: 12}, (_, i) => ({job: `job_${i}`, status: 'SUCCESS'})), failed: [], waiting: [], critical_not_ok: []};
const storageOk = {...STORAGE, backups: STORAGE.backups.map(b => ({...b, level: 'ok', word: 'Done'}))};
const calm = () => ({board: calmBoard(), batch: {chain: chainOk, ban_list: {session: '2026-10-30', trading_day: true, loaded: true}},
  kite: {hasApiKey: true, connected: true}, storage: storageOk, collection: {level: 'ok'}, now: NOW});
const areaOf = (areas, id) => areas.find(a => a.id === id);

describe('T-2492 Health areas', () => {
  it('groups every item into exactly one area, each fact once', () => {
    const areas = healthAreas(healthSummary(calm()));
    expect(areas.map(a => [a.id, a.items.map(x => x.id)])).toEqual([
      ['trading', ['kite', 'ban', 'market']], ['automation', ['jobs', 'services']], ['safety', ['backups', 'incidents']], ['ai', ['ai']]]);
    const all = areas.flatMap(a => a.items.map(x => x.id));
    expect(new Set(all).size).toBe(all.length);
    expect(areas.every(a => a.level === 'info' && a.fine === a.items.length && !a.needs.length)).toBe(true);
  });

  it('an area with an act item leads, its not-fine items first with what to do; fine items carry no todo or button', () => {
    const r = calm();
    r.storage = STORAGE;                                        // nightly snapshot failed (act), external drive waiting
    r.batch.ban_list.loaded = false;                            // ban list missing: act
    const areas = healthAreas(healthSummary(r));
    expect(areas.map(a => [a.id, a.level])).toEqual([['trading', 'act'], ['safety', 'act'], ['automation', 'info'], ['ai', 'info']]);
    expect(areaOf(areas, 'trading').items.map(x => x.id)).toEqual(['ban', 'kite', 'market']);   // not fine first
    expect(areaOf(areas, 'trading').fine).toBe(2);
    for (const x of areas.flatMap(a => a.items)) {
      if (x.urgency === 'info') expect([x.todo, x.action], x.id).toEqual([null, null]);
      else expect(x.todo && x.action, x.id).toBeTruthy();
    }
    const backups = areaOf(areas, 'safety').items[0];
    expect(backups).toMatchObject({id: 'backups', state: '1 failed', meta: '2 of 4 current', sub: 'Nightly snapshot failed, External drive copy waiting'});
  });

  it('a short state (2-4 words) and a short meta for every item; the long sentence stays in `text` for the drawer', () => {
    const r = calm();
    r.board = clone(BOARD_LIVE);   // the live 24 Oct board: WARN jobs card, 3 incidents
    r.storage = STORAGE;
    for (const x of healthSummary(r).items) {
      expect(x.state.split(/\s+/).length, `${x.id}: ${x.state}`).toBeLessThanOrEqual(4);
      expect(x.meta.length, `${x.id}: ${x.meta}`).toBeLessThanOrEqual(24);
      expect(x.text.length).toBeGreaterThan(x.state.length);
      expect(internalTokens(`${x.state} ${x.meta} ${x.sub}`), x.id).toEqual([]);
    }
  });

  it('links each area to its technical tabs instead of repeating their details', () => {
    expect(HEALTH_AREAS.find(a => a.id === 'trading').links.map(l => l[0])).toEqual(['/system?view=settings', '/system?view=checks']);
    expect(DETAIL_LINKS.kite[0]).toBe('/system?view=settings');
    expect(DETAIL_LINKS.backups[0]).toBe('/system?view=storage');
    expect(DETAIL_LINKS.jobs[0]).toBe('/system?view=jobs');
    expect(DETAIL_LINKS.ai[0]).toBe('/system?tab=ai');
    const s = healthSummary(calm());
    expect(s.items.find(x => x.id === 'kite').text).not.toMatch(/cash|key|permission/i);   // Kite details live on the Kite tab
  });
});

describe('T-2492 Health KPIs: needs you now + one tile per area', () => {
  it('all fine: 0 needs you, each area its own word, AI its state', () => {
    const s = healthSummary(calm());
    const k = healthKpis(s, healthAreas(s));
    expect(k.map(x => [x.id, x.value, x.state])).toEqual([['needs', '0', 'ok'], ['trading', 'Ready', 'ok'], ['automation', 'Running', 'ok'],
      ['safety', 'Safe', 'ok'], ['ai', 'Ready', 'ok']]);
    expect(k.find(x => x.id === 'trading').change).toBe('3 of 3 fine');
    for (const x of k) {
      expect(String(x.value).length, x.id).toBeLessThanOrEqual(10);
      expect(String(x.change || '').length, x.id).toBeLessThanOrEqual(12);
    }
  });

  it('logged out: Needs you 1 names Kite login; the Trading tile is act now', () => {
    const r = calm();
    r.kite = {hasApiKey: true, connected: false};
    r.board.ai = {state: 'UNAVAILABLE', message: 'AI is off (on demand; trading never waits on it)'};
    const s = healthSummary(r);
    const k = Object.fromEntries(healthKpis(s, healthAreas(s)).map(x => [x.id, x]));
    expect(k.needs).toMatchObject({value: '1', state: 'crit', change: 'Kite login'});
    expect(k.trading).toMatchObject({value: 'Act now', state: 'crit', change: 'Kite login'});
    expect(k.ai).toMatchObject({value: 'Off', state: 'act'});
  });

  it('loading until the cards are placed', () => {
    const s = healthSummary(calm());
    expect(healthKpis(s, healthAreas(s), false).every(x => x.loading && x.value === null)).toBe(true);
  });
});

describe('T-2492 incidents in plain words', () => {
  it('the newest incident is one plain line (service label + first clause); the full text stays for the drawer', () => {
    const labels = {ai: 'AI', decisions: 'Decisions', web: 'Web'};
    expect(plainIncident('ai: recreated (container recreated by a deploy or compose up: image marketmind/ai:prod, new container 999626a0cd53, star', labels))
      .toBe('AI: recreated by a deploy or compose up');
    expect(plainIncident('decisions: deploying (container created during a deploy (maintenance flag)); live-signals: deploying (container created ', labels))
      .toBe('Decisions: created during a deploy · +1 more');
    expect(plainIncident('web: report (container exited (Docker restarts it)); trades: report (x); live-signal', labels)).toBe('Web: exited · +2 more');
    const live = incidentsItem({board: BOARD_LIVE});
    expect(live).toMatchObject({urgency: 'info', state: '3 handled', meta: 'newest 05:59', sub: '05:59 AI: recreated by a deploy or compose up'});
    expect(live.text).toMatch(/new container/);                // the full title is kept for the drawer
    expect(live.sub).not.toMatch(/marketmind\/ai|999626a0cd53/);
  });
});

describe('T-2492 daily reliability tiles', () => {
  it('five tiles: one number, a small label, the watch level; the sentences stay for the drawer', () => {
    const card = reliabilityCard({day: '2026-10-29', measures: [
      {id: 'freshness', status: 'measured', limit_seconds: 60, moments: 7, old: 2, by_hour: []},
      {id: 'alerts', status: 'measured', firings: 4, withdrawn: 1, repeat_firings: 0},
      {id: 'capture', status: 'measured', expected_minutes: 225, gap_minutes: 2, datasets: [{name: 'A', minutes: 220, expected: 225, share: 0.9778}],
        gaps: [{from: '10:12', to: '10:13', minutes: 2, reason: 'restart'}]},
      {id: 'deploys', status: 'not_available', stack_restarts: 2},
      {id: 'restart_latency', status: 'measured', restarts: 1, services: [{service: 'Decisions', over_budget: true, after: {reads: 1}, steady: {}}]},
    ]});
    expect(card.tiles.map(t => [t.id, t.value, t.label, t.level])).toEqual([
      ['freshness', '2 of 7', 'on old quotes', 'watch'], ['alerts', '1 of 4', 'alerts withdrawn', 'info'], ['capture', '98%', 'session recorded', 'watch'],
      ['deploys', '2', 'app restarts', 'info'], ['restart_latency', '1', 'restarts · 1 slow', 'watch']]);
    expect(card.day).toBe('Thu 29 Oct');
    expect(card.lines).toHaveLength(5);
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
