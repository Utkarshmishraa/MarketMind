// T-2877 (live 5 Nov 09:30, QPOWER PULLBACK equity): an ACTIVE idea the ideas service did not alert (notify false, with a
// silent_reasons rule) had no inbox card, and the Desk read only notified
// ideas, so it was on no list. Owner 5 Nov: every idea is listed, Ready - verified or Being tested on paper with its one
// reason; nothing dropped. Now the Desk reads every idea of the session and lists such an idea under Being tested on
// paper with "Not alerted: ...". Fixed clock, SIMULATED ideas; fails on the old code (no row, notified-only read).
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {DATASETS} from '../hooks/query-core';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');
const {SOURCES} = require('../lib/desk-logic/desk-sources.js');

const NOW = Date.parse('2026-11-05T09:45:00+05:30');
const QPOWER = {idea_id: 'Q1', symbol: 'QPOWER', kind: 'EQUITY', family: 'PULLBACK', side: 'BUY', status: 'ACTIVE', notify: false,
  silent_reasons: {'*': {cap: 3, reason: 'session_budget'}}, score: 54.9, entry: 1468, stop: 1345.7, targets: [1529.1],
  entry_at: '2026-11-05 09:30:00+05:30', opened_session: '2026-11-05', contract: null,
  events: [{event_id: 'QE1', type: 'NEW_IDEA', at: '2026-11-05T09:30:00+05:30', price: 1468}], approval: {inbox_status: null, approved: false}};
const NOTIFIED = {...QPOWER, idea_id: 'N1', symbol: 'OTHER', notify: true, silent_reasons: {}};
const monitor = {config: {}, active: [], waiting: [], alerts: [], queue: {items: [], blocked: [], hard_to_exit: [], held: [], notices: [], watch: []}};
const session = {mode: 'LIVE', trading_day: true, calendar_verified: true, schedule: {verified: true, segments: {FO: {continuous: ['09:15', '15:40']}}}};

const desk = ideas => M.buildDesk(M.srcBundle({monitor, ideas, session, limits: {}}), {now: NOW});
const watchRows = d => d.lanes.find(l => l.id === 'watch').rows;

describe('an idea the ideas service did not alert is listed, with that reason', () => {
  it('QPOWER is under Being tested on paper with its one reason, never Ready', () => {
    const d = desk([QPOWER]);
    const row = watchRows(d).find(r => r.ideaId === 'Q1');
    expect(row).toBeTruthy();
    expect(row.desk).toMatchObject({action: 'WATCH', reason: 'Not alerted: over the session count limit (3)'});
    expect(row.lvl).toBe('E 1,468.00 · SL 1,345.70 · T1 1,529.10');
    expect(d.lanes.find(l => l.id === 'decide').rows.some(r => r.ideaId === 'Q1')).toBe(false);
    expect(M.whyLine(row).text).toMatch(/^Not alerted: over the session count limit/);
  });
  it('an idea with its own card is not listed twice', () => {
    expect(watchRows(desk([NOTIFIED])).some(r => r.ideaId === 'N1')).toBe(false);   // a notified idea comes with its card
  });
  it('an ended or earlier-session silent idea is not a paper idea of today', () => {
    expect(watchRows(desk([{...QPOWER, status: 'CLOSED'}])).some(r => r.ideaId === 'Q1')).toBe(false);
    // T-3214: an earlier session's running idea is listed once, as a carried row (t3214-desk-carried-ideas.test.js)
    expect(watchRows(desk([{...QPOWER, opened_session: '2026-11-04'}])).filter(r => r.ideaId === 'Q1').map(r => r.key)).toEqual(['carry:Q1']);
  });
  it('the Desk reads every idea of the session, not only the notified ones (one URL for the Desk and Charts)', () => {
    expect(new URL(SOURCES.ideas.url, 'http://x').searchParams.has('notified_only')).toBe(false);
    expect(DATASETS.deskIdeas.path).toBe(SOURCES.ideas.url);
  });
});
