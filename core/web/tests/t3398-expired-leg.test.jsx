// T-3398 (account B live 12 Nov 2026 19:30): an option whose contract expired today (SENSEX 12 Nov 82600 CE, last 0.05,
// still in Kite's positions on the expiry evening) showed 'no stop' and the next action 'Set a stop'. The trades service
// now serves its word 'expired' (core/trades/view_parts.py open_row): the row reads Expired, settled at its last price,
// is never a No stop row and never needs you now. Old behaviour: nextAction fell to 'Hold' / 'Set a stop' and the No
// stop chip counted it. Fixed SIMULATED data, no clock, no pixels.
import {describe, expect, it} from 'vitest';
import {chipCounts, filterRows, nextAction} from '../components/trades/trades-extras';
import {wordTone} from '../components/trades/trades-words';

const EXPIRED = {id: 'b1', name: 'SENSEX 12th w NOV 82600 CE (SIMULATED)', word: 'expired', stop: null, target: null, risk: null,
  pnl: -921, chips: [], expired: {expiry: '2026-11-12', settle_price: 0.05, text: 'Expired 12 Nov: settled at 0.05; P&L final, no stop or target'},
  help: 'Expired 12 Nov: settled at 0.05; P&L final, no stop or target', file: {time: {plan_exit_applies: true, minutes_to_plan_exit: -200}}};

describe('an expired contract on the Trades list', () => {
  it('reads Expired, settled, with nothing to do', () => {
    const action = nextAction(EXPIRED);
    expect(action).toMatchObject({key: 'expired', word: 'Expired', now: false});
    expect(action.text).toContain('settled at 0.05');
    expect(action.word).not.toBe('Set a stop');
    expect(wordTone('expired')).toBe('info');
  });

  it('is never a No stop row, while an open leg without a stop still is', () => {
    const noStop = {id: 'a1', word: 'no stop', stop: null};
    expect(chipCounts([EXPIRED, noStop], []).nostop).toBe(1);
    expect(filterRows('open', [EXPIRED, noStop], 'nostop')).toEqual([noStop]);
    expect(nextAction(noStop).word).toBe('Set a stop');
  });
});
