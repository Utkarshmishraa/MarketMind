// T-2606: the alerts rail shows a new idea's "Entry · Stop · Risk 1 lot" line on every page. view=alerts (every tab but
// the Desk's) now carries the fields the line reads (core/ideas/tests/test_t2606_rail_levels.py), so the line drawn from
// the compact row is the line drawn from the Desk's full row. Before, the compact row gave '' (no line). SIMULATED rows.
import {describe, expect, it} from 'vitest';
import {alertBox, ideaLevelsLine} from '../components/alerts-global/alert-box.js';

const DESK_ROW = {event_id: 'q1', status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', desk_action: 'TAKE',
  payload: {event_type: 'ACTIVATED', side: 'BUY', underlying: 'NIFTY', price: 121.68, detail: {stop: 100, targets: [140], level_inputs: {}},
    contract: {tradingsymbol: 'NIFTY26N0324400CE', option_type: 'CE', underlying: 'NIFTY', lot_size: 75}},
  risk_1_lot: {text: 'Risk 1 lot: ₹1,626 (to the stop, with charges)', rupees: 1626}, liquidity: {verdict: 'OK', spread_pct: 1}};
// the same row as core/ideas read_views._alerts_queue_row keeps it
const ALERTS_ROW = {event_id: 'q1', status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', desk_action: 'TAKE',
  payload: {event_type: 'ACTIVATED', side: 'BUY', underlying: 'NIFTY', price: 121.68, detail: {stop: 100},
    contract: {tradingsymbol: 'NIFTY26N0324400CE', option_type: 'CE', underlying: 'NIFTY'}},
  risk_1_lot: {text: 'Risk 1 lot: ₹1,626 (to the stop, with charges)'}, liquidity: {verdict: 'OK'}};

describe('T-2606 the rail\'s new-idea levels line is the same on every page', () => {
  it('reads the same from the compact alerts row as from the Desk row', () => {
    const line = ideaLevelsLine(DESK_ROW);
    expect(line).toBe('Entry 121.68 · Stop 100.00 · Risk 1 lot: ₹1,626 (to the stop, with charges)');
    expect(ideaLevelsLine(ALERTS_ROW)).toBe(line);
  });
  it('the rail item carries it from either answer', () => {
    const now = Date.parse('2026-11-02T05:45:00Z');
    const alert = {event_id: 'q1', alert_key: 'k1', event_type: 'ACTIVATED', category: 'OPTION_IDEA', tier: 'action', event_at: '2026-11-02T05:44:00Z', idea_id: 'I1', tradingsymbol: 'NIFTY26N0324400CE'};
    const withId = row => ({...row, payload: {...row.payload, idea_id: 'I1'}});
    const levels = row => alertBox({monitor: {alerts: [alert], alerts_derived: [], active: [], queue: {items: [withId(row)]}}, now}).items[0].levels;
    expect(levels(ALERTS_ROW)).toBe(levels(DESK_ROW));
    expect(levels(ALERTS_ROW)).not.toBe('');
  });
});
