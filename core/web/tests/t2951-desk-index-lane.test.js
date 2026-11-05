// T-2951 (T-2737 owner-vs-system study 5 Nov: 19 index option ideas among 824 stock-option ideas; the owner's profit came
// from NIFTY): index option ideas are their own first section on the Desk list (the server's asset_lane INDEX_OPTION on
// each queue row) and the empty Ready line names their own why-none count (queue.why_none.by_lane), so they are never
// buried under stock options. Fails on the old code: two sections (Options, Stocks) and no index count. SIMULATED data,
// fixed clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-11-05T06:00:00Z');   // 11:30 IST
const at = min => new Date(NOW - min * 60000).toISOString();
const card = (id, sym, lane, over = {}) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: at(5),
  asset_lane: lane, desk_action: 'WATCH', watch_reason: 'Being tested on paper: idea type not proven on paper',
  payload: {symbol: sym, event_type: 'ACTIVATED', side: 'BUY', price: 120, idea_id: id,
    contract: {tradingsymbol: `${sym}26NOV${id}CE`, option_type: 'CE', lot_size: 75, underlying: sym}, detail: {stop: 100, targets: [150]}},
  risk_gate: {verdict: 'PASS', checks: []}, ...over});
const build = (items, whyNone) => M.buildDesk({session: {mode: 'LIVE', calendar_verified: true}, limits: {},
  monitor: {config: {}, active: [], waiting: [], alerts: [],
    queue: {items, blocked: [], hard_to_exit: [], held: [], notices: [], watch: [], ...(whyNone ? {why_none: whyNone} : {})}}}, {now: NOW});

describe('T-2951 index option ideas have their own Desk section', () => {
  it('a NIFTY idea sits in Index options, first; stock options in their own section after it', () => {
    const items = [card('S1', 'SIMCO', 'STOCK_OPTION'), card('S2', 'SIMCO', 'STOCK_OPTION'), card('N1', 'NIFTY', 'INDEX_OPTION')];
    const secs = M.assetSections(build(items).lanes);
    expect(secs.map(s => s.id)).toEqual(['index', 'option', 'stock']);
    const ids = s => s.lanes.flatMap(l => l.rows).map(r => r.ideaId);
    expect(ids(secs[0])).toEqual(['N1']);
    expect(ids(secs[1]).sort()).toEqual(['S1', 'S2']);
    expect([secs[0].total, secs[1].total]).toEqual([1, 2]);
  });

  it('the empty Ready line adds the index options\' own count', () => {
    const why = {setups: 6, ready: 0, counts: [], text: '6 setups today: 6 idea type not proven on paper',
      by_lane: {INDEX_OPTION: {setups: 1, ready: 0, counts: [], text: '1 setup today: 1 not with the NIFTY day', label: 'index options'},
        STOCK_OPTION: {setups: 5, ready: 0, counts: [], text: '5 setups today: 5 idea type not proven on paper', label: 'stock options'}}};
    const decide = build([card('S1', 'SIMCO', 'STOCK_OPTION')], why).lanes.find(l => l.id === 'decide');
    expect(decide.empty).toBe('Nothing verified now. 6 setups today: 6 idea type not proven on paper Index options: 1 setup today: 1 not with the NIFTY day.');
  });

  it('the Why-no-alert review lists each asset lane first, index options on top', () => {
    const REVIEW = require('../lib/desk-logic/desk-review.js');
    const fam = {family: 'STAGED_BREAKOUT', setups: 41, alerted: 40, held: 1, waiting: 0, verdict: '40 alerted'};
    const answer = {session: '2026-11-05', as_of: '2026-11-05T12:40:00+05:30', families: [fam],
      by_lane: {STOCK_OPTION: {label: 'stock options', setups: 40, alerted: 40, held: 0, waiting: 0},
        INDEX_OPTION: {label: 'index options', setups: 1, alerted: 0, held: 1, waiting: 0}}};
    const [lanes, table] = REVIEW.quietView(answer, '2026-11-05').blocks;
    expect(lanes.testid).toBe('why-quiet-lanes');
    expect(lanes.rows).toEqual([['Index options', '1', '0', '1', '0'], ['Stock options', '40', '40', '0', '0']]);
    expect(table.testid).toBe('why-quiet');
    expect(REVIEW.quietView({...answer, by_lane: undefined}, '2026-11-05').blocks[0].testid).toBe('why-quiet');
  });

  it('a day with no index setup says so; an older answer without by_lane adds nothing', () => {
    const base = {setups: 2, ready: 0, counts: [], text: '2 setups today: 2 too late to enter'};
    expect(build([], {...base, by_lane: {STOCK_OPTION: {...base, label: 'stock options'}}}).lanes.find(l => l.id === 'decide').empty)
      .toBe('Nothing verified now. 2 setups today: 2 too late to enter Index options: no setups today yet.');
    expect(build([], base).lanes.find(l => l.id === 'decide').empty).toBe('Nothing verified now. 2 setups today: 2 too late to enter');
  });
});
