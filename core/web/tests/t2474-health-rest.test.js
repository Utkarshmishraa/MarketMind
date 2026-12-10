import {describe, expect, it} from 'vitest';
import {healthSummary, servicesFigure} from '../components/system/health-summary';
import {aiReadiness} from '../components/ai/ai-readiness';   // T-3409: the AI page's readiness (was Health's AI item)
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

describe('T-2474 AI page (was Health) AI: never Ready without a reachable model runtime', () => {
  it('AI service answers but its runtime is unreachable in the day: watch with the plain line (old: Fine · Ready)', () => {
    const a = aiReadiness({board: board({runtime: RUNTIME_DOWN})});
    expect(a.urgency).toBe('watch');
    expect(a.text).not.toMatch(/Ready/);
    expect(a.text).toMatch(/local model runtime \(Ollama\) is not running/);
    expect(a.todo).toMatch(/Start Ollama/);
  });

  it('the runtime off because of the night rest: "AI model off overnight; it starts with the morning start" (information)', () => {
    expect(aiReadiness({board: board({rest: NIGHT, runtime: RUNTIME_DOWN})}))
      .toMatchObject({urgency: 'info', text: 'AI model off overnight; it starts with the morning start.'});
    const off = board({rest: NIGHT});
    off.ai = {state: 'UNAVAILABLE', message: 'AI is off (on demand; trading never waits on it)'};
    expect(aiReadiness({board: off}).text).toBe('AI model off overnight; it starts with the morning start.');
  });

  it('a payload without runtime reachability (older ai) or without a text model is never Ready', () => {
    const old = board({runtime: {state: 'READY', loaded: []}});
    delete old.ai.runtime.runtime_reachable;
    delete old.ai.runtime.text_ready;
    expect(aiReadiness({board: old}).text).not.toMatch(/^Ready/);
    const noText = aiReadiness({board: board({runtime: {...RUNTIME_UP, state: 'BLOCKED', text_ready: false}})});
    expect(noText).toMatchObject({urgency: 'watch', text: expect.stringMatching(/^No local model can answer questions now/)});
  });

  it('a reachable runtime with a text model is Ready', () => {
    expect(aiReadiness({board: board()})).toMatchObject({urgency: 'info', text: expect.stringMatching(/^Ready/)});
  });

  it('the live 30 Oct night screen: nothing to act on, no internal code on screen', () => {
    const night = board({rest: NIGHT, collector: 'UNAVAILABLE', resting: true, runtime: RUNTIME_DOWN});
    night.header.readiness = servedReadiness();   // the server's services item excludes a resting collector
    const s = healthSummary({board: night});
    const byId = Object.fromEntries(s.items.map(x => [x.id, x]));
    expect(byId.services.urgency).toBe('info');
    expect(byId.ai).toBeUndefined();   // T-3409: the AI is its own page
    expect(aiReadiness({board: night}).urgency).toBe('info');
    for (const x of s.items) expect(internalTokens(`${x.text} ${x.todo || ''}`), x.id).toEqual([]);
  });
});
