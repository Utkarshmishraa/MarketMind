import {describe, expect, it} from 'vitest';
import {caseRevealDelta} from '../lib/case-reveal.js';

// T-2419 (owner 30 Oct 16:35, reproduced live: a card picked at list scroll 5,000 px jumped the Desk to 384 px)
// T-3380: the sticky case column is measured by the browser spec t2086-page-scroll (a Desk row below the fold reveals
// its case); this keeps the rule that decides whether the page moves.
describe('T-2419 selecting a card never moves the list the trader is reading', () => {
  it('the page moves only when the case head is out of view', () => {
    const view = {top: 64, bottom: 998};
    expect(caseRevealDelta(view, {top: 80})).toBe(0);        // sticky case already in view: no jump
    expect(caseRevealDelta(view, {top: 1500})).toBe(1436);   // one-column width, case below the fold
    expect(caseRevealDelta(view, {top: -300})).toBe(-364);   // case above the view
    expect(caseRevealDelta(null, {top: 5})).toBe(0);
  });
});
