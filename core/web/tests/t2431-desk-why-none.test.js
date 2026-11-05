// T-2431 (owner 30 Oct 2026): on a day with no Ready-to-take card the Desk says why in one plain line, from the server's
// one take-or-watch rule (GET /monitor queue.why_none.text, orchestrator/ideas/desk_action.py why_none). The web only
// shows it: under the empty Ready-to-take list, never when a card is ready, never in TEST mode. Fails on the old code:
// the empty line was always the fixed "A card moves here only when every check passes." SIMULATED data, fixed clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-10-30T06:00:00Z');   // 11:30 IST
const at = min => new Date(NOW - min * 60000).toISOString();
const card = (id, over = {}) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: at(5),
  payload: {symbol: 'SIMCO', event_type: 'ACTIVATED', side: 'BUY', price: 121.68, idea_id: id,
    contract: {tradingsymbol: `SIMCO26NOV${id}CE`, option_type: 'CE', lot_size: 100, underlying: 'SIMCO'}, detail: {stop: 100, targets: [150]}},
  risk_gate: {verdict: 'PASS', checks: []}, ...over});
const WATCH = card('W1', {desk_action: 'WATCH', watch_reason: 'Entry window closed: after 14:30 IST'});
const TAKE = card('T1', {desk_action: 'TAKE', why_take: 'Risk checks pass · Liquid · Entry reached · Inside the entry window'});
const WHY = '12 setups today: 9 held by the backtest, 2 too late to enter, 1 failed liquidity';
const build = (items, whyNone, opts = {}) => M.buildDesk({session: {mode: 'LIVE', calendar_verified: true}, limits: {},
  monitor: {config: {}, active: [], waiting: [], alerts: [],
    queue: {items, blocked: [], hard_to_exit: [], held: [], notices: [], watch: [], ...(whyNone ? {why_none: whyNone} : {})}}}, {now: NOW, ...opts});
// what DeskList renders under each asset section: the lane's own empty line when the whole lane is empty
const shownEmpty = desk => M.assetSections(desk.lanes).map(s => s.lanes.find(l => l.id === 'decide')).filter(l => !l.rows.length).map(l => l.empty);

describe('T-2431 why nothing is Ready to take, one plain line', () => {
  it('no Ready card: the empty Ready-to-take line carries the server count by reason', () => {
    const desk = build([WATCH], {setups: 12, ready: 0, counts: [], text: WHY});
    expect(desk.lanes.find(l => l.id === 'decide').rows).toEqual([]);
    expect(shownEmpty(desk)).toEqual([`Nothing verified now. ${WHY}`, `Nothing verified now. ${WHY}`, `Nothing verified now. ${WHY}`]);   // T-2951: three sections
  });
  it('no setups at all: says so plainly', () => {
    const desk = build([], {setups: 0, ready: 0, counts: [], text: 'No setups today yet.'});
    expect(desk.lanes.find(l => l.id === 'decide').empty).toBe('Nothing verified now. No setups today yet.');
  });
  it('a Ready card is listed: the line is not shown (act-now first)', () => {
    const desk = build([TAKE, WATCH], {setups: 2, ready: 1, counts: [], text: '2 setups today: 1 ready to take, 1 too late to enter'});
    const decide = desk.lanes.find(l => l.id === 'decide');
    expect(decide.rows.map(r => r.ideaId)).toEqual(['T1']);
    // the option section lists the card; the empty stock section says only that it has no rows
    expect(shownEmpty(desk)).toEqual(['No index option rows here.', 'No stock rows here.']);   // T-2951: index section first
  });
  it('an older server without why_none keeps the fixed line; TEST mode never shows the live count', () => {
    expect(build([WATCH], null).lanes.find(l => l.id === 'decide').empty)
      .toBe('Nothing verified now. An idea shows here only when its type is proven (paper record and backtest) and every live check passes.');
    const test = build([WATCH], {text: WHY}, {test: true});
    expect(test.lanes.find(l => l.id === 'decide').empty).not.toContain(WHY);
  });
  it('plain words only: no internal codes reach the line', () => {
    const line = build([WATCH], {text: WHY}).lanes.find(l => l.id === 'decide').empty;
    expect(line).not.toMatch(/[A-Z]{2,}_[A-Z]+|T-\d+/);
  });
});
