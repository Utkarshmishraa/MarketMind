import {describe, expect, it} from 'vitest';
import CTX from '../lib/desk-logic/context-panel.js';

// T-2393 (live 30 Oct 09:39): the Desk Market context chips said 'Sup 22,800' / 'Res 23,000' while Charts said
// 'Put wall' / 'Call wall'; the wall study found walls hold no better than ordinary strikes.
describe('T-2393 market context wall chips use the wall words', () => {
  it('names the walls by open interest, never support / resistance', () => {
    const texts = CTX.chipTexts({symbol: 'NIFTY', spot: 23031.75, walls: {
      support: {strike: 22900, distance_pct: -0.57, oi: 120000}, resistance: {strike: 23000, distance_pct: -0.14, oi: 98000}}});
    expect(texts.support[0]).toMatch(/^Put wall 22,900 [−-]0\.57%$/);
    expect(texts.resistance[0]).toMatch(/^Call wall 23,000 /);
    expect(`${texts.support[0]} ${texts.resistance[0]}`).not.toMatch(/\b(Sup|Res|support|resistance)\b/i);
  });
});
