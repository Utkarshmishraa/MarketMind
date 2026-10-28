// T-2155 (live 29 Oct 03:20, 776ac4f2, docs/reviews/2026-10-29-owner-requests-live-check.md "Also seen"): the Evening
// recap said "Biggest mover KPITTECH · 2.328 R" (the plan's raw value) while every other R had 2 decimals. One R text
// (lib/r-format.js rText) for every R on the app: 2 decimals, a true minus, "+" on a gain. The live recap shape
// (anonymised values). Fails on the old recap (it printed the raw 2.328 and total_r as sent). Pure, no clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {recapFacts} from '../components/dashboard/EveningRecap.jsx';

const require = createRequire(import.meta.url);
const {rText} = require('../lib/r-format.js');
const R = require('../lib/desk-logic/desk-rows.js');

describe('T-2155 one R formatter, 2 decimals', () => {
  it('the live recap: biggest mover and total R with 2 decimals', () => {
    const recap = {visible: true, ideas: 9, hits: 3, stops: 4, total_r: -1.4166, biggest_mover: {symbol: 'KPITTECH', r: 2.328}};
    const facts = recapFacts(recap);
    expect(facts.moverText).toBe('KPITTECH · +2.33 R');
    expect(facts.metrics.find(m => m.key === 'total_r').text).toBe('−1.42 R');
    expect(facts.metrics.find(m => m.key === 'ideas').text).toBe('9');
    expect(recapFacts({visible: true, reasons: {biggest_mover: 'no settled idea'}}).moverText).toBe('Not available (no settled idea)');
  });
  it('rText: signed, unsigned, no unit, unknown, never "−0.00"', () => {
    expect([rText(2.328), rText(-0.5), rText(0), rText(-0.001), rText('1.2')]).toEqual(['+2.33 R', '−0.50 R', '0.00 R', '0.00 R', '+1.20 R']);
    expect(rText(0.354, {signed: false})).toBe('0.35 R');
    expect(rText(1.005, {unit: false})).toBe(rText(1.005).replace(' R', ''));
    expect([rText(null), rText(undefined, {unknown: 'unknown'}), rText('x')]).toEqual(['R unknown', 'unknown', 'R unknown']);
  });
  it('the Desk row formatter is the same function', () => {
    expect(R.rText).toBe(rText);
  });
});
