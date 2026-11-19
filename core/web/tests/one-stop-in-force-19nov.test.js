// Owner 19 Nov 2026 (BANKNIFTY DEC 62400 CE: the card said 1,167.30, Ask 1,359.30): the rail's "Entry · Stop" line and every
// reader of lib/position-levels.js levelsOfItem read the ONE stop of an idea, the stop in force now (the server's stop_pair,
// core/ideas/ideas/level_check.py), and say where it started once. Without a pair the event's own stop is read, as before.
// SIMULATED rows.
import {describe, expect, it} from 'vitest';
import {ideaLevelsLine} from '../components/alerts-global/alert-box.js';
import {levelsOfItem} from '../lib/position-levels.js';

const ROW = {event_id: 'q1', status: 'PENDING_APPROVAL', category: 'OPTION_IDEA',
  payload: {event_type: 'NEW_IDEA', side: 'BUY', underlying: 'BANKNIFTY', price: 1414.95, detail: {stop: 1167.3}},
  risk_1_lot: {text: 'Risk 1 lot: ₹7,400 (to the stop, with charges)'}};
const TRAILED = {...ROW, stop_pair: {stop_now: 1359.3, stop_initial: 1167.3, stop_trailed: true, note: 'trailed up from 1,167.30 at 10:17'}};

describe('one stop in force on the rail card', () => {
  it('reads the stop in force now, not the stop at entry the event carries', () => {
    expect(levelsOfItem(TRAILED).stop).toBe(1359.3);
    expect(ideaLevelsLine(TRAILED)).toBe('Entry 1,414.95 · Stop 1,359.30 (trailed up from 1,167.30 at 10:17) · Risk 1 lot: ₹7,400 (to the stop, with charges)');
  });
  it('an idea that never trailed shows only its stop; a card without a pair keeps its event stop', () => {
    const never = {...ROW, stop_pair: {stop_now: 1167.3, stop_initial: 1167.3, stop_trailed: false, note: ''}};
    expect(ideaLevelsLine(never)).toBe('Entry 1,414.95 · Stop 1,167.30 · Risk 1 lot: ₹7,400 (to the stop, with charges)');
    expect(levelsOfItem(ROW).stop).toBe(1167.3);
  });
});
