// T-1601 (part B): the rules both Desks now share for the chart, TEST data, the alert cap / flood line and the phone
// (desk-view.js), and the React Desk's sound ownership (alerts-global/coordinator.js + desk-presence.js). Fails on the old
// code: desk-view.js had none of these functions (they were inline in desk-v2.js only), and on /orchestrator the shell
// waited DESK_WAIT_MS for a Desk frame that the React Desk never sends, silent and not a desk tab in the election.
// Every payload below is SIMULATED.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import fx from '../components/alerts-global/fx';
import {createShellSound} from '../components/alerts-global/coordinator.js';
import {deskInPage, markDeskInPage, onDeskInPage} from '../components/alerts-global/desk-presence.js';

const require = createRequire(import.meta.url);
const V = require('../../orchestrator/dashboard/desk-view.js');

const memStore = () => {
  const m = new Map();
  return {get length() { return m.size; }, key: i => [...m.keys()][i] ?? null, getItem: k => (m.has(k) ? m.get(k) : null),
    setItem: (k, v) => m.set(k, String(v)), removeItem: k => m.delete(k)};
};

describe('desk-view.js: the chart of a row (shared by both Desks)', () => {
  it('a live watch row reads its Kite token; a TEST row reads its recorded session (mode=replay), never live', () => {
    const watch = {key: 'watch:W1', kind: 'pick', token: 256265, exchange: 'NSE', name: 'NIFTY 50'};
    const src = V.chartSourceOf(watch);
    expect(src).toEqual({kind: 'watch', token: 256265});
    expect(V.chartDefaultTf(watch, src)).toBe('15m');
    expect(V.chartRequest('/api/orchestrator', src, '15m', false).url).toBe('/api/orchestrator/watch/chart?instrument_token=256265&timeframe=15m');
    const testRow = {key: 'q:T1', kind: 'idea', test: true, token: 9, ideaId: 'i-T1', symbol: 'NIFTY26OCTT1CE', exchange: 'NFO', name: 'SIMULATED T1'};
    const tsrc = V.chartSourceOf(testRow);
    expect(tsrc).toEqual({kind: 'idea', ideaId: 'i-T1', instrument: 'contract'});
    const r = V.chartRequest('/api/orchestrator', tsrc, '1m', true);
    expect(r.url).toBe('/api/orchestrator/ideas/i-T1/chart?mode=replay&instrument=contract&timeframe=5m');
    expect(r.note).toMatch(/1m is not stored/);
    expect(V.chartStatus(testRow, '5m', null, '')).toBe('Reference only · 5m closed candles · none yet · TEST DATA');
    expect(V.chartSourceOf({key: 'x'})).toBeNull();
  });
  it('the levels drawn on it: entry, stop and at most three targets; unknown levels left out', () => {
    const row = {kind: 'position', src: {avg_price: 100, current_stop: 90, targets: [130, 150, 170, 190]}};
    expect(V.chartLevelList(row).map(l => `${l.key}:${l.price}:${l.tone}`)).toEqual(['Entry:100:info', 'SL:90:crit', 'T1:130:dec', 'T2:150:dec', 'T3:170:dec']);
    expect(V.chartLevelList({kind: 'paper', src: {entry: null, stop: 0, targets: []}})).toEqual([]);
  });
});

describe('desk-view.js: TEST data, the daily cap and the flood line', () => {
  it('the TEST DATA line names the replay and says it is never forwarded or approvable', () => {
    expect(V.testBanner({label: 'TEST / HISTORICAL REPLAY (SIMULATED)', replay: {default_sessions: ['2026-10-05']}}))
      .toBe('TEST DATA · TEST / HISTORICAL REPLAY (SIMULATED) (2026-10-05) · never forwarded, never approvable · your live trades stay on top · press Live to return');
  });
  it('the cap line folds today\'s later ideas and opens them on click', () => {
    expect(V.capLineOf({capped: 0}, 1, false)).toBeNull();
    expect(V.capLineOf({capped: 2}, 1, false).text).toBe('+2 more today (cap reached)');
    expect(V.capLineOf({capped: 1}, 1, true).text).toBe('Hide the 1 capped idea (cap 1 reached)');
    expect(V.capLineOf({capped: 2}, 1, false).title).toMatch(/never capped/);
  });
  it('flood mode: one line with the grouped count; the list groups ACTION by type; nothing to say = null', () => {
    expect(V.alertLineOf({flood: null, looseOpen: []})).toBeNull();
    const d = {flood: {threshold: 10, windowMinutes: 10, groups: [{type: 'TARGET_1_HIT', events: 3, rows: 1, firstKey: 'pos:p1'}, {type: 'STOP_NEAR', events: 2, rows: 0, firstKey: null}]}, looseOpen: []};
    const v = V.alertLineOf(d);
    expect(v.button).toBe('Flood mode · 5 alerts grouped · show');
    expect(v.flood.text).toMatch(/more than 10 alerts in 10 min: ACTION grouped by type, CRITICAL unchanged, nothing dropped/);
    expect(v.flood.groups.map(g => [g.text, g.firstKey])).toEqual([['target 1 hit ×3 on 1 row', 'pos:p1'], ['stop near ×2', null]]);
  });
  it('alerts on no row: counted, at most four tags, ACTION ones can be acknowledged (amber line)', () => {
    const g = (id, tier, type) => ({id, tier, count: 1, ids: [id], latest: {event_type: type, event_at: '2026-10-08T05:30:00Z'}});
    const v = V.alertLineOf({flood: null, looseOpen: [g('a', 'action', 'DAILY_NOTE'), g('b', 'critical', 'STOP_HIT'), g('c', 'action', 'X'), g('d', 'action', 'Y'), g('e', 'action', 'Z')]});
    expect(v.button).toBe('5 alerts not on a row · show');
    expect(v.tone).toBe('action');
    expect(v.loose.tags).toHaveLength(4);
    expect(v.loose.more).toBe(' +1 more (Review → Alert history)');
    expect(v.loose.canAck).toBe(true);
    expect(V.looseAckRow(g('a', 'action', 'X')).name).toBe('alert not on a row');
  });
  it('display marks: shown ideas and alerts, ACTION collapsed in flood mode, capped ideas', () => {
    const lanes = [{id: 'decide', cappedEvents: ['9'], rows: [{kind: 'idea', src: {event_id: '7'}}, {kind: 'idea', capped: true, src: {event_id: '9'}}]}];
    const rows = [{alerts: [{tier: 'critical', ids: ['c1']}, {tier: 'action', ids: ['a1']}]}];
    expect(V.displayMarks({lanes, rows, flood: null})).toEqual({shown: ['7', 'c1', 'a1'], collapsed: [], capped: ['9']});
    expect(V.displayMarks({lanes, rows, flood: {groups: []}})).toEqual({shown: ['7', 'c1'], collapsed: ['a1'], capped: ['9']});
  });
  it('the phone tabs: your trades, every idea section', () => {
    const lanes = [{id: 'active', total: 12}, {id: 'decide', total: 3}, {id: 'entry', total: 2}, {id: 'done', total: 5}];
    expect(V.phoneTabCounts(lanes).map(t => t.text)).toEqual(['Trades 12', 'Ideas 10']);
    expect(V.phoneTabOf('held')).toBe('ideas');
  });
});

describe('the React Desk in the page: the shell plays the Desk\'s sounds at once (no frame to wait for)', () => {
  const make = (inPage, storage = memStore()) => {
    let t = 1000;
    const s = createShellSound({storage, id: 'S0', now: () => t, deskInPage: () => inPage.on, originAllowed: () => true});
    s.start();
    return {s, step: ms => { t += ms; }};
  };
  it('on /orchestrator without a frame hello: plays and reads alerts immediately while the React Desk is drawn', () => {
    const inPage = {on: true};
    const {s} = make(inPage);
    s.focus(); s.setPath('/orchestrator');
    expect(s.deskPending()).toBe(false);
    expect(s.shouldPoll(false)).toBe(true);
    expect(s.shellPlays()).toBe(true);
  });
  it('the framed Desk is unchanged: the shell waits for the frame and stays quiet meanwhile', () => {
    const {s} = make({on: false});
    s.focus(); s.setPath('/orchestrator');
    expect(s.deskPending()).toBe(true);
    expect(s.shellPlays()).toBe(false);
    expect(s.shouldPoll(false)).toBe(false);
  });
  it('the React Desk tab is a desk tab in the election: it owns sound before a more recently focused tab', () => {
    const storage = memStore();
    let t = 1000;
    const a = createShellSound({storage, id: 'A', now: () => t, deskInPage: () => true, originAllowed: () => true});
    const b = createShellSound({storage, id: 'B', now: () => t, originAllowed: () => true});
    a.start(); b.start(); a.setPath('/orchestrator'); b.setPath('/dashboard');
    t += 1000; a.focus(); t += 1000; b.focus();
    [a, b].forEach(x => x.onStorage({key: fx.OWNER_PREFIX}));
    expect([a.shellPlays(), b.shellPlays()]).toEqual([true, false]);
  });
  it('desk-presence counts mounts and tells its listeners', () => {
    const seen = [];
    const off = onDeskInPage(on => seen.push(on));
    const r1 = markDeskInPage(), r2 = markDeskInPage();
    expect(deskInPage()).toBe(true);
    r1(); r1();
    expect(deskInPage()).toBe(true);
    r2();
    expect(deskInPage()).toBe(false);
    off();
    expect(seen).toEqual([true, true, true, false]);
  });
});
