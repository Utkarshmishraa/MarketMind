import {describe, expect, it} from 'vitest';
import {aiItem, healthSummary, servicesItem} from '../components/system/health-summary';
import {internalTokens} from '../lib/ui-core/plain-words.js';
import BOARD_LIVE from './fixtures/t1623-board-live-24-oct.json';

// T-2474 (live 30 Oct 21:17, after a deploy restarted the stack following the night rest): System › Health said
// 'Act now · Down: Live signals' while the collector rested on purpose, and 'AI · Fine · Ready' while the night rest had
// stopped the local model runtime (Ask: "no installed local model with the required capabilities (text)"). SIMULATED
// board bodies shaped like the live one: the decisions board now marks a collector the rest cycle stopped (`resting`,
// only off-market by market_schedule) and says the whole night rest (header.night_rest); AIAD names its runtime.
const clone = x => JSON.parse(JSON.stringify(x));
const NIGHT = {collector: true, stack: true, session: '2026-10-30', should_run: false};
const SESSION = {collector: false, stack: false, session: null, should_run: true};
const RUNTIME_UP = {state: 'READY', runtime_reachable: true, text_ready: true, loaded: []};
const RUNTIME_DOWN = {state: 'NO_RUNTIME', runtime_reachable: false, text_ready: false, loaded: []};

function board({rest = SESSION, collector = 'OK', resting = false, runtime = RUNTIME_UP} = {}) {
  const b = clone(BOARD_LIVE);
  b.header.incidents_today = {status: 'OK', count: 0, needs_human: 0, latest: []};
  b.header.night_rest = rest;
  b.cards = b.cards.map(c => ({...c, health: 'OK', message: undefined, restarts_24h: 0}));
  const signals = b.cards.find(c => c.id === 'live-signals');
  signals.health = collector;
  if (resting) Object.assign(signals, {resting: true, message: 'Resting until the morning start'});
  b.ai = {...b.ai, state: 'OK', runtime: {...b.ai.runtime, ...runtime}};
  return b;
}

describe('T-2474 Health at night: the rest cycle is information, not down', () => {
  it('a collector resting by the rest cycle reads "resting until the morning start" as information (old: act now, Down)', () => {
    const s = servicesItem({board: board({rest: NIGHT, collector: 'UNAVAILABLE', resting: true})});
    expect(s.urgency).toBe('info');
    expect(s.text).not.toMatch(/Down/);
    expect(s.text).toBe('6 services are running. Live signals: resting until the morning start (stopped on purpose after the day’s work).');
    expect(s.todo).toBeNull();
  });

  it('a collector down in pre-open or session (never marked resting) is act now', () => {
    const s = servicesItem({board: board({rest: SESSION, collector: 'FAULT'})});
    expect(s).toMatchObject({urgency: 'act', text: expect.stringMatching(/^Down: Live signals\./)});
  });

  it('another service down at night is still act now, and the resting collector is said apart', () => {
    const b = board({rest: NIGHT, collector: 'UNAVAILABLE', resting: true});
    b.cards.find(c => c.id === 'server').health = 'FAULT';
    const s = servicesItem({board: b});
    expect(s.urgency).toBe('act');
    expect(s.text).toMatch(/^Down: Server\. Live signals: resting until the morning start/);
  });
});

describe('T-2474 Health AI: never Ready without a reachable model runtime', () => {
  it('AI service answers but its runtime is unreachable in the day: watch with the plain line (old: Fine · Ready)', () => {
    const a = aiItem({board: board({runtime: RUNTIME_DOWN})});
    expect(a.urgency).toBe('watch');
    expect(a.text).not.toMatch(/Ready/);
    expect(a.text).toMatch(/local model runtime \(Ollama\) is not running/);
    expect(a.todo).toMatch(/Start Ollama/);
  });

  it('the runtime off because of the night rest: "AI model off overnight; it starts with the morning start" (information)', () => {
    expect(aiItem({board: board({rest: NIGHT, runtime: RUNTIME_DOWN})}))
      .toMatchObject({urgency: 'info', text: 'AI model off overnight; it starts with the morning start.'});
    const off = board({rest: NIGHT});
    off.ai = {state: 'UNAVAILABLE', message: 'AI is off (on demand; trading never waits on it)'};
    expect(aiItem({board: off}).text).toBe('AI model off overnight; it starts with the morning start.');
  });

  it('a payload without runtime reachability (older AIAD) or without a text model is never Ready', () => {
    const old = board({runtime: {state: 'READY', loaded: []}});
    delete old.ai.runtime.runtime_reachable;
    delete old.ai.runtime.text_ready;
    expect(aiItem({board: old}).text).not.toMatch(/^Ready/);
    const noText = aiItem({board: board({runtime: {...RUNTIME_UP, state: 'BLOCKED', text_ready: false}})});
    expect(noText).toMatchObject({urgency: 'watch', text: expect.stringMatching(/^No local model can answer questions now/)});
  });

  it('a reachable runtime with a text model is Ready', () => {
    expect(aiItem({board: board()})).toMatchObject({urgency: 'info', text: expect.stringMatching(/^Ready/)});
  });

  it('the live 30 Oct night screen: nothing to act on, no internal code on screen', () => {
    const s = healthSummary({board: board({rest: NIGHT, collector: 'UNAVAILABLE', resting: true, runtime: RUNTIME_DOWN}), dev: true,
      now: Date.parse('2026-10-30T21:17:00+05:30')});
    const byId = Object.fromEntries(s.items.map(x => [x.id, x]));
    expect(byId.services.urgency).toBe('info');
    expect(byId.ai.urgency).toBe('info');
    for (const x of s.items) expect(internalTokens(`${x.text} ${x.todo || ''}`), x.id).toEqual([]);
  });
});
