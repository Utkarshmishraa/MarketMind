// Owner 5 Nov 2026 (03:10, NIFTY NOV 23450 CE "calculation mismatch"): the Targets & stop table listed T1 576.65 / T2
// 627.90 as targets to come under a stop in force of 594.30, the events read "Trail moved 656.00" (the peak, not the stop
// moved to) and "Target 1 hit 585.05" (what traded, not the target). Now: an event's figure is its level (the Tracker's
// `level`), a recorded hit is marked on its rung with its time and traded price, the lead names the next target, and
// each premium level carries its NIFTY level (`underlying_at`, modelled). Fixed clock; fails on the old code.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {latestAdvisory, stopMoves} from '../components/personal/model.js';
import {priceLadder} from '../components/personal/plain.js';

const NOW = Date.parse('2026-11-05T03:10:00+05:30');
const ev = (type, at, price, level) => ({type, at, price, traded: price, level, message: `${type} (fixture)`, retired: false});
const EVENTS = [
  ev('PERSONAL_OPENED', '2026-11-03T08:23:09Z', 514.8, null),
  ev('TRAIL_MOVED', '2026-11-04T03:46:25Z', 562.45, 499.8),
  ev('TARGET_1_HIT', '2026-11-04T03:47:17Z', 585.05, 576.65),
  ev('TRAIL_MOVED', '2026-11-04T03:50:45Z', 610.0, 547.35),
  ev('TARGET_2_HIT', '2026-11-04T03:52:29Z', 629.05, 627.9),
  ev('TRAIL_MOVED', '2026-11-04T03:57:48Z', 656.0, 593.35),
  ev('TRAILING_STOP_HIT', '2026-11-04T04:47:27Z', 587.3, 593.35),
];
const LEG = {
  id: 'P-5NOV', tradingsymbol: 'NIFTY26NOV23450CE', display_name: 'NIFTY NOV 23450 CE', underlying: 'NIFTY', kind: 'OPTION',
  option_type: 'CE', exchange: 'NFO', product: 'NRML', side: 'BUY', quantity: 65, lot_size: 65, lots: 1, status: 'OPEN',
  expiry: '2026-11-23', avg_price: 519.6, ltp: 621.75, opened_at: '2026-11-03T08:23:09Z', events: EVENTS,
  levels: {status: 'AVAILABLE', stop: 436.1, targets: [576.65, 627.9, 681.15], trailing_stop: 593.35, current_stop: 593.35},
  level_sources: {in_force: {stop: 593.35, source: 'MIA_RULE', label: 'the rule stop'},
    mia: {source: 'MIA_RULE', status: 'AVAILABLE', stop: 593.35, initial_stop: 436.1, trailed: true, targets: [576.65, 627.9, 681.15]}},
  level_hits: {targets_hit: 2, targets: [{n: 1, at: EVENTS[2].at, level: 576.65, traded: 585.05}, {n: 2, at: EVENTS[4].at, level: 627.9, traded: 629.05}],
    stop: {type: 'TRAILING_STOP_HIT', at: EVENTS[6].at, level: 593.35, traded: 587.3}},
  underlying_at: {name: 'NIFTY', label: 'model estimate', basis: 'fixture', levels: [
    {premium: 681.15, underlying: 23811.8}, {premium: 627.9, underlying: 23733.2}, {premium: 621.75, underlying: 23724.1},
    {premium: 593.35, underlying: 23682.0}, {premium: 576.65, underlying: 23657.6}, {premium: 519.6, underlying: 23570.0},
    {premium: 436.1, underlying: 23430.0}]},
};

describe('owner 5 Nov: one set of levels on the trade file', () => {
  it('the trail moves are the stops moved to, never the peaks', () => {
    expect(stopMoves(LEG).map(m => m.to)).toEqual([499.8, 547.35, 593.35]);            // old: 562.45, 610, 656
  });

  it('the events list says the level: the stop trailed to (peak), the target reached (traded)', async () => {
    const {eventLine} = await import('../components/personal/TradeFile.jsx');
    expect(eventLine(EVENTS[5])).toBe('Stop trailed to ₹593.35 (peak ₹656.00)');           // old: "Trail moved · 656.00"
    expect(eventLine(EVENTS[2])).toMatch(/ · 576\.65 \(traded 585\.05\)$/);                 // old: " · 585.05"
  });

  it('a target hit names the target it was against (its level), not what traded', () => {
    const onlyT1 = {...LEG, events: EVENTS.slice(0, 3), broker_gtt: {status: 'AVAILABLE', triggers: [{label: 'TARGET_TRIGGER', trigger: 600, covers_position: true}]}};
    expect(latestAdvisory(onlyT1, NOW).word).toBe("Target 1 576.65 hit Wed 09:17; today's Target 1 600.00");   // old: 585.05
  });

  it('reached targets and the hit stop are marked with their time; each level has its NIFTY level', () => {
    const rows = Object.fromEntries(priceLadder(LEG, {open: true, now: NOW}).map(r => [r.key, r]));
    expect(rows.t1.hit).toBe('hit Wed 09:17 (traded 585.05)');
    expect(rows.t2.hit).toBe('hit Wed 09:22 (traded 629.05)');
    expect(rows.t3.hit).toBeUndefined();
    expect(rows.stop.hit).toBe('hit Wed 10:17 (traded 587.30)');
    expect(rows.t1.note).toMatch(/^reached · hit Wed 09:17/);
    expect([rows.t1.underlyingAt, rows.stop.underlyingAt, rows.stop0.underlyingAt]).toEqual([23657.6, 23682.0, 23430.0]);
  });

  it('the Targets & stop card shows the NIFTY column, the hit marks, the next target and gross money', async () => {
    const {tradeCards} = await import('../components/personal/TradeFile.jsx');
    const card = tradeCards({id: LEG.id, kind: 'open', p: LEG}, {now: NOW, config: {}, strip: {}}).find(c => c.id === 'targets');
    const html = renderToStaticMarkup(card.body);
    expect(html).toContain('NIFTY at');
    expect(html).toMatch(/23,?657\.60/);
    expect(html).toContain('hit Wed 09:17 (traded 585.05)');
    expect(html).toContain('next target ₹681.15');                                    // old: first target ₹576.65
    expect(html).toContain('Position · before charges');
  });
});
