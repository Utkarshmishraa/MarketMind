// T-3771: the "What if" card on Trades > Today says the trades service's scenario read (core/trades/scenario.py) in plain
// words: it is labelled SIMULATED with what it leaves out, shows each position's worth now and then and the change, says
// why an underlying was not simulated (never 0), takes its field limits from the read, asks nothing until the button is
// pressed, and shows no internal code. Old behaviour: no such card on Today. Fixed answer, no network, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {ScenarioAnswer, ScenarioBody, scenarioQuery} from '../components/trades/ScenarioCard';

const CODE = /\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b|instrument=|contract=/;
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const LIMITS = {move_pct: [-20, 20], iv_points: [-30, 30], days: [0, 20]};
const ANSWER = {
  simulated: true, label: 'SIMULATED: what your open positions would be worth after the move, volatility change and days you choose; a model, not a forecast. Information only: nothing is ordered',
  pricer: 'Black-Scholes-Merton at each option\'s own implied volatility', ignores: ['every underlying moves by the same percent'],
  inputs: {move_pct: 2, iv_points: 5, days: 1, limits: LIMITS}, unreadable_legs: [],
  lines: [{rank: 'info', text: 'SIMULATED: if the underlyings move +2 %, your open positions change by +₹4,200'}],
  totals: {complete: false, change: null, unknown: ['RELIANCE: no price of the underlying is held']},
  underlyings: [
    {underlying: 'NIFTY', spot: 25000, spot_after: 25500, state: 'ok', reason: null, change: 4200,
      legs: [{name: 'NIFTY 25000 CE', value_now: 15000, value_after: 19200, change: 4200}]},
    {underlying: 'RELIANCE', spot: null, spot_after: null, state: 'unavailable', reason: 'no price of the underlying is held', change: null, legs: []},
  ],
};

describe('Trades > Today: What if', () => {
  it('says the simulation in plain words with its label and what it leaves out', () => {
    const words = text(render(<ScenarioAnswer data={ANSWER} />));
    expect(words).toMatch(/Simulated/);
    expect(words).toMatch(/a model, not a forecast/);
    expect(words).toMatch(/NIFTY 25000 CE/);
    expect(words).toMatch(/Worth now/);
    expect(words).toMatch(/Worth then/);
    expect(words).toMatch(/What this leaves out/);
    expect(words).toMatch(/every underlying moves by the same percent/);
    expect(words).not.toMatch(CODE);
    expect(words).not.toMatch(/you should|…/i);   // never advice, never a cut-off text
  });
  it('an underlying that could not be simulated says why and is not shown as a zero change', () => {
    const html = render(<ScenarioAnswer data={ANSWER} />);
    expect(html).toContain('data-testid="scenario-unavailable"');
    expect(text(html)).toMatch(/Not simulated: no price of the underlying is held/);
  });
  it('asks nothing before the button: the card says what to choose, and the fields take the read\'s limits', () => {
    const html = render(<ScenarioBody draft={{move: '0', iv: '0', days: '0'}} onDraft={() => {}} onShow={() => {}} limits={LIMITS} />);
    expect(html).toContain('data-testid="scenario-empty"');
    expect(html).not.toContain('scenario-answer');
    expect(html).toMatch(/min="-20"[^>]*max="20"/);
    expect(html).toMatch(/min="0"[^>]*max="20"/);
    expect(text(html)).toMatch(/Nothing is ordered/);
  });
  it('a failed read is one plain line, and the choices go to the read as move, iv and days', () => {
    const html = render(<ScenarioBody draft={{move: '1', iv: '0', days: '2'}} onDraft={() => {}} onShow={() => {}} error="no answer" />);
    expect(text(html)).toMatch(/Could not simulate: no answer/);
    expect(scenarioQuery({move: '-1.5', iv: '3', days: '2'})).toBe('move=-1.5&iv=3&days=2');
  });
});
