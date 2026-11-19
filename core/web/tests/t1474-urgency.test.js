// T-1474 slice 1: the one urgency scale (lib/urgency.ts), the page order config (core/config/ui/order.json) and the
// layout phase from the session answer (lib/poll-cadence.ts layoutPhase). Fails on the old code: none of them existed
// (Trades ranked by its own TIER_RANK copy; the phone alert bar was critBg at 0 alerts).
import {describe, expect, it} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import {byUrgency, orderSections, orderedSections, pageOrder, topUrgency, urgencyOf} from '../lib/urgency';
import {URGENCY, URGENCY_WORDS} from '../lib/ui-core/urgency-words';
import {layoutPhase} from '../lib/poll-cadence';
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

  // T-2507 (design 8.2): Trade ideas, the one phase card, the index cards, Events, Sectors, Moves, heatmap
  it('defines every Dashboard card once for each market phase', () => {
    const expected = ['desk', 'now', 'changes', 'brief', 'phase', 'n50', 'bank', 'every-index', 'events', 'sectors', 'moves', 'heat'];   // T-3755 / T-3750: the owner's What changed and brief cards follow the Now card
    for (const phase of ['preopen', 'session', 'closed']) {
      const order = pageOrder('dashboard', phase);
      // UI WP-2 (spec H14): off-market the watchlist and how it did are placed too, after the evening recap
      const extra = phase === 'closed' ? ['watchlist', 'watchlist-results'] : [];
      expect([...order].sort()).toEqual([...expected, ...extra].sort());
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

  // T-2862 (live 5 Nov, Dashboard at 1366: Tomorrow's watchlist, a watch card the order config does not name, sat below
  // every info card). Old code: a section the config does not name went after all named ones whatever its urgency.
  it('a section the config does not name is ranked by its urgency too, after the named ones of that level', () => {
    const cards = [...pageOrder('dashboard', 'session').map(id => ({id, urgency: id === 'desk' ? 'act' : ['n50', 'bank', 'every-index', 'events'].includes(id) ? 'watch' : 'info'})),
      {id: 'watchlist', urgency: 'watch'}, {id: 'extra', urgency: 'info'}];
    const ids = orderedSections('dashboard', 'session', cards, c => c.urgency).map(c => c.id);
    expect(ids).toEqual(['desk', 'n50', 'bank', 'every-index', 'events', 'watchlist', 'now', 'changes', 'brief', 'sectors', 'moves', 'heat', 'phase', 'extra']);   // T-3759: the Now card is named in the order
    const levels = ids.map(id => cards.find(c => c.id === id).urgency);
    expect(levels).toEqual(byUrgency(levels, l => l));
  });

  // T-2875: the urgency word is coloured by the one urgency tokens (the card grid's words: t2555-card-grid-first-paint)
  it('the urgency word on a card reads the shared urgency colour', () => {
    const ui = fs.readFileSync(path.join(__dirname, '..', 'lib', 'ui-core', 'ui.css'), 'utf8');
    expect(ui).toMatch(/\.ui-urgency \{[^}]*color: var\(--u[,)]/);
  });
});
