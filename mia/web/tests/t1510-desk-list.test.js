// T-1510 (owner 23 Oct 22:30: "make sure the list of Desk is available in the charts, same; both should get the same
// data"): the Charts symbol list equals the Desk list for one fixture: same ids, same groups, same order. Fails on the old
// code: Charts built its own "Ideas" (Active / Approaching / Watch only / Other live) and "My trades" (open + closed legs)
// sections from another ideas read (limit 100, one session) and the Tracker legs, so its groups, rows and order differed.
// Every payload below is SIMULATED.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {readFileSync} from 'node:fs';
import {deskSections} from '../components/chart/desk-list.js';
import {DATASETS} from '../hooks/query-core';
import {railModel} from '../components/chart/model.js';

const require = createRequire(import.meta.url);
const M = require('../../orchestrator/dashboard/desk-model.js');

export const NOW = Date.parse('2026-10-08T11:41:58+05:30');
const at = hm => new Date(Date.parse(`2026-10-08T${hm}:00+05:30`)).toISOString();
export const DESK_FIXTURE = {
  monitor: {view: 'desk', as_of: at('11:41'), config: {}, alerts: [],
    active: [{key: 'P1', position_id: 'P1', tradingsymbol: 'NIFTY26O1325200CE', name: 'NIFTY 13th w OCT 25200 CE (fixture)', exchange: 'NFO', side: 'BUY',
      option_type: 'CE', quantity: 130, lots: 2, avg_price: 118.6, ltp: 121.4, opened_at: at('11:12')}],
    waiting: [],
    queue: {items: [{event_id: 'E-I2', status: 'PENDING_APPROVAL', category: 'IDEA', event_at: at('11:35'),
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
  it('same lanes, same rows, same order as the Desk model on the same reads', () => {
    const desk = M.buildDesk({monitor: DESK_FIXTURE.monitor, ideas: DESK_FIXTURE.ideas.items, history: M.decidedEntriesToday(DESK_FIXTURE.history.items, NOW),
      session: null, limits: {}}, {now: NOW});
    const want = desk.lanes.map(l => ({group: l.id, title: l.title, ids: l.rows.map(r => r.key)}));
    const rail = railModel({desk: deskSections(DESK_FIXTURE, {now: NOW})});
    expect(rail[0].id).toBe('indices');   // the indices stay first
    const got = rail.slice(1).map(s => ({group: s.lane, title: s.title, ids: s.items.map(i => i.deskKey)}));
    expect(got).toEqual(want);
    // the fixture really fills the lanes the trader reads first (an empty Desk would make the comparison vacuous)
    expect(got.find(s => s.group === 'active').ids).toEqual(['pos:P1']);
    expect(got.find(s => s.group === 'decide').ids.length).toBeGreaterThan(0);
    expect(got.find(s => s.group === 'entry').ids.length).toBeGreaterThan(0);
  });
  it('a Desk row opens its own leg or contract; the footer lanes start folded as on the Desk', () => {
    const rail = railModel({desk: deskSections(DESK_FIXTURE, {now: NOW})});
    const active = rail.find(s => s.lane === 'active');
    expect(active.items[0]).toMatchObject({kind: 'trade', id: 'P1', key: 'trade:P1'});
    const decide = rail.find(s => s.lane === 'decide');
    expect(decide.items[0]).toMatchObject({kind: 'desk', symbol: 'NIFTY26O1325300CE', exchange: 'NFO', ideaId: 'I2'});
    expect(rail.filter(s => s.lane && !s.open).map(s => s.lane)).toEqual([...M.FOLDED_BY_DEFAULT]);
  });
  it("the ideas read is the Desk's (same filters), and today's history uses the Desk's one rule", () => {
    expect(DATASETS.deskIdeas.path).toBe('/api/orchestrator/ideas?mode=live&limit=400&notified_only=true');
    expect(DATASETS.deskInbox.path).toBe('/api/orchestrator/inbox?mode=live&limit=200');
    const v2 = readFileSync(new URL('../../orchestrator/dashboard/desk-v2.js', import.meta.url), 'utf8');   // the Desk's own URLs
    expect(v2).toContain('ideas: `${API}/ideas?mode=live&limit=400&notified_only=true`');
    expect(v2).toContain('history: `${API}/inbox?mode=live&limit=200`');
    const items = [{event_id: 'a', status: 'APPROVED', category: 'IDEA', decided_at: at('10:00'), payload: {event_type: 'ACTIVATED'}},
      {event_id: 'b', status: 'PENDING_APPROVAL', category: 'IDEA', decided_at: at('10:00'), payload: {event_type: 'ACTIVATED'}},
      {event_id: 'c', status: 'APPROVED', category: 'IDEA', decided_at: '2026-10-07T10:00:00+05:30', payload: {event_type: 'ACTIVATED'}}];
    expect(M.decidedEntriesToday(items, NOW).map(i => i.event_id)).toEqual(['a']);
  });
});
