import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';

// T-1346 (live 29 Oct): the Tuning candidates card on the alert review said 'not built' although the nightly search runs.
// It now shows the server's stored result and tags it by status.
const require = createRequire(import.meta.url);
const REVIEW = require('../lib/desk-logic/desk-review.js');

const board = candidates => ({status: 'OK', sessions: ['2026-10-28'], tags: [], label: 'PAPER / SIMULATED', chains: 0,
  multiple_comparisons: 'm', note: 'n', candidates});
const card = d => REVIEW.flawsView(d).blocks[0].items.find(i => i.testid === 'flaw-candidates');

describe('Tuning candidates card (T-1346)', () => {
  it('nothing open: plain words from the server, never "not built"', () => {
    const c = card(board({status: 'NONE_OPEN', open: 0, note: 'No candidate has beaten the current rules on held-back days yet, so there is nothing to decide.'}));
    expect(c.tag).toEqual(['nothing to decide', 'mute']);
    expect(c.blocks[0].rows[0]).toMatchObject({label: 'Nightly search', value: 'Nothing to decide'});   // T-2532: a glance row
    expect(c.blocks[0].rows[0].sentence).toContain('nothing to decide');
    expect(JSON.stringify(c)).not.toMatch(/not built|phase 2/i);
  });
  it('an open candidate asks for a decision; a missing summary is not available', () => {
    expect(card(board({status: 'OPEN', open: 1, note: '1 candidate beat the current rules'})).tag).toEqual(['to decide', 'act']);
    const missing = card(board(undefined));
    expect(missing.tag).toEqual(['not available', 'warn']);
    expect(JSON.stringify(missing)).not.toMatch(/not built|phase 2/i);
  });
});
