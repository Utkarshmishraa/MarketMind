import {describe, expect, it} from 'vitest';
import {healthSummary, servicesFigure} from '../components/system/health-summary';
import {servedReadiness} from './support/served-readiness.js';
import {internalTokens} from '../lib/ui-core/plain-words.js';
import BOARD_LIVE from './fixtures/t1623-board-live-24-oct.json';

// T-2474 (live 30 Oct 21:17, after a deploy restarted the stack following the night rest): System › Health said
// 'Act now · Down: Live signals' while the collector rested on purpose, and 'AI · Fine · Ready' while the night rest had
// stopped the local model runtime (Ask: "no installed local model with the required capabilities (text)"). SIMULATED
// board bodies shaped like the live one: the decisions board now marks a collector the rest cycle stopped (`resting`,
// only off-market by market_schedule) and says the whole night rest (header.night_rest); ai names its runtime.
const clone = x => JSON.parse(JSON.stringify(x));
const NIGHT = {collector: true, stack: true, session: '2026-10-30', should_run: false};
const SESSION = {collector: false, stack: false, session: null, should_run: true};
const RUNTIME_UP = {state: 'READY', runtime_reachable: true, text_ready: true, loaded: []};
const RUNTIME_DOWN = {state: 'NO_RUNTIME', runtime_reachable: false, text_ready: false, loaded: []};

function board({rest = SESSION, collector = 'OK', resting = false, runtime = RUNTIME_UP} = {}) {
  const b = clone(BOARD_LIVE);
  b.header.incidents_today = {status: 'OK', count: 0, needs_human: 0, latest: []};
  b.header.night_rest = rest;
  b.cards = b.cards.map(c => ({...c, health: 'OK', message: undefined, restarts_24h: 0, stack_restarts_24h: 0, degrading: false, degrading_reasons: []}));
  const signals = b.cards.find(c => c.id === 'collector');
  signals.health = collector;
  if (resting) Object.assign(signals, {resting: true, message: 'Resting until the morning start'});
  b.ai = {...b.ai, state: 'OK', runtime: {...b.ai.runtime, ...runtime}};
  return b;
}

// T-2509 W: whether a resting collector is "down" is the server's rule now (core/ideas/header_facts.py services_item, tested
// in core/ideas/tests/test_t2509_header_facts.py); Health shows the served item and counts the cards for its KPI.
describe('T-2474 Health at night: the rest cycle is information, not down', () => {
  it('the Services KPI counts a resting collector as resting, never down (old: act now, Down)', () => {
    expect(servicesFigure(board({rest: NIGHT, collector: 'UNAVAILABLE', resting: true}))).toEqual({value: '6 of 7', change: '1 resting'});
  });

  it('a collector down in pre-open or session (never marked resting) is down', () => {
    expect(servicesFigure(board({rest: SESSION, collector: 'FAULT'}))).toEqual({value: '6 of 7', change: '1 down'});
  });

  it('another service down at night is still down, the resting collector apart', () => {
    const b = board({rest: NIGHT, collector: 'UNAVAILABLE', resting: true});
    b.cards.find(c => c.id === 'broker').health = 'FAULT';
    expect(servicesFigure(b)).toEqual({value: '5 of 7', change: '1 down'});
  });
});

