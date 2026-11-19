// Owner report 19 Nov 2026, 19:08 IST, market closed since 15:30: "plan exit alert is ringing even now". Root cause: the spoken
// repeat (REPEAT_MS, REPEAT_MAX) and the first sound of a trade alert never asked whether the market was open. Now they follow
// the market state the shell serves (GET /api/ideas/session/mode, from core/shared/session.py): a trade alert repeats only inside
// the session, an alert raised outside it is banner only, system health alerts still sound (owner 17 Nov), a reload never replays.
// Fixed clock and fixed served state; no real audio, no sleeps.
import {describe, expect, it} from 'vitest';
import {
  REPEAT_MAX, REPEAT_MS, dueRepeat, drainVoice, noteRepeat, raisedInSession, sessionOpenNow, sessionWindow, splitBySession,
} from '../components/alerts-global/alert-voice';
import {FIRED_KEY, readDaySet, writeDaySet} from '../components/alerts-global/model';
import {chromePlan} from '../components/alerts-global/chrome-notify';

const at = (iso) => Date.parse(iso);
const OPEN_AT = at('2026-11-19T05:00:00Z');     // 10:30 IST, in session
const CLOSE_NEAR = at('2026-11-19T10:09:00Z');  // 15:39 IST, the last minute of the derivatives session
const AFTER = at('2026-11-19T13:38:00Z');       // 19:08 IST, the owner's report
const DAY = {date: '2026-11-19', state: 'OPEN', verified: true, segments: {CM_CAS: {continuous: ['09:15', '15:15']}, FO: {continuous: ['09:15', '15:40']}}};
const LIVE = {mode: 'LIVE', schedule: DAY};
const CLOSED = {mode: 'CLOSED', schedule: DAY};
const HOLIDAY = {mode: 'HOLIDAY', schedule: {...DAY, state: 'HOLIDAY'}};
const planExit = {id: 'pe', event: 'PLAN_EXIT_REACHED', severity: 'critical', tradingsymbol: 'NIFTY26NOV25200CE', at: OPEN_AT, isNew: true, sound: 'siren'};
const stop = {id: 'st', event: 'STOP_HIT', severity: 'critical', tradingsymbol: 'BANKNIFTY26NOV61800PE', at: OPEN_AT, isNew: true, sound: 'siren'};
const down = {id: 'svc', event: 'SERVICE_DOWN', severity: 'critical', service: {service: 'market-data', label: 'Market data'}, at: AFTER, isNew: true, sound: 'siren'};
const trade = (effects, now) => { const m = new Map(); noteRepeat(m, {family: 'trade', effects}, now); return m; };
const rounds = (repeats, from, session, isOpen = () => true) => {
  let n = 0;
  for (let k = 1; k <= REPEAT_MAX + 4; k += 1) if (dueRepeat(repeats, from + k * REPEAT_MS, isOpen, [], session)) n += 1;
  return n;
};

describe('a trade alert repeats only while the market is open', () => {
  it('PLAN_EXIT_REACHED still unacknowledged after the close is never due, at any minute of the evening', () => {
    const repeats = trade([planExit], OPEN_AT);
    for (let k = 0; k < 40; k += 1) expect(dueRepeat(repeats, AFTER + k * REPEAT_MS, () => true, [], CLOSED)).toBeNull();
    expect(repeats.has('pe')).toBe(true);   // paused, not lost: it is still the same open alert
  });
  it('inside the session it is due, at most REPEAT_MAX times, for plan exit (reached and overdue), time exit and stop', () => {
    for (const e of [planExit, {...planExit, id: 'po', event: 'PLAN_EXIT_OVERDUE'}, {...planExit, id: 'te', event: 'TIME_EXIT'}, stop]) {
      expect(rounds(trade([e], OPEN_AT), OPEN_AT, LIVE), e.event).toBe(REPEAT_MAX);
    }
  });
  it('STOP_HIT after the close is not due either, and on a holiday or an unreadable state nothing repeats', () => {
    expect(rounds(trade([stop], OPEN_AT), AFTER, CLOSED)).toBe(0);
    expect(rounds(trade([stop], OPEN_AT), OPEN_AT, HOLIDAY)).toBe(0);
    expect(rounds(trade([stop], OPEN_AT), OPEN_AT, null)).toBe(0);                 // the shell has not said: fail closed
    expect(rounds(trade([stop], OPEN_AT), OPEN_AT, {mode: 'LIVE'})).toBe(0);       // no verified schedule served: fail closed
    expect(rounds(trade([stop], OPEN_AT), OPEN_AT, {mode: 'PRE_OPEN', schedule: DAY})).toBe(0);
  });
  it('a paused tab keeps the last phase LIVE: past the served close it still does not ring', () => {
    expect(sessionOpenNow(LIVE, CLOSE_NEAR)).toBe(true);
    expect(sessionOpenNow(LIVE, AFTER)).toBe(false);
    expect(sessionOpenNow(LIVE, at('2026-11-20T05:00:00Z'))).toBe(false);          // the next day's morning on yesterday's answer
    expect(rounds(trade([stop], OPEN_AT), AFTER, LIVE)).toBe(0);
  });
  it('repeats resume when the session is open again the same day, and are dropped once the day is over', () => {
    const repeats = trade([planExit], OPEN_AT);
    expect(dueRepeat(repeats, AFTER, () => true, [], CLOSED)).toBeNull();
    expect(dueRepeat(repeats, OPEN_AT + 2 * REPEAT_MS, () => true, [], LIVE)).not.toBeNull();
    const kept = trade([planExit], OPEN_AT);
    expect(dueRepeat(kept, at('2026-11-20T05:00:00Z'), () => true, [], {mode: 'LIVE', schedule: {...DAY, date: '2026-11-20'}})).toBeNull();
    expect(kept.size).toBe(0);   // yesterday's alert never rings in tomorrow's session
  });
  it('a system alert (service down, capture loss) still sounds and repeats after the close', () => {
    const repeats = new Map();
    noteRepeat(repeats, {family: 'system', effects: [down]}, AFTER);
    expect(dueRepeat(repeats, AFTER + REPEAT_MS, () => true, [], CLOSED).text).toBe('Service down. Market data.');
    expect(dueRepeat(repeats, AFTER + 2 * REPEAT_MS, () => true, [], null)).not.toBeNull();   // even when the shell has said nothing
  });
});

describe('an alert raised outside the session is banner only', () => {
  const received = new Map();
  it('the window comes from the served schedule, never from a time written here', () => {
    expect(sessionWindow(LIVE)).toEqual({date: '2026-11-19', open: at('2026-11-19T03:45:00Z'), close: at('2026-11-19T10:10:00Z')});
    expect(sessionWindow({mode: 'LIVE'})).toBeNull();
    expect(sessionWindow({mode: 'LIVE', schedule: {...DAY, verified: false}})).toBeNull();
  });
  it('after-close server alert: not spoken; in-session alert: spoken; system alert: spoken whenever it came', () => {
    const late = {...planExit, id: 'late', at: AFTER}, early = {...planExit, id: 'early', at: at('2026-11-19T03:00:00Z')};   // 08:30 IST, before the open
    const {ring, wait} = splitBySession([planExit, late, early, stop, down], CLOSED, received, AFTER);
    expect(ring.map((e) => e.id)).toEqual(['pe', 'st', 'svc']);   // raised 10:30 (said once on opening later), the stop, the system alert
    expect(wait).toEqual([]);
    expect(raisedInSession(late, CLOSED, late.at)).toBe(false);
    expect(raisedInSession(early, CLOSED, early.at)).toBe(false);
  });
  it('a state the shell has not said waits unhandled instead of ringing or being lost', () => {
    const {ring, wait} = splitBySession([planExit, down], null, received, AFTER);
    expect(ring.map((e) => e.id)).toEqual(['svc']);
    expect(wait.map((e) => e.id)).toEqual(['pe']);
  });
  it('an alert with no event time is judged by when this browser first received it', () => {
    const bare = {id: 'b', event: 'STOP_HIT', tradingsymbol: 'NIFTY26NOV25200CE'};
    expect(splitBySession([bare], LIVE, new Map([['b', AFTER]]), AFTER).ring).toEqual([]);
    expect(splitBySession([bare], LIVE, new Map([['b', OPEN_AT]]), AFTER).ring.map((e) => e.id)).toEqual(['b']);
  });
  it('no Chrome notice for it either, with the reason recorded', () => {
    const plan = chromePlan([planExit, down], AFTER, 3_600_000 * 24, {outside: new Set(['pe'])});
    expect(plan.show.map((e) => e.id)).toEqual(['svc']);
    expect(plan.quiet).toEqual([{id: 'pe', reason: 'raised outside the market session'}]);
  });
});

describe('opening or reloading a tab does not replay a sound', () => {
  const mem = () => { const m = new Map(); return {getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v)}; };
  const queue = () => ({pending: new Map([['pe', {eff: planExit, at: AFTER}]]), rings: new Map()});
  const drain = (q, fired) => {
    const said = [];
    drainVoice(q, {fired, now: AFTER, freshMs: 3_600_000, isAcked: () => false, muted: false, say: (u) => { said.push(u.text); return true; }});
    return said;
  };
  it('said once on the first open, remembered per day in this browser, silent on every reload after', () => {
    const store = mem();
    const first = readDaySet(store, FIRED_KEY, '2026-11-19');
    expect(drain(queue(), first)).toEqual(['Exit time reached. NIFTY 25200 call.']);
    writeDaySet(store, FIRED_KEY, '2026-11-19', first, new Set(['pe']));
    for (let reload = 0; reload < 3; reload += 1) expect(drain(queue(), readDaySet(store, FIRED_KEY, '2026-11-19'))).toEqual([]);
  });
});

describe('the settings card says it plainly', () => {
  it('plan-exit and stop alerts repeat only while the market is open', async () => {
    const {REPEAT_NOTE} = await import('../components/alerts-global/SoundSettings.jsx');
    expect(REPEAT_NOTE).toBe('Plan-exit and stop alerts repeat only while the market is open.');
    const {renderToStaticMarkup} = await import('react-dom/server');
    const {createElement} = await import('react');
    const {SoundSettings} = await import('../components/alerts-global/SoundSettings.jsx');
    expect(renderToStaticMarkup(createElement(SoundSettings))).toContain(REPEAT_NOTE);
  });
});
