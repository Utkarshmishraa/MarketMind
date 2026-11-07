// Owner decision 5 Nov 2026 13:45 ("Restart the plan"): NIFTY NOV 23450 CE was still held at ~1,129 a day after its
// trailing stop 594.30 was hit (Wed 10:17); the card kept "Rule exit hit" and T3 681.15. Now the Tracker restarts the
// rule plan (PLAN_RESTARTED, trades.plan_restart): the chip and the Targets & stop lead say "Past rule stop · plan
// restarted HH:MM" (T-3194: a state, not an alarm), the events list shows the restart line, the restarted plan's stop and targets are the live ones.
// Fixed clock, SIMULATED fixture of the live leg's expected numbers; fails on the old code.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {latestAdvisory, rowChip} from '../components/personal/model.js';

const NOW = Date.parse('2026-11-05T13:55:00+05:30');
const RESTART_AT = '2026-11-05T08:20:00Z';   // 13:50 IST
const SUMMARY = 'Plan restarted 13:50 · held past the rule stop hit Wed 10:17 · new stop 1,015.15 · next target T9 1,182.15';
const ev = (type, at, price, level, extra = {}) => ({type, at, price, traded: price, level, message: `${type} (fixture)`, retired: false, ...extra});
const TARGETS = [576.65, 627.9, 681.15, 764.65, 848.15, 931.65, 1015.15, 1098.65, 1182.15, 1265.65, 1349.15];
const EVENTS = [
  ev('TARGET_1_HIT', '2026-11-04T03:47:17Z', 585.05, 576.65),
  ev('TARGET_2_HIT', '2026-11-04T03:52:29Z', 629.05, 627.9),
  ev('TRAILING_STOP_HIT', '2026-11-04T04:47:27Z', 587.3, 594.3),
  ...TARGETS.slice(2, 8).map((t, i) => ev(`TARGET_${i + 3}_HIT`, RESTART_AT, 1128.7, t)),
  ev('TRAIL_MOVED', RESTART_AT, 1128.7, 1015.15),
  ev('PLAN_RESTARTED', RESTART_AT, 1128.7, 1015.15, {summary: SUMMARY}),
];
const LEG = {
  id: 'P-23450', tradingsymbol: 'NIFTY26NOV23450CE', display_name: 'NIFTY NOV 23450 CE', underlying: 'NIFTY', kind: 'OPTION',
  option_type: 'CE', exchange: 'NFO', product: 'NRML', side: 'BUY', quantity: 65, lot_size: 65, lots: 1, status: 'OPEN',
  expiry: '2026-11-24', anchor_entry: 519.6, avg_price: 519.6, ltp: 1128.7, opened_at: '2026-11-03T08:23:09Z', events: EVENTS,
  levels: {status: 'AVAILABLE', stop: 436.1, targets: TARGETS, trailing_stop: 1015.15, current_stop: 1015.15,
    extended: {from_n: 4, anchor_target: 681.15, step_r: 1, r: 83.5, label: 'extended (+1 R steps after the last target)'}},
  level_sources: {in_force: {stop: 1015.15, source: 'MIA_RULE', label: 'the rule stop'},
    mia: {source: 'MIA_RULE', status: 'AVAILABLE', stop: 1015.15, initial_stop: 436.1, trailed: true, targets: TARGETS}},
  level_hits: {targets_hit: 8, targets: [], stop: null, restart: {at: RESTART_AT, summary: SUMMARY, stop_before_restart: null}},
};

describe('owner 5 Nov 13:45: the rule plan restarts for a leg held past its rule stop', () => {
  it('the chip says past the rule stop with the restart time, not "Rule exit hit"', () => {
    const chip = latestAdvisory(LEG, NOW);
    expect(chip.word).toBe('Past rule stop · plan restarted 13:50');      // old: "Rule exit hit · Wed 10:17"
    expect(chip.title).toContain(SUMMARY);
  });

  it('T-3194: on a leg that is up the restart is a state (info), on a leg that is down it stays an action', () => {
    const chipOf = p => rowChip({id: p.id, kind: 'open', p}, {now: NOW, config: {}});
    const stop = {risk_now: {stop: 1015.15}};
    const up = chipOf({...LEG, ...stop, open_pnl: 39000});
    expect(up.tier).toBe('info');                                             // old: 'action', "Held past the rule stop"
    expect(up.word).toBe('Past rule stop · plan restarted 13:50');
    expect(chipOf({...LEG, ...stop, open_pnl: -500}).tier).toBe('action');
  });

  it('T-3194: a price through the stop that was not believed has plain words in the events list', async () => {
    const {eventLine} = await import('../components/personal/TradeFile.jsx');
    const doubt = ev('STOP_PRICE_DOUBT', RESTART_AT, 889.75, 900, {message: 'FORCEMOT: Price not believable: one trade ...'});
    expect(eventLine(doubt)).toBe('Price not believable · 889.75 against the stop 900.00');   // old: "Stop price doubt · 900.00 ..."
    expect(eventLine({...doubt, message: 'NIFTY: Read again: ...'})).toMatch(/^Opening price, read again/);
  });

  it('a later stop hit says the rule exit again', () => {
    const again = {...LEG, events: [...EVENTS, ev('TRAILING_STOP_HIT', '2026-11-05T08:40:00Z', 1010.0, 1015.15)]};
    expect(latestAdvisory(again, NOW).word).toMatch(/^Rule exit hit/);
  });

  it('the Targets & stop lead and the events list say the restart', async () => {
    const {tradeCards, eventLine} = await import('../components/personal/TradeFile.jsx');
    const card = tradeCards({id: LEG.id, kind: 'open', p: LEG}, {now: NOW, config: {}, strip: {}}).find(c => c.id === 'targets');
    const html = renderToStaticMarkup(card.body);
    expect(html).toContain('Past rule stop, plan restarted 13:50: Stop in force ₹1,015.15');
    expect(html).toContain('next target T9 ₹1,182.15 · extended');
    expect(eventLine(EVENTS.at(-1))).toBe(SUMMARY);
  });
});
