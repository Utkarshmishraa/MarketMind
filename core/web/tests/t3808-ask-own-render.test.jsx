// @vitest-environment node
// T-3808 the Ask panel's card for a question about your own trades, rendered: one block per open position (the Trades
// page's figures and state word), no 'not available' rows, and a clarifying question whose buttons ask the same
// question again about the one chosen. Old code: the panel drew a share's rows for every card (SBIN, live 17 Nov) and had
// no clarifying question. SIMULATED data; no fetch.
import {Children, isValidElement} from 'react';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {Answer, OwnFacts} from '@/components/ask/AskMarketMind';

const POSITIONS = {available: true, source: 'Trades service: your open positions', as_of: '2026-11-17T04:12:05+00:00', rows: [
  {name: 'NIFTY 17th w NOV 25200 CE', symbol: 'NIFTY26N1725200CE', entry: 100.81, now: {price: 150.2, at: '2026-11-17T04:12:00+00:00', word: 'live'},
    stop: 125.25, target: 168.6, word: 'hold', risk: {text: 'Stop keeps ₹1,620'},
    targets: [{n: 1, price: 145.3, hit_at: '2026-11-17T04:01:00+00:00'}, {n: 3, price: 191.9}]},
  {name: 'PAGEIND NOV 32000 CE', symbol: 'PAGEIND26NOV32000CE', entry: 302.4, now: {price: 185, word: 'live'},
    stop: 189.6, target: 588.15, word: 'stop hit', risk: {text: '₹1,773 to stop'}, targets: [{n: 1, price: 588.15}]},
]};
const turn = (facts) => ({question: 'tell me about target and sl', factsState: 'ready', facts});

/** Every button of a rendered element tree (OwnFacts has no hooks, so its tree can be walked directly). */
function buttons(node, out = []) {
  if (!isValidElement(node)) return out;
  if (node.type === 'button') out.push(node);
  Children.forEach(node.props.children, (c) => buttons(c, out));
  return out;
}

describe('T-3808 Ask: your own trades, rendered', () => {
  it('draws one block per open position with its figures and state, and nothing unrelated', () => {
    const html = renderToStaticMarkup(<OwnFacts turn={turn({subject: 'own', items: {positions: POSITIONS}})} onChoose={() => {}} />);
    expect(html.match(/data-testid="ask-position"/g)).toHaveLength(2);
    expect(html).toContain('NIFTY 17 Nov 25200 Call');
    expect(html).toContain('PAGEIND Nov 32000 Call');
    for (const text of ['100.81', '150.20', '125.25', '168.60', 'T1 145.30 reached', 'T3 191.90', 'Stop keeps ₹1,620', '₹1,773 to stop', '189.60', '588.15'])
      expect(html).toContain(text);
    expect(html).toContain('data-word="stop hit"');
    expect(html).not.toMatch(/not available|Ban list|Newest stories|Backtest|ask-clarify/);
  });

  it('asks one clarifying question; each choice asks the same question about that one', () => {
    const facts = {subject: 'own', items: {}, clarify: {question: 'Which one do you mean?', choices: [
      {label: 'NIFTY 17th w NOV 25200 CE', symbol: 'NIFTY26N1725200CE', kind: 'position'},
      {label: 'TATASTEEL NOV 160 CE', symbol: 'TATASTEEL26NOV160CE', kind: 'idea'}]}};
    const asked = [];
    const tree = OwnFacts({turn: turn(facts), onChoose: (q, s) => asked.push([q, s]), busy: false});
    const html = renderToStaticMarkup(tree);
    expect(html).toContain('data-testid="ask-clarify"');
    expect(html).toContain('Which one do you mean?');
    const pick = buttons(tree);
    expect(pick.map((b) => b.props.children)).toEqual(['NIFTY 17 Nov 25200 Call', 'TATASTEEL Nov 160 Call']);
    pick[1].props.onClick();
    expect(asked).toEqual([['tell me about target and sl', 'TATASTEEL26NOV160CE']]);
    expect(buttons(OwnFacts({turn: turn(facts), onChoose: () => {}, busy: true})).every((b) => b.props.disabled)).toBe(true);
  });

  it('with nothing open asks which share, index or contract, with no buttons', () => {
    const html = renderToStaticMarkup(<OwnFacts turn={turn({subject: 'own', items: {}, clarify: {
      question: 'You have no open trade and no live idea right now. Which share, index or contract do you mean?', choices: []}})} onChoose={() => {}} />);
    expect(html).toContain('You have no open trade and no live idea right now.');
    expect(html).not.toContain('<button');
  });
});

describe('T-4297 a failed AI explanation is one short line, not a second copy of the facts', () => {
  const base = {facts: {subject: 'own', items: {positions: POSITIONS}}, sentences: ['NIFTY (now 150.20): stop 125.25.'], citations: [], sources: [], answerState: 'done'};
  it('code-written sentences about your own trades are not repeated', () => {
    const html = renderToStaticMarkup(<Answer turn={{...base, provider: {name: 'marketmind', location: 'code', label: "AI answer did not pass MarketMind's checks: facts only"}}} />);
    expect(html).toContain('data-testid="ask-facts-only"');
    expect(html).not.toContain('NIFTY (now 150.20)');
  });
  it('an AI answer keeps its sentences', () => {
    const html = renderToStaticMarkup(<Answer turn={{...base, provider: {name: 'local', location: 'local', label: 'Local AI'}}} />);
    expect(html).toContain('NIFTY (now 150.20)');
    expect(html).not.toContain('ask-facts-only');
  });
});
