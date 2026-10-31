// T-1474 slice 1: the one urgency scale (lib/urgency.js), the page order config (core/config/ui/order.json) and the
// layout phase from the session answer (lib/poll-cadence.js layoutPhase). Fails on the old code: none of them existed
// (Trades ranked by its own TIER_RANK copy; the phone alert bar was critBg at 0 alerts).
import {describe, expect, it} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import {URGENCY, URGENCY_WORDS, byUrgency, orderSections, pageOrder, topUrgency, urgencyOf} from '../lib/urgency.js';
import {layoutPhase} from '../lib/poll-cadence.js';
import ORDER from '../../config/ui/order.json';

describe('T-1474 one urgency scale', () => {
  it('maps the tiers the pages already set onto act / watch / info, quiet by default', () => {
    expect(URGENCY).toEqual(['act', 'watch', 'info']);
    expect(['critical', 'crit'].map(urgencyOf)).toEqual(['act', 'act']);
    expect(['action', 'act', 'decide', 'watch'].map(urgencyOf)).toEqual(['watch', 'watch', 'watch', 'watch']);
    expect(['info', 'ok', '', undefined, 'nonsense'].map(urgencyOf)).toEqual(['info', 'info', 'info', 'info', 'info']);
    expect(URGENCY_WORDS).toEqual({act: 'Act now', watch: 'Watch', info: ''});
    expect(topUrgency(['info', 'watch'])).toBe('watch');
    expect(topUrgency([])).toBe('info');
  });

  it('orders act, watch, info and keeps the incoming order within a level', () => {
    const rows = [{id: 'a', l: 'info'}, {id: 'b', l: 'watch'}, {id: 'c', l: 'act'}, {id: 'd', l: 'watch'}, {id: 'e', l: 'act'}];
    expect(byUrgency(rows, r => r.l).map(r => r.id)).toEqual(['c', 'e', 'b', 'd', 'a']);
  });

  it('reads the section order per phase from order.json; an act section moves first; unknown phase = session', () => {
    expect(pageOrder('trades', 'closed')).toEqual(ORDER.trades.closed);
    expect(pageOrder('trades', 'nonsense')).toEqual(ORDER.trades.session);
    expect(pageOrder('nopage', 'session')).toEqual([]);
    // a page with no own-trades list (T-2196 pins those first: t2196-own-trades-first.test.js)
    const closed = ORDER.dashboard.closed, last = closed[closed.length - 1];
    expect(orderSections('dashboard', 'closed', id => (id === last ? 'act' : 'info'))).toEqual([last, ...closed.slice(0, -1)]);
  });

  it('orders the full urgency scale first and then follows the phase order', () => {
    const ids = pageOrder('dashboard', 'session');
    expect(orderSections('dashboard', 'session', id => id === ids[2] ? 'act' : id === ids[1] ? 'watch' : 'info'))
      .toEqual([ids[2], ids[1], ids[0], ...ids.slice(3)]);
  });

  // T-2507 (design 8.2): Ideas on the Desk, the one phase card, the NIFTY plan, the index cards, Events, Sectors, Moves, heatmap
  it('defines every Dashboard card once for each market phase', () => {
    const expected = ['desk', 'phase', 'niftyplan', 'n50', 'bank', 'events', 'sectors', 'moves', 'heat'];
    for (const phase of ['preopen', 'session', 'closed']) {
      const order = pageOrder('dashboard', phase);
      expect([...order].sort()).toEqual([...expected].sort());
      expect(new Set(order).size).toBe(order.length);
    }
  });

  it('the layout phase comes from the session answer only', () => {
    expect(layoutPhase({mode: 'PRE_OPEN'})).toBe('preopen');
    expect(['LIVE', 'CLOSING'].map(mode => layoutPhase({mode}))).toEqual(['session', 'session']);
    expect(['CLOSED', 'HOLIDAY'].map(mode => layoutPhase({mode}))).toEqual(['closed', 'closed']);
    expect(layoutPhase(null)).toBe('session');                      // not read yet: never a guessed closed market
  });

  // T-2116: the phone alert bar is retired (the header's alert icon opens the rail on every width)
  it('the urgency colours are one global mapping', () => {
    const css = fs.readFileSync(path.join(__dirname, '..', 'app', 'globals.css'), 'utf8');
    for (const l of URGENCY) expect(css).toMatch(new RegExp(`\\[data-urgency='${l}'\\] \\{ --u:`));
  });
});
