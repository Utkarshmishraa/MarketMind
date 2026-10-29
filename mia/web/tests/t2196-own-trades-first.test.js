// T-2196 (owner 29 Oct 09:35: "My trades comes at the bottom — it should be on top of the list on all pages, specially
// on the Charts page"): the one rule (lib/urgency OWN_TRADES_FIRST / ownTradesFirst) puts the trader's own open trades
// first on every page that orders its list: the Desk, Trades and the Charts rail. Mocked data only.
import {describe, expect, it} from 'vitest';
import {OWN_TRADES_FIRST, orderSections, orderedSections, ownTradesFirst, pageOrder} from '../lib/urgency.js';
import {railModel} from '../components/chart/model.js';

describe('T-2196: My trades leads every list', () => {
  it('Desk: an act idea lane never moves ahead of My trades, in any phase', () => {
    for (const phase of ['preopen', 'session', 'closed']) {
      const order = orderSections('desk', phase, id => (id === 'decide' ? 'act' : 'info'));
      expect(order[0]).toBe('active');            // old code: 'decide' (the act lane moved first)
      expect(order[1]).toBe('decide');            // the urgency rule still ranks the rest
    }
    const lanes = [{id: 'decide', rows: [1]}, {id: 'active', rows: []}, {id: 'watch', rows: []}, {id: 'done', rows: []}];
    expect(orderedSections('desk', 'session', lanes, l => l.id === 'decide').map(l => l.id)).toEqual(['active', 'decide', 'watch', 'done']);
  });

  it('Trades: after the close the open positions stay above Closed today', () => {
    expect(pageOrder('trades', 'closed')[0]).toBe('closedToday');   // the phase order alone would put it first
    expect(orderSections('trades', 'closed', () => 'info')).toEqual(['open', 'carried', 'closedToday']);   // old code: closedToday first
    // a carried leg at its stop (act) still leads the open ones, inside the own-trades group
    expect(orderSections('trades', 'session', id => (id === 'carried' ? 'act' : 'info'))).toEqual(['carried', 'open', 'closedToday']);
  });

  it('Charts: the rail starts with My trades, above the indices and the other Desk lanes', () => {
    const desk = [{id: 'desk-decide', lane: 'decide', items: []}, {id: 'desk-active', lane: 'active', items: []}, {id: 'desk-done', lane: 'done', items: []}];
    expect(railModel({desk}).map(s => s.id)).toEqual(['desk-active', 'indices', 'desk-decide', 'desk-done']);   // old code: indices first
    expect(railModel({}).map(s => s.id)).toEqual(['indices']);
  });

  it('the rule is one table and a stable split', () => {
    expect(Object.keys(OWN_TRADES_FIRST).sort()).toEqual(['chart', 'desk', 'trades']);
    expect(ownTradesFirst('desk', ['watch', 'done', 'active'])).toEqual(['active', 'watch', 'done']);
    expect(ownTradesFirst('options', ['a', 'b'])).toEqual(['a', 'b']);   // a page with no own-trades list is unchanged
  });
});
