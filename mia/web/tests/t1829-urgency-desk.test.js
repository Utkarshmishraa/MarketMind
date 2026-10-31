// T-1829 (T-1474 Desk slice): the Desk's sections come from mia/config/ui/order.json `desk` per phase, a section holding
// an act row moves first, and a section the config does not name is kept after them (never lost). Fails on the old code:
// order.json had no desk entry and lib/urgency.js had no orderedSections.
import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';
import {orderedSections, pageOrder, topUrgency, urgencyOf} from '../lib/urgency.js';
import ORDER from '../../config/ui/order.json';
import position from './fixtures/t2085-oct27-position.json';

const M = createRequire(import.meta.url)('../lib/desk-logic/desk-model.js');
const NOW = Date.parse('2026-10-27T11:05:00+05:30');

const lanes = ids => ids.map(id => ({id, rows: []}));

describe('T-1829 Desk section order', () => {
  it('names every Desk section once in every phase', () => {
    for (const phase of ['preopen', 'session', 'closed']) {
      expect([...pageOrder('desk', phase)].sort()).toEqual(['active', 'decide', 'done', 'watch']);   // T-2111 lanes
    }
  });

  it('follows the phase order, moves an act section first after My trades and keeps an unnamed one', () => {
    const given = lanes(['active', 'decide', 'watch', 'done', 'newlane']);
    const quiet = orderedSections('desk', 'closed', given, () => false).map(l => l.id);
    expect(quiet).toEqual([...ORDER.desk.closed, 'newlane']);
    const last = ORDER.desk.session[ORDER.desk.session.length - 1];
    const act = orderedSections('desk', 'session', given, l => l.id === last).map(l => l.id);
    expect(act.slice(0, 2)).toEqual(['active', last]);   // T-2196: My trades stays first; the act lane leads the rest
    expect(act).toHaveLength(given.length);
  });

  // T-2507 B2 (lead, 31 Oct 2026): your open trades left the Desk for Trades. A stop on one is still CRITICAL in every
  // phase (the tab title counts it) and its focus opens the trade on Trades; no Desk row carries it.
  it('a stop alert on your open trade stays CRITICAL in every phase, with no Desk row, and opens the trade on Trades', () => {
    const openPosition = {...position, position_id: 'p3'};
    const deskFor = alerts => M.buildDesk({monitor: {view: 'desk', config: {}, active: [openPosition], alerts, waiting: [], queue: {}}, ideas: [], history: []}, {now: NOW});
    const quiet = deskFor([]);
    expect(quiet.rows).toEqual([]);
    expect(topUrgency(quiet.rows.map(row => urgencyOf(row.tier)))).toBe('info');
    for (const phase of ['preopen', 'session', 'closed']) {
      const desk = deskFor([{event_id: `stop-${phase}`, event_at: new Date(NOW).toISOString(), event_type: 'STOP_HIT', tier: 'critical', category: 'PERSONAL_TRADE', position_id: 'p3'}]);
      expect(desk.rows.some(row => row.kind === 'position')).toBe(false);
      expect(desk.critical).toHaveLength(1);
      expect(M.tradeFocusHref(M.focusTarget(desk, 'latest', () => false))).toBe('/personal-trades?trade=p3');
    }
  });
});
