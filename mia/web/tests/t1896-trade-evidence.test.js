import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {urgencyOf} from '../lib/urgency.js';
import position from './fixtures/t2085-oct27-position.json';

const M = createRequire(import.meta.url)('../lib/desk-logic/desk-model.js');
const NOW = Date.parse('2026-10-27T11:05:00+05:30');

describe('T-1896 trade evidence is a quiet, readable position detail', () => {
  it('shows the evidence summary and reason while keeping the row informational', () => {
    const evidence = {state: 'SUPPORTED', reason: 'The entry direction matches your recorded alert.'};
    const desk = M.buildDesk({monitor: {view: 'desk', config: {}, active: [{...position, evidence}], alerts: [], waiting: [], queue: {}}, ideas: [], history: []}, {now: NOW});
    const row = desk.rows.find(item => item.kind === 'position');
    const view = M.rowView(row, null, false);

    expect(view.evidence).toEqual({word: 'Supported', reason: evidence.reason, title: 'Supported: The entry direction matches your recorded alert.'});
    expect(view.ariaLabel).toContain('Trade evidence: Supported. The entry direction matches your recorded alert.');
    expect(urgencyOf(row.tier)).toBe('info');
  });
});
