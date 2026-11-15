// T-2874 (live check 6 Nov 2026: Research > My strategies 'Stock breakout (cash)' said 'No backtest yet' and showed no
// horizon): a family's facts say how long its backtest trades are held, from the server's horizon, also before any
// backtest result. Fixture rows (SIMULATED).
import {describe, expect, it} from 'vitest';
import {backtestView} from '../lib/strategy-register.js';
import {strategyRows} from '../components/backtesting/FamilyRules.jsx';
import {registerView} from '../lib/strategy-register.js';

const flash = {state: 'OK', label: '3_SESSIONS', sessions: 3, idea_horizon: 'FLASH', follow_up: {idea_horizon: 'SHORT_TERM', sessions: 10}};

describe('T-2874 the hold of a family with no backtest yet', () => {
  it('backtestView carries the horizon words', () => {
    const v = backtestView({state: 'NONE', sides: [], reason: 'no backtest cell for this family', horizon: flash}, 'BREAKOUT');
    expect(v.short).toBe('No backtest yet');
    expect(v.hold.short).toBe('Up to 3 sessions');
  });
  it('the family facts show a Hold row; none when the server sent no horizon', () => {
    const family = {family: 'BREAKOUT', label: 'Stock breakout (cash)', stage: 'UNCALIBRATED',
      backtest: {state: 'NONE', sides: [], horizon: flash}, live: {state: 'NONE'}, shadow: {observed: 0}};
    const [row] = registerView({families: [family]}).rows;
    const hold = strategyRows(row).find(r => r.key === 'hold');
    expect(hold.value).toBe('Up to 3 sessions');
    expect(hold.sentence).toMatch(/Held up to 3 sessions; after a stop or the time limit a Short Term follow-up/);
    const [bare] = registerView({families: [{...family, backtest: {state: 'NONE', sides: []}}]}).rows;
    expect(strategyRows(bare).find(r => r.key === 'hold')).toBeUndefined();
  });
});
