import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import position from './fixtures/t2085-oct27-position.json';
const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');
const now = Date.parse('2026-10-27T11:05:00+05:30');
const view = (event, over = {}) => {
  const alerts = event ? [{event_id: `event-${event}`, event_at: new Date(now).toISOString(), event_type: event,
    tier: event === 'STOP_HIT' ? 'critical' : 'action', category: 'PERSONAL_TRADE', position_id: position.position_id}] : [];
  const d = M.buildDesk({monitor: {view: 'desk', config: {}, active: [{...position, ...over}], alerts, waiting: [], queue: {}}, ideas: [], history: []}, {now});
  return M.rowView(d.rows.find(r => r.kind === 'position'), null, false);
};
describe('T-2085 position dots and figures use the Desk legend', () => {
  it('uses green for the session-reported +0.41 R shape and for T1', () => {
    expect(view().positionTone).toBe('ok');
    expect(view().metricTone).toBe('ok');
    expect(view('TARGET_1_HIT').positionTone).toBe('ok');
    expect(view('TARGET_1_HIT').chips.find(c => c.text === 'T1 HIT').tone).toBe('ok');
    expect(view(null, {r_multiple_now: null, verdict: {action: 'BOOK', tone: 'good', reason: 'TARGET_REACHED'}}).positionTone).toBe('ok');
  });
  it('uses orange near the stop and gives critical stop alerts precedence over profit', () => {
    expect(view('STOP_NEAR').positionTone).toBe('act');
    expect(view('STOP_HIT').positionTone).toBe('crit');
  });
  it('live check 29 Oct: a card through its stop is red and one at its near-stop distance mark is orange, without an alert', () => {
    const row = M.buildDesk({monitor: {view: 'desk', config: {}, active: [position], alerts: [], waiting: [], queue: {}}, ideas: [], history: []}, {now})
      .rows.find(r => r.kind === 'position');
    expect(M.rowView({...row, pastSl: true}, null, false).positionTone).toBe('crit');
    expect(M.rowView({...row, distPct: 0.3}, null, false).positionTone).toBe('act');
    expect(M.rowView({...row, distPct: 3}, null, false).positionTone).toBe(M.rowView(row, null, false).positionTone);
  });
  it('does not paint stale or unknown performance green', () => {
    expect(view(null, {quote_stale: true}).positionTone).toBe('');
    expect(view(null, {r_multiple_now: null}).positionTone).toBe('');
  });
});
