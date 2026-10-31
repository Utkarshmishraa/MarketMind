import {describe, expect, it} from 'vitest';
import {servicesFigure} from '../components/system/health-summary';

// T-2521 (live 31 Oct, after the cd68eab9f deploy): System › Health counted Broker, Trades, Web and Market data as down
// for about 6 minutes while Docker had them healthy. The board now marks a service that does not answer yet inside its
// start window after a restart `starting` (health UNAVAILABLE, never FAULT); the Services KPI says so instead of "down".
// SIMULATED board bodies.
const ids = ['ideas', 'collector', 'market-data', 'broker', 'trades', 'jobs', 'ai', 'web'];
const board = (over = {}) => ({cards: ids.map(id => ({id, health: 'OK', ...(over[id] || {})}))});
const STARTING = {health: 'UNAVAILABLE', starting: true, message: 'Starting after a restart at 12:41 IST (a deploy)'};

describe('T-2521 Health: a service starting after a restart is neither up nor down', () => {
  it('one starting service reads "6 of 7 · 1 starting" (old: 6 of 7, 1 down)', () => {
    expect(servicesFigure(board({web: STARTING}))).toEqual({value: '6 of 7', change: '1 starting'});
  });

  it('the four the deploy restarted read starting', () => {
    const b = board({'market-data': STARTING, broker: STARTING, trades: STARTING, web: STARTING});
    expect(servicesFigure(b)).toEqual({value: '3 of 7', change: '4 starting'});
  });

  it('down and starting together name both; past the window the board says FAULT and it is down', () => {
    expect(servicesFigure(board({broker: {health: 'FAULT'}, web: STARTING}))).toEqual({value: '5 of 7', change: '1 down · 1 starting'});
    expect(servicesFigure(board({web: {health: 'FAULT'}}))).toEqual({value: '6 of 7', change: '1 down'});
  });
});
