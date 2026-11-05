// T-2960 / T-2965 / T-2782 (owner 5 Nov 2026 16:10: no shadow mode): a forward paper trial's idea (notify false, reason
// paper_trial, ideas/ideas/paper_trials.py) is listed under Being tested on paper in the Index options section, chip
// PAPER TRIAL, its reason in plain words, never Ready. Fails on the old code: the row said "Not alerted: paper trial"
// with chip NOT ALERTED and sat among the stock options. Fixed clock, SIMULATED idea.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-11-06T11:00:00+05:30');
const TRIAL = {idea_id: 'TR1', symbol: 'NIFTY', kind: 'OPTION', family: 'TRIAL_NIFTY_ORB60', side: 'BUY', status: 'ACTIVE', notify: false,
  silent_reasons: {'*': {cap: null, reason: 'paper_trial', ticket: 'T-2960'}}, entry: 100, stop: 64, targets: [172],
  entry_at: '2026-11-06T10:30:00+05:30', opened_session: '2026-11-06',
  contract: {tradingsymbol: 'NIFTY26N1024050CE', underlying: 'NIFTY', option_type: 'CE', strike: 24050, lot_size: 75, exchange: 'NFO'},
  events: [{event_id: 'TE1', type: 'NEW_IDEA', at: '2026-11-06T10:30:00+05:30', price: 100}], approval: {inbox_status: null, approved: false}};
const monitor = {config: {}, active: [], waiting: [], alerts: [], queue: {items: [], blocked: [], hard_to_exit: [], held: [], notices: [], watch: []}};
const session = {mode: 'LIVE', trading_day: true, calendar_verified: true, schedule: {verified: true, segments: {FO: {continuous: ['09:15', '15:40']}}}};
const desk = ideas => M.buildDesk(M.srcBundle({monitor, ideas, session, limits: {}}), {now: NOW});

describe('a forward paper trial idea on the Desk', () => {
  it('is Being tested on paper with its trial and never Ready', () => {
    const d = desk([TRIAL]);
    const row = d.lanes.find(l => l.id === 'watch').rows.find(r => r.ideaId === 'TR1');
    expect(row.desk).toMatchObject({action: 'WATCH'});
    expect(row.desk.reason).toBe('Being tested on paper: forward paper trial T-2960 (pre-registered); it never alerts and is judged by your proof rule after 30 paper ideas');
    expect(row.chip.text).toBe('PAPER TRIAL');
    expect(row.sub).toMatch(/paper trial · not your trade$/);
    expect(d.lanes.find(l => l.id === 'decide').rows.some(r => r.ideaId === 'TR1')).toBe(false);
  });
  it('sits in the Index options section (T-2951)', () => {
    const [idx, opt] = M.assetSections(desk([TRIAL]).lanes);
    expect(idx.lanes.flatMap(l => l.rows).map(r => r.ideaId)).toEqual(['TR1']);
    expect(opt.lanes.flatMap(l => l.rows).some(r => r.ideaId === 'TR1')).toBe(false);
  });
});
