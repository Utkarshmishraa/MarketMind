// T-1829 (T-1474 Desk slice): the Desk's sections come from mia/config/ui/order.json `desk` per phase, a section holding
// an act row moves first, and a section the config does not name is kept after them (never lost). Fails on the old code:
// order.json had no desk entry and lib/urgency.js had no orderedSections.
import {describe, expect, it} from 'vitest';
import {orderedSections, pageOrder} from '../lib/urgency.js';
import ORDER from '../../config/ui/order.json';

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
});
