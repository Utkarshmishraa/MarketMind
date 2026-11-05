// Owner 5 Nov 2026 13:05 ("NIFTY NOV 24500 CE and one other: the target levels are not updated in real time, showing old
// targets already passed long back"): the Targets & stop card kept T1-T3 (all hit at 09:15) as the only targets at LTP
// 299.15, and NIFTY NOV 23450 CE named T3 681.15 as its next target at 1,128.70 a day after its trailing stop hit.
// Now the Tracker extends the plan (levels.extended, +1 R steps after the last target): the extended targets are the
// live ones, labelled, with the next one's distance; and a target passed after a recorded stop hit says so. Fixed clock,
// SIMULATED fixture of the two live legs' numbers; fails on the old code.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {extendedOf, latestAdvisory, ruleLevels} from '../components/personal/model.js';
import {priceLadder} from '../components/personal/plain.js';

const NOW = Date.parse('2026-11-05T13:30:00+05:30');
const AT_915 = '2026-11-05T03:45:00Z', AT_EXT = '2026-11-05T08:00:00Z';
const ev = (type, at, price, level, extra = {}) => ({type, at, price, traded: price, level, message: `${type} (fixture)`, retired: false, ...extra});
const TARGETS = [99.2, 118.45, 140.4, 164.9, 189.4, 213.9, 238.4, 262.9, 287.4, 311.9, 336.4, 360.9];
const HITS = TARGETS.slice(0, 9).map((t, i) => ({n: i + 1, at: i < 3 ? AT_915 : AT_EXT, level: t, traded: i < 3 ? 197.9 : 299.15}));
const EVENTS = [
  ...HITS.slice(0, 3).map(h => ev(`TARGET_${h.n}_HIT`, h.at, h.traded, h.level)),
  ev('TARGETS_EXTENDED', AT_EXT, 299.15, null, {summary: 'Targets extended 13:30 · T4–T9 164.90–287.40 already passed · T10 311.90 · T11 336.40 · T12 360.90'}),
  ...HITS.slice(3).map(h => ev(`TARGET_${h.n}_HIT`, h.at, h.traded, h.level)),
];
const LEG = {
  id: 'P-24500', tradingsymbol: 'NIFTY26NOV24500CE', display_name: 'NIFTY NOV 24500 CE', underlying: 'NIFTY', kind: 'OPTION',
  option_type: 'CE', exchange: 'NFO', product: 'NRML', side: 'BUY', quantity: 130, lot_size: 65, lots: 2, status: 'OPEN',
  expiry: '2026-11-24', anchor_entry: 79.75, avg_price: 159.85, ltp: 299.15, opened_at: '2026-11-04T05:00:00Z', events: EVENTS,
  levels: {status: 'AVAILABLE', stop: 55.25, targets: TARGETS, trailing_stop: 262.9, current_stop: 262.9,
    extended: {from_n: 4, anchor_target: 140.4, step_r: 1, r: 24.5, label: 'extended (+1 R steps after the last target)'}},
  level_sources: {in_force: {stop: 262.9, source: 'MIA_RULE', label: 'the rule stop'},
    mia: {source: 'MIA_RULE', status: 'AVAILABLE', stop: 262.9, initial_stop: 55.25, trailed: true, targets: TARGETS}},
  level_hits: {targets_hit: 9, targets: HITS, stop: null},
};

describe('owner 5 Nov 13:05: the plan extends after the last target', () => {
  it('the extension block says its start and the R basis kept after an add', () => {
    const ext = extendedOf(LEG);
    expect(ext.from).toBe(4);
    expect(ext.title).toMatch(/risk at its first entry/);
    expect(ext.title).toMatch(/adding to the position never changes it/);
    expect(extendedOf({levels: {}})).toBeNull();
  });

  it('the ladder lists the reached targets, the highest extended one reached and the live extended targets', () => {
    const rows = Object.fromEntries(priceLadder(LEG, {open: true, now: NOW}).map(r => [r.key, r]));
    expect(rows.t3.hit).toMatch(/^hit 09:15/);
    expect(rows.t9.hit).toMatch(/^hit 13:30/);
    expect(rows.t5).toBeUndefined();                                     // reached extended rungs below T9 folded
    expect(rows.t10.label).toBe('Target 10 · extended');                  // old: no T4 and beyond at all
    expect(rows.t10.hit).toBeUndefined();
    expect(rows.t12.price).toBe(360.9);
  });

  it('the levels table lists every target, the extended ones labelled', () => {
    const keys = ruleLevels(LEG).rows.filter(r => /^t\d+$/.test(r.key));
    expect(keys.map(r => r.label).slice(2, 4)).toEqual(['T3', 'T4 (extended)']);
    expect(keys).toHaveLength(12);
  });

  it('the card names the next extended target and its distance', async () => {
    const {tradeCards, eventLine} = await import('../components/personal/TradeFile.jsx');
    const card = tradeCards({id: LEG.id, kind: 'open', p: LEG}, {now: NOW, config: {}, strip: {}}).find(c => c.id === 'targets');
    const html = renderToStaticMarkup(card.body);
    expect(html).toContain('next target T10 ₹311.90 · extended (+1 R steps after the last target) · ₹12.75 away');
    expect(eventLine(EVENTS[3])).toBe('Targets extended 13:30 · T4–T9 164.90–287.40 already passed · T10 311.90 · T11 336.40 · T12 360.90');
    expect(latestAdvisory(LEG, NOW).word).toMatch(/^Target 9 hit/);       // old: TARGET_(\d) missed two-digit targets
  });

  it('a target passed after a recorded stop hit is no target to come', async () => {
    const stopHit = {type: 'TRAILING_STOP_HIT', at: '2026-11-04T04:47:27Z', level: 594.3, traded: 587.3};
    const leg = {...LEG, id: 'P-23450', tradingsymbol: 'NIFTY26NOV23450CE', anchor_entry: 519.6, avg_price: 519.6, quantity: 65, lots: 1,
      ltp: 1128.7, events: [ev('TARGET_1_HIT', '2026-11-04T03:47:17Z', 585.05, 576.65), ev('TARGET_2_HIT', '2026-11-04T03:52:29Z', 629.05, 627.9),
        ev('TRAILING_STOP_HIT', stopHit.at, 587.3, 594.3)],
      levels: {status: 'AVAILABLE', stop: 436.1, targets: [576.65, 627.9, 681.15], trailing_stop: 594.3, current_stop: 594.3},
      level_sources: {in_force: {stop: 594.3, source: 'MIA_RULE', label: 'the rule stop'},
        mia: {source: 'MIA_RULE', status: 'AVAILABLE', stop: 594.3, initial_stop: 436.1, trailed: true, targets: [576.65, 627.9, 681.15]}},
      level_hits: {targets_hit: 2, targets: [{n: 1, at: '2026-11-04T03:47:17Z', level: 576.65, traded: 585.05}, {n: 2, at: '2026-11-04T03:52:29Z', level: 627.9, traded: 629.05}], stop: stopHit}};
    const rows = Object.fromEntries(priceLadder(leg, {open: true, now: NOW}).map(r => [r.key, r]));
    expect(rows.t3.hit).toBe('passed after the stop hit');               // old: "if reached"
    const {tradeCards} = await import('../components/personal/TradeFile.jsx');
    const html = renderToStaticMarkup(tradeCards({id: leg.id, kind: 'open', p: leg}, {now: NOW, config: {}, strip: {}}).find(c => c.id === 'targets').body);
    expect(html).toContain('T3 ₹681.15 passed after the stop was hit');   // old: "next target ₹681.15"
    expect(html).not.toContain('next target ₹681.15');
  });
});
