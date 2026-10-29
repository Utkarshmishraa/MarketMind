// T-2229 (live 29 Oct, Charts rail and Desk Watch only line): a held card's reason showed build hashes, "... (rebuilt after
// the close) (cache b7a6a1a128cc vs live 20a15a3c6553; previous build b7a6a1a128cc (as of 2026-10-28): n 407, ...)". The
// one plain-words map says it in words and the Desk's verdict line (the Desk card and the Charts rail alike) reads it.
// Fails on the old code (the hashes pass through plainText and deskVerdict unchanged). SIMULATED card, no clock involved.
import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';
import {plainText, screenTokens} from '../lib/ui-core/plain-words.js';

const require = createRequire(import.meta.url);
const R = require('../lib/desk-logic/desk-rows.js');
const LIVE = 'Backtest held it: no backtest figure: the backtest results were built for an older code version (rebuilt after the close) '
  + '(cache b7a6a1a128cc vs live 20a15a3c6553; previous build b7a6a1a128cc (as of 2026-10-28): n 407, expectancy after costs 317 rupees per lot '
  + '(stressed 115), T1 59% vs break-even 63%; not yet rebuilt for the running code, so this figure never releases an idea)';
const HASH = /\b[0-9a-f]{12}\b/;

describe('T-2229 no build hashes in a backtest reason', () => {
  it('the live reason reads in words, its figures kept', () => {
    const s = plainText(LIVE);
    expect(s).not.toMatch(HASH);
    expect(s).toContain("the backtest results are from before today's rule change; rebuilt after the close");
    expect(s).toContain('(the last backtest before the change (as of 2026-10-28): n 407, expectancy after costs 317 rupees per lot');
    expect(screenTokens(s)).toEqual([]);
    expect(screenTokens(LIVE)).toEqual(expect.arrayContaining(['cache b7a6a1a128cc vs live 20a15a3c6553']));   // the sweeps catch it
  });
  it('the short forms: the hash pair alone, or after the plain fault words', () => {
    expect(plainText('cache b7a6a1a128cc vs live 20a15a3c6553')).toBe("the backtest results are from before today's rule change; rebuilt after the close");
    expect(plainText('no backtest figure: the backtest results were built for an older code version (rebuilt after the close) (cache b7a6a1a128cc vs live 20a15a3c6553)'))
      .toBe("no backtest figure: the backtest results are from before today's rule change; rebuilt after the close");
  });
  it("the Desk's Watch only line (Desk card and Charts rail) says it in words", () => {
    const v = R.verdictText({desk: R.deskVerdict({desk_action: 'WATCH', watch_reason: LIVE})});
    expect(v.watch).toMatch(/^Watch only — do not trade · Backtest held it: no backtest figure: the backtest results are from before today's rule change/);
    expect(v.watch).not.toMatch(HASH);
  });
});
