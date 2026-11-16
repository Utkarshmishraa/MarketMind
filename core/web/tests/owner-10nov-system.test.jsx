// Owner 10 Nov 2026 (System fixes): the collector card said "Unavailable" with a "Restart…" chip while the collector rested
// by design (the board's card.resting, the night rest's marker). It now says "Resting" with no restart action; a collector
// that should run and does not answer keeps its fault and its restart. Fails on the old code: the card ignored resting.
// The SIMULATED board fixture; no network.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {serviceCards} from '../components/system/system-screens';
import {serviceSectionCards} from '../components/system/ServiceCards';
import {BOARD_AI_ON} from './e2e/support/ops-board-fixture';

const NOW = Date.parse('2026-11-10T02:20:00Z');
const withCollector = over => ({...BOARD_AI_ON, cards: BOARD_AI_ON.cards.map(c => (c.id === 'collector' ? {...c, ...over} : c))});
const RESTS = {services: [{name: 'collector', available: true}], results: []};
const part = body => ({body, failed: false, reason: ''});
const chipOf = board => {
  const cards = serviceSectionCards({board: part(board), restarts: part(RESTS), collection: part(null), reliability: part(null), now: NOW});
  // spec row S4: one Services table card; the collector is a row, its restart offer in the row's drawer
  const c = cards.find(x => x.id === 'services');
  const row = c.rows.find(r => r.name === 'collector');
  return {card: row, html: `${row.state} ${row.panel ? 'Restart' : ''}`};
};

describe('the collector card while it rests', () => {
  it('says Resting, information, with no restart action', () => {
    const board = withCollector({health: 'UNAVAILABLE', resting: true, message: 'Resting until the morning start'});
    expect(serviceCards(board).find(c => c.id === 'svc-collector')).toMatchObject({health: 'RESTING', word: 'Resting'});
    const {card, html} = chipOf(board);
    expect(html).toContain('Resting');
    expect(html).not.toMatch(/Restart/);
    expect(card.tone).toBe('ok');
  });
  it('a collector that should run and does not answer keeps its fault and its restart', () => {
    const {html} = chipOf(withCollector({health: 'FAULT', resting: false}));
    expect(html).toContain('Error');
    expect(html).toMatch(/Restart/);
  });
});
