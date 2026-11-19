// @vitest-environment node
// T-4211: a deploy starts no backtest rebuild (T-4209), so the served gate words no longer promise "the next rebuild".
// The gate's data-fault sentence (ideas/ideas/backtest_gate.py FAULT_TEXT) says the previous build's results stay in use,
// labelled, and are rebuilt by hand or at the next scheduled slot; the page turns it into the one short phrase.
// Fails on the old code: the new sentence was not mapped and reached the screen whole.
import {describe, expect, it} from 'vitest';
import {plainText} from '../lib/plain-words';

describe('T-4211 the stale backtest results in words', () => {
  it("the gate's sentence reads as the one phrase", () => {
    const served = 'the backtest results were built for an older code version (the previous build\'s results stay in use, labelled; they are rebuilt by hand or at the next scheduled slot)';
    expect(plainText(served)).toBe("the backtest results are from the previous build, before today's rule change");
  });
  it('no word promises a rebuild by the clock', () => {
    const out = plainText('Backtest: the backtest results were built for an older code version (the previous build\'s results stay in use, labelled; they are rebuilt by hand or at the next scheduled slot)');
    expect(out).not.toMatch(/15:45|tonight|until the (next )?rebuild/);
  });
});
