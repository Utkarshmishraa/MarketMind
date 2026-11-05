// T-1752: the Desk and the Charts list read the decisions service's session views (/ideas?session=latest&carry=true,
// /inbox?view=history) WITHOUT changing what the Desk lists: the old filters stay (mode=live, limit=400 / 200; an
// earlier attempt dropped them, so the route default limit 100 applied). T-2877 (owner 5 Nov: every idea is listed): the
// ideas read no longer asks for notified ideas only.
// Pre-open, before any idea exists today, `latest` is yesterday's session: the Desk must not show yesterday's ideas as
// today's (no Waiting-for-entry row, nothing in Ended today, no decided-today history). Every payload is SIMULATED.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {DATASETS} from '../hooks/query-core';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');
const {SOURCES} = require('../lib/desk-logic/desk-sources.js');   // T-2524: the Desk's read table

const query = path => Object.fromEntries(new URL(path, 'http://x').searchParams);

describe('T-1752 Desk list routes', () => {
  it('keep the Desk filters and add the session views (Desk SOURCES and the shared datasets are one URL)', () => {
    expect(query(SOURCES.ideas.url)).toEqual({mode: 'live', limit: '400', session: 'latest', carry: 'true'});
    expect(query(SOURCES.history.url)).toEqual({mode: 'live', limit: '200', view: 'history'});
    expect(DATASETS.deskIdeas.path).toBe(SOURCES.ideas.url);
    expect(DATASETS.deskInbox.path).toBe(SOURCES.history.url);
    expect(SOURCES.testQueue).toBeUndefined();   // T-1851: the old recorded replay queue is retired
  });

  it("pre-open with only yesterday's ideas (what session=latest answers then): none is shown as today's", () => {
    const NOW = Date.parse('2026-10-09T08:40:00+05:30');            // Friday pre-open; the last ideas are Thursday's
    const y = hm => `2026-10-08T${hm}:00+05:30`;
    const contract = n => ({tradingsymbol: `NIFTY26O13${n}CE`, exchange: 'NFO', display_name: `NIFTY ${n} CE (fixture)`, underlying: 'NIFTY'});
    const ideas = [
      {idea_id: 'Y-WAIT', symbol: 'NIFTY', kind: 'OPTION', status: 'PENDING', opened_session: '2026-10-08', entry_at: y('10:00'),
        events: [{type: 'IDEA', at: y('10:00')}], contract: contract(25100), approval: {inbox_status: 'APPROVED'}},
      {idea_id: 'Y-APPR', symbol: 'RELIANCE', kind: 'EQUITY', status: 'APPROACHING', opened_session: '2026-10-08',
        events: [{type: 'APPROACHING', at: y('11:30')}]},
      {idea_id: 'Y-STOP', symbol: 'NIFTY', kind: 'OPTION', status: 'STOP_HIT', opened_session: '2026-10-08', entry_at: y('12:00'),
        events: [{type: 'IDEA', at: y('12:00')}, {type: 'STOP_HIT', at: y('13:10')}], contract: contract(25200), approval: {inbox_status: 'APPROVED'}},
    ];
    const history = [{event_id: 'H-Y', status: 'APPROVED', category: 'IDEA', decided_at: y('12:01'), event_at: y('12:00'),
      payload: {idea_id: 'Y-STOP', event_type: 'ACTIVATED', contract: contract(25200)}}];
    const monitor = {view: 'desk', as_of: '2026-10-09T08:40:00+05:30', config: {}, alerts: [], active: [], waiting: [],
      queue: {items: []}, blocked: [], held: [], hard_to_exit: [], notices: [], watch: []};
    const desk = M.buildDesk({monitor, ideas, history: M.decidedEntriesToday(history, NOW), session: null, limits: {}}, {now: NOW});
    const rows = desk.lanes.flatMap(l => l.rows.map(r => ({lane: l.id, ...r})));
    expect(M.decidedEntriesToday(history, NOW)).toEqual([]);          // yesterday's decision is not "decided today"
    expect(rows.filter(r => ['Y-WAIT', 'Y-APPR', 'Y-STOP'].includes(r.ideaId) && !r.carried)).toEqual([]);
    expect(rows.filter(r => r.lane === 'ended' || r.lane === 'entrywait')).toEqual([]);
  });
});
