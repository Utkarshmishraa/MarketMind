// T-1510 (owner 23 Oct 22:30: "make sure the list of Desk is available in the charts, same; both should get the same
// data"): the Charts symbol list equals the Desk list for one fixture: same ids, same groups, same order. Fails on the old
// code: Charts built its own "Ideas" (Active / Approaching / Watch only / Other live) and "My trades" (open + closed legs)
// sections from another ideas read (limit 100, one session) and the Tracker legs, so its groups, rows and order differed.
// Every payload below is SIMULATED.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {HISTORY_LANE, deskSections} from '../components/chart/desk-list.js';
import {DATASETS} from '../hooks/query-core';
import {DESK_MONITOR_PATH} from '../components/alerts-global/monitor-paths.js';
import {railModel} from '../components/chart/model.js';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');
const R = require('../lib/desk-logic/desk-rows.js');

export const NOW = Date.parse('2026-10-08T11:41:58+05:30');
const at = hm => new Date(Date.parse(`2026-10-08T${hm}:00+05:30`)).toISOString();
export const DESK_FIXTURE = {
  monitor: {view: 'desk', as_of: at('11:41'), config: {}, alerts: [],
    active: [{key: 'P1', position_id: 'P1', tradingsymbol: 'NIFTY26O1325200CE', name: 'NIFTY 13th w OCT 25200 CE (fixture)', exchange: 'NFO', side: 'BUY',
      option_type: 'CE', quantity: 130, lots: 2, avg_price: 118.6, ltp: 121.4, opened_at: at('11:12')}],
    waiting: [],
    queue: {items: [{event_id: 'E-I2', status: 'PENDING_APPROVAL', category: 'IDEA', event_at: at('11:35'), desk_action: 'TAKE', why_take: 'backtest, time window, liquidity and risk checks pass',
      payload: {idea_id: 'I2', event_type: 'ACTIVATED', symbol: 'NIFTY', side: 'BUY',
        contract: {tradingsymbol: 'NIFTY26O1325300CE', exchange: 'NFO', display_name: 'NIFTY 13th w OCT 25300 CE (fixture)', underlying: 'NIFTY'}}}],
    blocked: [], held: [], hard_to_exit: [], notices: [], watch: []}},
  ideas: {items: [
    {idea_id: 'I2', symbol: 'NIFTY', underlying: 'NIFTY', kind: 'OPTION', status: 'ACTIVE', opened_session: '2026-10-08', entry_at: at('11:35'),
      contract: {tradingsymbol: 'NIFTY26O1325300CE', exchange: 'NFO', display_name: 'NIFTY 13th w OCT 25300 CE (fixture)'}},
    {idea_id: 'I3', symbol: 'RELIANCE', kind: 'EQUITY', status: 'APPROACHING', opened_session: '2026-10-08', events: [{type: 'APPROACHING', at: at('11:30')}]},
  ]},
  history: {items: []},
  session: null,
};

describe('T-1510 the Charts list is the Desk list', () => {
  it('T-1897 uses plain entry-detected wording and its detection time for linked trades', () => {
    const text = R.ideaTimeLabel({status: 'ACTIVE', events: [{type: 'ENTRY_DETECTED', at: at('11:38')}]}, 'ACTIVE');
    expect(text).toMatch(/^entry detected .+ IST$/);
    expect(text).not.toMatch(/ENTRY_DETECTED|trigger time/);
  });

  it('same lanes, same rows, same order as the Desk model on the same reads', () => {
    const desk = M.buildDesk({monitor: DESK_FIXTURE.monitor, ideas: DESK_FIXTURE.ideas.items, history: M.decidedEntriesToday(DESK_FIXTURE.history.items, NOW),
      session: null, limits: {}}, {now: NOW});
    const want = desk.lanes.map(l => ({group: l.id, title: l.title, ids: l.rows.map(r => r.key)}));
    const rail = railModel({desk: deskSections(DESK_FIXTURE, {now: NOW})});
    // T-2196: My trades leads the rail (the shared row model's; T-2507 B2: the Desk itself lists no trade), then the
    // Desk's lanes in the Desk's order (T-2340: the indices are in the pick bar)
    expect(rail[0].id).toBe('desk-active');
    const got = rail.map(s => ({group: s.lane, title: s.title, ids: s.items.map(i => i.deskKey)}));
    expect(got.filter(s => s.group !== 'active')).toEqual(want);
    expect(want.some(s => s.group === 'active')).toBe(false);
    // the fixture really fills the lanes the trader reads first (an empty Desk would make the comparison vacuous)
    expect(got.find(s => s.group === 'active').ids).toEqual(['pos:P1']);
    expect(got.find(s => s.group === 'decide').ids.length).toBeGreaterThan(0);
    expect(got.find(s => s.group === 'watch').ids.length).toBeGreaterThan(0);   // T-2111: the approaching idea is Watch only
  });
  it('a Desk row opens its own leg or contract; the footer lanes start folded as on the Desk', () => {
    const rail = railModel({desk: deskSections(DESK_FIXTURE, {now: NOW})});
    const active = rail.find(s => s.lane === 'active');
    expect(active.items[0]).toMatchObject({kind: 'trade', id: 'P1', key: 'trade:P1'});
    const decide = rail.find(s => s.lane === 'decide');
    expect(decide.items[0]).toMatchObject({kind: 'desk', symbol: 'NIFTY26O1325300CE', exchange: 'NFO', ideaId: 'I2'});
    expect(rail.filter(s => s.lane && !s.open).map(s => s.lane)).toEqual([...M.FOLDED_BY_DEFAULT]);
  });
  // T-2152: after T-2111 the rail listed the lanes but not the server's verdict; Ready to take and Watch only now carry
  // the Desk card's own words (rowView take.why / watch), so Charts and the Desk say the same thing
  it('Ready to take and Watch only rows carry the Desk card verdict line, word for word', () => {
    const desk = M.buildDesk({monitor: DESK_FIXTURE.monitor, ideas: DESK_FIXTURE.ideas.items, history: [], session: null, limits: {}}, {now: NOW});
    const rail = railModel({desk: deskSections(DESK_FIXTURE, {now: NOW})});
    const deskWords = id => desk.lanes.find(l => l.id === id).rows.map(r => { const v = M.rowView(r); return v.take ? v.take.why : v.watch; });
    const railWords = id => rail.find(s => s.lane === id).items.map(i => i.verdict);
    expect(railWords('decide')).toEqual(['Why verified: backtest, time window, liquidity and risk checks pass']);
    expect(railWords('decide')).toEqual(deskWords('decide'));
    expect(railWords('watch').length).toBeGreaterThan(0);
    for (const w of railWords('watch')) expect(w.startsWith(`${R.WATCH_ONLY} · `)).toBe(true);
    expect(railWords('watch')).toEqual(deskWords('watch'));
    expect(rail.find(s => s.lane === 'active').items.every(i => !i.verdict)).toBe(true);   // your own trade has no verdict line
  });
  it("the ideas read is the Desk's (same filters), and today's history uses the Desk's one rule", () => {
    expect(DATASETS.deskIdeas.path).toBe('/api/ideas/list?mode=live&limit=400&session=latest&carry=true');   // T-2877: every idea
    expect(DATASETS.deskInbox.path).toBe('/api/ideas/inbox?mode=live&limit=200&view=history');
    // the Desk's own URLs (desk-sources.js SOURCES, T-1574 / T-2524): the Charts list reads exactly what the Desk reads
    const {SOURCES} = require('../lib/desk-logic/desk-sources.js');
    expect(DATASETS.deskIdeas.path).toBe(SOURCES.ideas.url);
    expect(DATASETS.deskInbox.path).toBe(SOURCES.history.url);
    expect(DESK_MONITOR_PATH).toBe(SOURCES.monitor.url);   // T-2592: the Desk view of the one monitor dataset
    const items = [{event_id: 'a', status: 'APPROVED', category: 'IDEA', decided_at: at('10:00'), payload: {event_type: 'ACTIVATED'}},
      {event_id: 'b', status: 'PENDING_APPROVAL', category: 'IDEA', decided_at: at('10:00'), payload: {event_type: 'ACTIVATED'}},
      {event_id: 'c', status: 'APPROVED', category: 'IDEA', decided_at: '2026-10-07T10:00:00+05:30', payload: {event_type: 'ACTIVATED'}}];
    expect(M.decidedEntriesToday(items, NOW).map(i => i.event_id)).toEqual(['a']);
  });
});

// T-1698: the Charts page reads the /inbox history only when the Finished lane is opened (the list's 112 KB on load)
describe('T-1698 the history waits for the Finished lane', () => {
  const decided = {event_id: 'E-D1', status: 'LAPSED', category: 'IDEA', title: 'TCS', event_at: at('10:50'), decided_at: at('11:00'),
    payload: {idea_id: 'I-DONE', event_type: 'ACTIVATED', symbol: 'TCS', contract: {tradingsymbol: 'TCS26OCT4000CE', exchange: 'NFO'}}};
  it('the history feeds only the Finished lane, which starts folded', () => {
    expect(HISTORY_LANE).toBe('done');
    expect(M.FOLDED_BY_DEFAULT).toContain(HISTORY_LANE);   // the deferral relies on it being folded
    const without = deskSections({...DESK_FIXTURE, history: undefined}, {now: NOW});
    const withIt = deskSections({...DESK_FIXTURE, history: {items: [decided]}}, {now: NOW});
    // every other lane is the same without the history read
    const lanes = secs => secs.filter(s => s.lane !== HISTORY_LANE).map(s => [s.lane, s.items.map(i => i.deskKey)]);
    expect(lanes(without)).toEqual(lanes(withIt));
    expect(without.find(s => s.lane === HISTORY_LANE)).toMatchObject({pending: true, open: false, items: []});
    const done = withIt.find(s => s.lane === HISTORY_LANE);
    expect(done.pending).toBe(false);
    expect(done.items.map(i => i.deskKey)).toEqual(['end:I-DONE']);
    expect(withIt.filter(s => s.pending)).toEqual([]);
  });
});
