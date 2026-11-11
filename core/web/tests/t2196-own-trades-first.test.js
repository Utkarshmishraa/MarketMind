// T-2196 (owner 29 Oct 09:35: "My trades comes at the bottom — it should be on top of the list on all pages, specially
// on the Charts page"): the one rule (lib/urgency OWN_TRADES_FIRST / ownTradesFirst) puts the trader's own open trades
// first on every page that orders its list: Trades and the Charts rail. T-2507 B2: the Desk has no My trades lane (your
// trades live on Trades), so it has no own-trades section and its urgency order is the plain rule. Mocked data only.
import {describe, expect, it} from 'vitest';
import {OWN_TRADES_FIRST, orderSections, orderedSections, ownTradesFirst, pageOrder} from '../lib/urgency.js';
import {railSections} from '../components/chart/rail-model.js';

describe('T-2196: My trades leads every list', () => {
  it('Desk: no My trades lane any more; the act idea lane leads, in any phase', () => {
    for (const phase of ['preopen', 'session', 'closed']) {
      const order = orderSections('desk', phase, id => (id === 'decide' ? 'act' : 'info'));
      expect(order).not.toContain('active');      // old code: 'active' first, a lane the Desk no longer has
      expect(order[0]).toBe('decide');
    }
    const lanes = [{id: 'decide', rows: [1]}, {id: 'watch', rows: []}, {id: 'done', rows: []}];
    expect(orderedSections('desk', 'session', lanes, l => l.id === 'decide').map(l => l.id)).toEqual(['decide', 'watch', 'done']);
  });

  it('Trades: after the close the open positions stay above Closed today', () => {
    expect(pageOrder('trades', 'closed')[0]).toBe('closedToday');   // the phase order alone would put it first
    expect(orderSections('trades', 'closed', () => 'info')).toEqual(['open', 'closedToday']);   // old code: closedToday first
    // owner 5 Nov: one Open list (carried legs are a chip on the card, not a section); an act Closed today stays below it
    expect(orderSections('trades', 'session', id => (id === 'closedToday' ? 'act' : 'info'))).toEqual(['open', 'closedToday']);
  });

  it('Charts: the menu starts with My trades, then Manual watch and the evening lists (the indices are in the pick bar)', () => {
    expect(railSections({positions: []}).map(s => s.id)).toEqual(['my-trades', 'manual-watch', 'provisional-list', 'tonight-list', 'next-up', 'research-fired', 'closed-today']);
  });

  it('the rule is one table and a stable split', () => {
    expect(Object.keys(OWN_TRADES_FIRST).sort()).toEqual(['chart', 'trades']);
    expect(ownTradesFirst('trades', ['closedToday', 'open'])).toEqual(['open', 'closedToday']);
    expect(ownTradesFirst('desk', ['watch', 'done', 'decide'])).toEqual(['watch', 'done', 'decide']);   // no own-trades lane
    expect(ownTradesFirst('options', ['a', 'b'])).toEqual(['a', 'b']);   // a page with no own-trades list is unchanged
  });
});
