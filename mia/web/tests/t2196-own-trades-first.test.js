// T-2196 (owner 29 Oct 09:35: "My trades comes at the bottom — it should be on top of the list on all pages, specially
// on the Charts page"): the one rule (lib/urgency OWN_TRADES_FIRST / ownTradesFirst) puts the trader's own open trades
// first on every page that orders its list: Trades and the Charts rail. T-2507 B2: the Desk has no My trades lane (your
// trades live on Trades), so it has no own-trades section and its urgency order is the plain rule. Mocked data only.
import {describe, expect, it} from 'vitest';
import {OWN_TRADES_FIRST, orderSections, orderedSections, ownTradesFirst, pageOrder} from '../lib/urgency.js';
import {railModel} from '../components/chart/model.js';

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
    expect(orderSections('trades', 'closed', () => 'info')).toEqual(['open', 'carried', 'closedToday']);   // old code: closedToday first
    // a carried leg at its stop (act) still leads the open ones, inside the own-trades group
    expect(orderSections('trades', 'session', id => (id === 'carried' ? 'act' : 'info'))).toEqual(['carried', 'open', 'closedToday']);
  });

  it('Charts: the rail starts with My trades, above the other Desk lanes (T-2340: the indices are in the pick bar)', () => {
    const desk = [{id: 'desk-decide', lane: 'decide', items: []}, {id: 'desk-active', lane: 'active', items: []}, {id: 'desk-done', lane: 'done', items: []}];
    expect(railModel({desk}).map(s => s.id)).toEqual(['desk-active', 'desk-decide', 'desk-done']);
    expect(railModel({}).map(s => s.id)).toEqual([]);
  });

  it('the rule is one table and a stable split', () => {
    expect(Object.keys(OWN_TRADES_FIRST).sort()).toEqual(['chart', 'trades']);
    expect(ownTradesFirst('trades', ['closedToday', 'carried', 'open'])).toEqual(['carried', 'open', 'closedToday']);
    expect(ownTradesFirst('desk', ['watch', 'done', 'decide'])).toEqual(['watch', 'done', 'decide']);   // no own-trades lane
    expect(ownTradesFirst('options', ['a', 'b'])).toEqual(['a', 'b']);   // a page with no own-trades list is unchanged
  });
});
