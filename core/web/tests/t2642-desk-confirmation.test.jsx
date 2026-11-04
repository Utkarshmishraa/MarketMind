// T-2642 (owner mandate Part 4.1-4.2: no alert just because one indicator flashes; independent dimensions, no double
// counting): the Desk case shows the entry's confirmation block stored with the idea at signal time
// (payload.detail.confirmation, ideas/ideas/confirmation.py) in plain words: how many groups confirm, the entry trigger,
// one line per indicator group with its one verdict, what contradicts, and the missing / stale data. A card stored before
// the block existed shows none; a card whose check could not run says so. Fails on the old code: the case had no
// confirmation block. SIMULATED data, fixed clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {ConfirmationBlock} from '../components/desk/DeskCase.jsx';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');
const V = require('../lib/desk-logic/desk-view.js');
const {confirmationView} = require('../lib/desk-logic/confirmation-view.js');

const NOW = Date.parse('2026-10-05T04:40:00Z');   // 10:10 IST
const BLOCK = {
  version: 'confirmation/1', as_of: '2026-10-05T10:05:00+05:30', direction: 'bearish',
  entry_trigger: 'Entry trigger: activated at 24 on the 10:05 bar (staged breakdown)',
  groups: {
    price_structure: {label: 'Price structure', verdict: 'CONFIRMS', text: 'opening range: close below the opening-range low 1,201.10'},
    trend: {label: 'Trend', verdict: 'CONTRADICTS', text: 'EMA 20 / 50: close over EMA 20 over EMA 50; Supertrend: Supertrend up'},
    momentum: {label: 'Momentum', verdict: 'MIXED', text: 'RSI: RSI 51'},
    participation: {label: 'Participation', verdict: 'NO_DATA', text: 'VWAP: no traded volume (an index): no real VWAP'},
    execution: {label: 'Execution quality', verdict: 'STALE', text: 'quote age: the last live quote is 95 s old'},
  },
  confirms: ['Price structure'], contradicts: ['Trend'], mixed: ['Momentum'],
  missing: ['Participation: VWAP (no traded volume (an index): no real VWAP)'],
  stale: ['Execution quality: quote age (the last live quote is 95 s old)'],
  summary: '1 of 5 groups confirm (Price structure); contradicts: Trend; no data or stale: Participation, Execution quality',
  watch: 'Contradicted by trend now: EMA 20 / 50: close over EMA 20 over EMA 50; Supertrend: Supertrend up',
};
const card = (id, detail, over = {}) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO',
  event_at: '2026-10-05T04:35:00Z',
  payload: {symbol: 'SIM', event_type: 'ACTIVATED', side: 'BUY', price: 24, idea_id: id,
    contract: {tradingsymbol: `SIM26OCT1250${id}PE`, option_type: 'PE', lot_size: 100, underlying: 'SIM'}, detail: {stop: 18, targets: [30], ...detail}},
  risk_gate: {verdict: 'PASS', checks: []}, ...over});
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();

describe('T-2642 the confirmation block in words', () => {
  it('names each group once with its verdict, what contradicts and what is missing or stale', () => {
    const v = confirmationView(card('C1', {confirmation: BLOCK}));
    expect(v.summary).toBe(BLOCK.summary);
    expect(v.trigger).toBe('Entry trigger: activated at 24 on the 10:05 bar (staged breakdown)');
    expect(v.groups.map(g => [g.label, g.word, g.tone])).toEqual([
      ['Price structure', 'confirms', 'ok'], ['Trend', 'contradicts', 'crit'], ['Momentum', 'mixed', 'mute'],
      ['Participation', 'no data', 'mute'], ['Execution quality', 'stale', 'act']]);
    expect(v.contradictions).toEqual(['Trend: EMA 20 / 50: close over EMA 20 over EMA 50; Supertrend: Supertrend up']);
    expect(v.missing).toEqual(BLOCK.missing);
    expect(v.stale).toEqual(BLOCK.stale);
    expect(v.watch).toBe(BLOCK.watch);
  });

  it('a card stored before the block existed shows none; an unchecked card says so', () => {
    expect(confirmationView(card('C2', {}))).toBeNull();
    const v = confirmationView(card('C3', {confirmation: {unreadable: 'config/confirmation.yaml could not be read (OSError)',
      watch: 'Not ready: the trend check could not be done (config/confirmation.yaml could not be read (OSError))'}}));
    expect(v.summary).toBe('Not ready: the trend check could not be done (config/confirmation.yaml could not be read (OSError))');
    expect(v.groups).toEqual([]);
    expect(v.missing).toEqual(['the confirmation check (config/confirmation.yaml could not be read (OSError))']);
  });
});

describe('T-2642 the Desk case shows it', () => {
  const src = {session: {mode: 'LIVE', calendar_verified: true},
    monitor: {config: {}, active: [], waiting: [], alerts: [], queue: {items: [
      card('C1', {confirmation: BLOCK}, {desk_action: 'WATCH', not_actionable: 'Contradicted by trend now', watch_reason: BLOCK.watch}),
      card('C2', {})]}}};
  const desk = M.buildDesk(src, {now: NOW});
  const head = id => {
    const row = desk.rows.find(r => r.ideaId === id);
    const steps = M.caseSteps(row, src, {now: NOW});
    return V.caseHead(row, steps, V.ticketOf(row, steps, src, NOW), src, {now: NOW});
  };

  it('the case header carries the block of its entry, none for an older card', () => {
    expect(head('C1').confirmation.summary).toBe(BLOCK.summary);
    expect(head('C2').confirmation).toBeNull();
  });

  it('the rendered block reads in plain words', () => {
    const out = text(renderToStaticMarkup(<ConfirmationBlock c={head('C1').confirmation} />));
    expect(out).toContain(BLOCK.summary);
    expect(out).toContain('Entry trigger: activated at 24 on the 10:05 bar (staged breakdown)');
    expect(out).toContain('Trend: contradicts');
    expect(out).toContain('Against the card: Trend: EMA 20 / 50');
    expect(out).toContain('No data: Participation: VWAP');
    expect(out).toContain('Stale: Execution quality: quote age');
    expect(out).not.toMatch(/CONTRADICTS|NO_DATA|price_structure/);   // no internal codes on screen
  });
});
