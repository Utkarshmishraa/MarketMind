// T-2622 (P1, live 1 Nov): the carried leg NIFTY26N0323000CE (195 qty, opened Fri 30 Oct) showed "TARGET 1 HIT" on its
// Trades row and in its trade file because a TARGET_1_HIT event existed at all; Friday's later advice (trailing stop hit
// 14:45, plan exit reached 15:14) was ignored, and the row's Target 1 was today's 200 (broker GTT) beside a hit recorded
// against 155.1. Now the row and the trade file show the LATEST advice by rank (plan exit reached > trailing stop hit >
// target hit) with its day and time, and a target hit against another level says so. The stop in force (GTT 22) is what
// STOP REACHED reads, as before. This exact event sequence, fixed clocks Sun 1 Nov and Mon 2 Nov 09:20 IST. Fails on the
// old code: the chip read "TARGET 1 HIT".
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {latestAdvisory, rowChip, rowView} from '../components/personal/model.js';
import {istRecentTime} from '../lib/ist-format.js';

const ev = (type, iso, price, level) => ({type, at: iso, price, level, message: `${type} (fixture)`, retired: false});
// Friday 30 Oct 2026 in UTC (IST = UTC + 5:30): 14:13, 14:18, 14:32, 14:33, 14:45, 14:54, 15:14 IST
const EVENTS = [
  ev('PERSONAL_OPENED', '2026-10-30T08:43:10Z', 132.8),
  ev('TRAIL_MOVED', '2026-10-30T08:48:06Z', 144.5),
  ev('TARGET_1_HIT', '2026-10-30T09:02:27Z', 155.1, 155.1),
  ev('TRAIL_MOVED', '2026-10-30T09:03:15Z', 157.5),
  ev('TRAILING_STOP_HIT', '2026-10-30T09:15:05Z', 140.0),
  ev('PLAN_EXIT_NEAR', '2026-10-30T09:24:30Z', 134.45),
  ev('PLAN_EXIT_REACHED', '2026-10-30T09:44:31Z', 124.0),
];
const LEG = {
  id: 'P-T2622', tradingsymbol: 'NIFTY26N0323000CE', display_name: 'NIFTY 3rd w NOV 23000 CE', underlying: 'NIFTY', kind: 'OPTION',
  option_type: 'CE', exchange: 'NFO', product: 'NRML', side: 'BUY', quantity: 195, status: 'OPEN', expiry: '2026-11-03',
  avg_price: 132.0, ltp: 126.4, opened_at: '2026-10-30T08:43:10Z', events: EVENTS,
  levels: {status: 'AVAILABLE', stop: 108.9, targets: [155.1, 166.65, 185.8], trailing_stop: 140.15, current_stop: 140.15},
  risk_now: {stop: 22.0, stop_source: 'BROKER_GTT', risk_at_stop: 21503.28, r_multiple_now: -0.24},
  broker_gtt: {status: 'AVAILABLE', triggers: [{label: 'STOP_TRIGGER', trigger: 22, covers_position: true}, {label: 'TARGET_TRIGGER', trigger: 200, covers_position: true}]},
};
const SUN = Date.parse('2026-11-01T09:20:00+05:30');
const MON = Date.parse('2026-11-02T09:20:00+05:30');
const row = {id: LEG.id, kind: 'open', p: LEG};

describe('T-2622 the Trades row and trade file show the latest advice with its time', () => {
  for (const [day, now] of [['Sun 1 Nov', SUN], ['Mon 2 Nov', MON]]) {
    it(`${day} 09:20: plan exit reached with its day and time, never "TARGET 1 HIT"`, () => {
      const chip = rowChip(row, {now, config: {}});
      expect(chip.word).toBe('Plan exit reached · Fri 15:14');
      expect(chip.word).not.toMatch(/TARGET 1 HIT/i);
      expect(chip.why).toBe('planExitReached');
      expect(rowView(row, {now, config: {}}).chip.word).toBe('Plan exit reached · Fri 15:14');   // the Today list row
    });
  }

  it('ranks plan exit > trailing stop > target, the most recent within a rank wins', () => {
    const noPlan = {...LEG, events: EVENTS.filter(e => e.type !== 'PLAN_EXIT_REACHED')};
    expect(latestAdvisory(noPlan, SUN).word).toBe('Rule exit hit · Fri 14:45');
    const twoTrails = {...LEG, events: [...noPlan.events, ev('TRAILING_STOP_HIT', '2026-10-30T09:30:00Z', 139)]};
    expect(latestAdvisory(twoTrails, SUN).word).toBe('Rule exit hit · Fri 15:00');
  });

  it('a target hit recorded against another level than today\'s Target 1 says so', () => {
    const onlyTarget = {...LEG, events: EVENTS.filter(e => e.type === 'PERSONAL_OPENED' || e.type === 'TARGET_1_HIT')};
    expect(rowChip({...row, p: onlyTarget}, {now: SUN, config: {}}).word).toBe('Target 1 155.10 hit Fri 14:32; today\'s Target 1 200.00');
    const sameLevel = {...onlyTarget, broker_gtt: {status: 'AVAILABLE', triggers: []}};   // today's Target 1 = the rule's 155.1
    expect(rowChip({...row, p: sameLevel}, {now: SUN, config: {}}).word).toBe('Target 1 hit · Fri 14:32');
  });

  it('STOP REACHED still reads the stop in force (GTT 22), not MIA\'s trail', () => {
    expect(rowChip({...row, p: {...LEG, ltp: 21.5}}, {now: SUN, config: {}}).word).toBe('STOP REACHED');
  });

  it('the trade file\'s head shows the same chip (one rule)', async () => {
    const {TradeHead} = await import('../components/personal/TradeFile.jsx');
    const html = renderToStaticMarkup(<TradeHead row={row} ctx={{now: MON, config: {}}} />);
    expect(html).toContain('Plan exit reached · Fri 15:14');
    expect(html).not.toMatch(/TARGET 1 HIT/);
  });

  it('the shared IST rule: today a time, this week a weekday, older a date', () => {
    expect(istRecentTime('2026-11-01T03:50:00Z', SUN)).toBe('09:20');
    expect(istRecentTime('2026-10-30T09:44:31Z', SUN)).toBe('Fri 15:14');
    expect(istRecentTime('2026-10-20T09:44:31Z', SUN)).toBe('20 Oct 15:14');
  });
});
