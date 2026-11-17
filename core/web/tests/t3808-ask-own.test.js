// T-3808 Ask about your own trades (owner 17 Nov 2026: "tell me about target and sl" showed an SBIN card). The panel
// shows one block per open position (the Trades page's figures in its own words) and per live idea, the one line of
// what could not be answered, and a clarifying question whose choices ask again. Old code: every card was a share's
// rows (price, levels, trend, ... each 'not available'); 'SL' read as a symbol. SIMULATED data; no fetch.
import {describe, expect, it} from 'vitest';
import {ownCard, isOwn, ladderText} from '@/components/ask/ask-own';
import {askReducer, initialAsk, streamAction, symbolFromQuestion} from '@/lib/ask-marketmind';

const NOW = Date.parse('2026-11-17T04:15:00Z');   // Tue 17 Nov, 09:45 IST
const OWN = {subject: 'own', symbol: null, items: {
  positions: {available: true, source: 'Trades service: your open positions (the Trades page\'s figures)', as_of: '2026-11-17T04:12:05+00:00', rows: [
    {name: 'NIFTY 17th w NOV 25200 CE', symbol: 'NIFTY26N1725200CE', entry: 100.81, now: {price: 150.2, at: '2026-11-17T04:12:00+00:00', word: 'live'},
      stop: 125.25, target: 168.6, word: 'hold', risk: {state: 'keeps', text: 'Stop keeps ₹1,620'},
      targets: [{n: 1, price: 145.3, hit_at: '2026-11-17T04:01:00+00:00'}, {n: 2, price: 168.6, hit_at: null}, {n: 3, price: 191.9, hit_at: null}]},
    {name: 'PAGEIND NOV 32000 CE', symbol: 'PAGEIND26NOV32000CE', entry: 302.4, now: {price: 185, at: '2026-11-17T04:11:30+00:00', word: 'live'},
      stop: 189.6, target: 588.15, word: 'stop hit', risk: {state: 'at_risk', text: '₹1,773 to stop'}, targets: [{n: 1, price: 588.15}]},
  ]},
  live_ideas: {available: true, source: 'MarketMind ideas', rows: [
    {idea_id: 'sim-1', name: 'TATASTEEL NOV 160 CE', status: 'ACTIVE', entry: 4.1, stop: 3.2, targets: [5, 5.8], updated_at: '2026-11-17T09:40:00+05:30'}]},
}};

describe('Ask about your own trades', () => {
  it('shows one block per open position, as the Trades page says it', () => {
    expect(isOwn(OWN)).toBe(true);
    const {blocks, clarify, notAnswered} = ownCard(OWN, NOW);
    expect(blocks.map((b) => b.title)).toEqual(['NIFTY 17 Nov 25200 Call', 'PAGEIND Nov 32000 Call', 'TATASTEEL Nov 160 Call']);
    const nifty = Object.fromEntries(blocks[0].lines.map((l) => [l.label, [l.value, l.detail]]));
    expect(nifty).toEqual({
      Entry: ['100.81', null], Now: ['150.20', 'live · 09:42'], Stop: ['125.25', null], 'Next target': ['168.60', null],
      Targets: ['T1 145.30 reached 09:31 · T2 168.60 · T3 191.90', null], 'At the stop': ['Stop keeps ₹1,620', null], State: ['hold', null]});
    expect(blocks[0].source).toBe('Trades service: your open positions (the Trades page\'s figures) · read 09:42');
    expect(blocks[1].word).toBe('stop hit');
    expect(blocks[1].lines.find((l) => l.label === 'At the stop').value).toBe('₹1,773 to stop');
    expect(blocks[2].lines.map((l) => l.value)).toEqual(['4.10', '3.20', '5.00 · 5.80']);
    expect(clarify).toBeNull();
    expect(notAnswered).toBeNull();
    // no 'not available' rows for things the question did not ask about
    expect(JSON.stringify(blocks)).not.toMatch(/not available|Ban list|Newest stories|Backtest/);
  });

  it('says once what could not be answered and offers the clarifying question\'s choices', () => {
    const card = ownCard({subject: 'own', items: {}, clarify: {question: 'Which one do you mean?', choices: [
      {label: 'NIFTY 17th w NOV 25200 CE', symbol: 'NIFTY26N1725200CE', kind: 'position'}, {label: 'x', symbol: null}]}}, NOW);
    expect(card.blocks).toEqual([]);
    expect(card.clarify).toEqual({question: 'Which one do you mean?', choices: [{label: 'NIFTY 17 Nov 25200 Call', symbol: 'NIFTY26N1725200CE', kind: 'position'}]});
    expect(ownCard({subject: 'own', items: {}, not_answered: 'Your open positions could not be read (timeout).'}, NOW).notAnswered)
      .toBe('Your open positions could not be read (timeout).');
    expect(ladderText([], NOW)).toBe('');
  });

  it('a clarifying question ends the turn with no AI wait and no failure line', () => {
    let s = askReducer({...initialAsk, open: true}, {type: 'ask', question: 'tell me about target and sl'});
    s = askReducer(s, {type: 'streamFacts', facts: {subject: 'own', items: {}, clarify: {question: 'Which?', choices: []}}});
    s = askReducer(s, streamAction({type: 'done', available: true, clarify: true, provider: null}));
    expect(s.turns[0]).toMatchObject({answerState: 'ready', reason: null, sentences: []});
  });

  it('reads SL as stop-loss, never as a symbol', () => {
    expect(symbolFromQuestion('what is my SL and TGT?')).toBeNull();
    expect(symbolFromQuestion('SL of SBIN')).toBe('SBIN');
  });
});
