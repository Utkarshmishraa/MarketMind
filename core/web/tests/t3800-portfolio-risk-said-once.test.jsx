// T-3800 (owner 17 Nov 2026: "no repeated rows"; live 21 Nov, one INDHOTEL leg): the Portfolio risk card said the margin
// twice (a Watch/Info line and the margin figures), the legs behind the worst case twice (the line and "Worst case comes
// from"), the one underlying's worst case twice (the headline and "of each underlying alone") and, for a book of one
// underlying, its 1 % move and session figures twice (the line and the table row) beside "Largest exposure: 100 %".
// Old behaviour: each of those appeared twice. Fixed answer, no network, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {PortfolioRiskBody, coveredLines, faceLines} from '../components/trades/PortfolioRisk';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const count = (s, re) => (s.match(re) || []).length;

const ONE = {
  label: 'Portfolio risk: MODELLED', measures: {},
  accounts: [{id: 'second', letter: 'b', label: 'Account B (main)'}],
  lines: [
    {rank: 'watch', text: 'Worst modelled change −₹23,304.37 (every underlying -3 %, IV -5 pts)'},
    {rank: 'watch', text: 'Worst case driven most by INDHOTEL Dec 950 Call (−₹23,304.37 of −₹23,304.37)'},
    {rank: 'info', text: 'One session of time: −₹394.42; a 1 % move together: +₹6,339.36'},
    {rank: 'info', text: 'Largest exposure: INDHOTEL 100 % of the book\'s 1 % move'},
    {rank: 'info', text: 'Margin now ₹33,000.00; after the worst move about ₹56,304.37 needed (margin now plus its loss; the new margin itself is not modelled)'},
  ],
  greeks: {by_underlying: [{underlying: 'INDHOTEL', legs: ['INDHOTEL DEC 950 CE'], delta_rupees_1pct: 6339.36, theta_session: -394.42, vega: 2179}]},
  moves: [{move_pct: -3, basis: 'every underlying', change: -15457, iv: [{iv_shift_points: -5, change: -23304.37}, {iv_shift_points: 5, change: -6480}]}],
  stress: {worst: {change: -23304.37, what: 'every underlying -3 %, IV -5 pts'},
    per_underlying: [{underlying: 'INDHOTEL', change: -23304.37, move_pct: -3, iv_shift_points: -5}]},
  drivers: [{name: 'INDHOTEL DEC 950 CE', change: -23304.37}],
  margin: {second: {state: 'ok', margin: 33000, account: {label: 'Account B (main)'}}},
  margin_after: {now: 33000, funds_needed: 56304.37},
};

describe('Portfolio risk: every figure once', () => {
  it('a book of one underlying: margin, worst case, its source leg and its 1 % move are each said once', () => {
    const words = text(render(<PortfolioRiskBody data={ONE} />));
    expect(count(words, /33,000/g)).toBe(1);                   // the margin figures; the line is gone
    expect(count(words, /56,304/g)).toBe(1);
    expect(count(words, /23,304/g)).toBe(3);                   // the headline, the matrix cell it comes from, the leg behind it: never also "alone" and the line
    expect(words).not.toMatch(/Worst case driven most by/);
    expect(words).toMatch(/Worst case comes from: INDHOTEL/);
    expect(words).not.toMatch(/Worst case of each underlying alone/);
    expect(count(words, /6,339/g)).toBe(1);                    // the table row, not also the line
    expect(words).not.toMatch(/Largest exposure/);
    expect(words).toMatch(/Worst modelled change/);
  });
  it('a book of two underlyings keeps the book totals, the per-underlying worst cases and the largest exposure', () => {
    const two = {...ONE,
      greeks: {by_underlying: [...ONE.greeks.by_underlying, {underlying: 'TECHM', legs: ['TECHM DEC 1500 CE'], delta_rupees_1pct: 900, theta_session: -50, vega: 300}]},
      stress: {worst: {change: -25000, what: 'every underlying -3 %, IV -5 pts'},
        per_underlying: [{underlying: 'INDHOTEL', change: -23304.37, move_pct: -3, iv_shift_points: -5}, {underlying: 'TECHM', change: -1700, move_pct: -3, iv_shift_points: -5}]}};
    const words = text(render(<PortfolioRiskBody data={two} />));
    expect(words).toMatch(/Worst case of each underlying alone: INDHOTEL .*; TECHM/);
    expect(words).toMatch(/One session of time: −₹394\.42; a 1 % move together/);
    expect(words).toMatch(/Largest exposure: INDHOTEL 100 %/);
  });
  it('a line is kept when its block is not shown (no margin read, no losing leg)', () => {
    const covered = coveredLines({margins: [], after: null, losing: [], unders: [1, 2]});
    expect(covered).toEqual([]);
    const {face} = faceLines(ONE.lines, new Set(), [], covered);
    expect(face).toHaveLength(5);
  });
});
