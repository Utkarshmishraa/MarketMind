// T-3214 (owner 7 Nov 2026: "why is our equity section empty ... should the equity list not be kept as and when breakout
// happens?"): a stock breakout idea runs for days, but its card lapses at the end of its first session and the Desk listed
// today's ideas only, so every running stock idea of an earlier session was on no list (live Sat 7 Nov: 41 running stock
// ideas, Stocks (equity) 0). Now every running idea of an earlier session with no row of its own is listed under Being
// tested on paper, labelled CARRIED with the day it opened, in its own segment's section (stocks, stock options, index
// options alike). Fixed clock, SIMULATED ideas; fails on the old code (no row).
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-11-07T15:00:00+05:30');   // Saturday, off-market
const STOCK = {idea_id: 'S1', symbol: 'MOTILALOFS', kind: 'EQUITY', segment: 'STOCK', family: 'BREAKOUT', side: 'BUY', status: 'ACTIVE', notify: true,
  silent_reasons: {}, entry: 1098, stop: 1030.65, targets: [1131.65], entry_at: '2026-11-06 14:30:00+05:30', opened_session: '2026-11-06', contract: null,
  events: [{event_id: 'SE1', type: 'NEW_IDEA', at: '2026-11-06T14:30:00+05:30', price: 1098}], approval: {inbox_status: 'LAPSED', approved: false}};
const QUIET = {...STOCK, idea_id: 'S2', symbol: 'WIPRO', notify: false, silent_reasons: {'*': {cap: null, reason: 'min_score'}}, opened_session: '2026-11-05'};
const OPTION = {...STOCK, idea_id: 'O1', symbol: 'HAL', kind: 'OPTION', segment: 'FNO', family: 'STAGED_BREAKOUT',
  contract: {tradingsymbol: 'HAL26NOV4900CE', exchange: 'NFO', underlying: 'HAL', option_type: 'CE', strike: 4900, expiry: '2026-11-24', lot_size: 150}};
const monitor = {config: {}, active: [], waiting: [], alerts: [], queue: {items: [], blocked: [], hard_to_exit: [], held: [], notices: [], watch: []}};
const session = {mode: 'LIVE', trading_day: false, calendar_verified: true, schedule: {verified: true, segments: {}}};

const desk = (ideas, now = NOW) => M.buildDesk(M.srcBundle({monitor, ideas, session, limits: {}}), {now});
const section = (d, id) => M.assetSections(d.lanes).find(s => s.id === id);
const watchRows = d => d.lanes.find(l => l.id === 'watch').rows;

describe('running ideas of an earlier session stay on the Desk, labelled carried', () => {
  it('a running stock breakout of yesterday is in Stocks (equity), Being tested on paper, never Ready', () => {
    const d = desk([STOCK]);
    const row = watchRows(d).find(r => r.ideaId === 'S1');
    expect(row).toMatchObject({key: 'carry:S1', segment: 'STOCK', carried: true, chip: {text: 'CARRIED', tone: 'info'}});
    expect(row.sub).toBe('BREAKOUT · running since Fri 6 Nov · paper idea · not your trade');
    expect(row.lvl).toBe('E 1,098.00 · SL 1,030.65 · T1 1,131.65');
    expect(row.desk).toMatchObject({action: 'WATCH'});
    expect(row.desk.reason).toMatch(/^Carried: opened Fri 6 Nov, still running on paper/);
    expect(section(d, 'stock').total).toBe(1);
    expect(d.lanes.find(l => l.id === 'decide').rows).toHaveLength(0);
  });
  it('a carried idea the service kept quiet says that too', () => {
    const row = watchRows(desk([QUIET])).find(r => r.ideaId === 'S2');
    expect(row.desk.reason).toBe('Carried: opened Thu 5 Nov, still running on paper; its card was for that session · Not alerted: score below the minimum');
  });
  it('segment-generic: a carried option idea goes to its own option section', () => {
    const d = desk([OPTION]);
    expect(section(d, 'option').total).toBe(1);
    expect(section(d, 'stock').total).toBe(0);
  });
  it('an ended idea, or an idea of today, is never a carried row', () => {
    expect(watchRows(desk([{...STOCK, status: 'CLOSED'}])).length).toBe(0);
    const today = desk([STOCK], Date.parse('2026-11-06T15:00:00+05:30'));
    expect(watchRows(today).some(r => r.key === 'carry:S1')).toBe(false);
  });
  it('an idea you hold (its row above) is not listed twice', () => {
    const held = {...monitor, active: [{key: 'P1', position_id: 'P1', kind: 'EQUITY', name: 'MOTILALOFS', tradingsymbol: 'MOTILALOFS', exchange: 'NSE',
      link: {idea_id: 'S1'}, idea_id: 'S1', side: 'BUY', quantity: 1, avg_price: 1098, ltp: 1100}]};
    const d = M.buildDesk(M.srcBundle({monitor: held, ideas: [STOCK], session, limits: {}}), {now: NOW});
    expect(watchRows(d).some(r => r.key === 'carry:S1')).toBe(false);
  });
});
