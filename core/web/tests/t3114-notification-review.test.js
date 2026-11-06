// T-3114 (independent review of the T-3092 merge, 6 Nov 2026): a late idea rings its window's notice; Ready is said only from
// the verification now; repeat rings past 500 ids; an exit sound outranks every idea ring and is handled only when played;
// a viewer's body has no held direction; the queues hold only what is still open. SIMULATED data, fixed clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {alertBox} from '../components/alerts-global/alert-box';
import {dayIdsToKeep, drainSounds, evaluate, handledIds, pruneSoundQueue, readDaySet, rollSoundQueues, soundsToPlay, writeDaySet} from '../components/alerts-global/model';
import {HIDDEN_MONITOR_PATH, monitorPath} from '../components/alerts-global/monitor-paths';
import {startSideReads} from '../components/alerts-global/useGlobalAlerts.js';
import {stripPrivate} from '../lib/owner-private.mjs';

const require = createRequire(import.meta.url);
const FX = require('../lib/desk-logic/alerts-fx.js');
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-11-06T04:59:30Z');   // 10:29:30 IST, inside one 5-minute window with the alerts below
const FIRED = '2026-11-06T04:59:10.000Z';
const alert = (n, over = {}) => ({event_id: `e${n}`, alert_key: `a${n}`, event_type: 'IDEA', category: 'OPTION_IDEA', tier: 'action', event_at: FIRED, fired_at: FIRED,
  idea_id: `i${n}`, tradingsymbol: `S${n}26NOV100CE`, symbol: `S${n}`, rank: n, direction: 'bullish',
  verification: {ready: false, text: 'Not verified: Watch only'}, ...over});
const monitor = (alerts, over = {}) => ({alerts, active: [], alerts_derived: [], queue: {items: []},
  alerts_policy: {enabled: true, idea_flow: {window_seconds: 300, rings_per_window: 3}}, ...over});
const ready = (n, verification) => alert(n, {event_type: 'READY_TO_TAKE', verification});

describe('T-3114 a later idea in a window that already rang', () => {
  const four = [1, 2, 3, 4].map((n) => alert(n));
  it('rings the notice again, never into silence, and only once', () => {
    const fired = new Set(['a1', 'a2', 'a3', 'a4']);
    fired.add(evaluate({monitor: monitor(four), now: NOW}).effects.find((e) => e.flow === 'group').id);   // the notice rang
    const late = alert(9, {rank: 0});
    const again = evaluate({monitor: monitor([...four, late]), now: NOW, fired});
    const rung = again.effects.find((e) => e.flow === 'group');
    expect(rung.isNew).toBe(true);                       // old: !fired.has(id): false, and the member was then marked handled
    expect(soundsToPlay(again.effects).map((e) => e.id)).toEqual([rung.id]);
    expect(handledIds(again.effects, new Map([[rung.id, rung]]))).toContain('a9');
    fired.add('a9');
    const after = evaluate({monitor: monitor([...four, late]), now: NOW, fired});
    expect(soundsToPlay(after.effects)).toEqual([]);     // each member once: no loop
  });
});

describe('T-3114 Ready fails closed', () => {
  const gone = {ready: false, text: 'No longer ready: Premium ran'};
  it('an idea no longer ready reads so: word, tier, no READY in sight', () => {
    const row = alertBox({monitor: monitor([ready(1, gone)]), now: NOW}).items[0];
    expect(row).toMatchObject({word: 'NO LONGER READY', tier: 'act'});   // old: READY, VERIFIED / dec
    expect(row.line).toContain('No longer ready: Premium ran');
    expect(row.line).not.toContain('Ready, verified');
  });
  it('an alert with no verification at all is never Ready', () => {
    const noWords = alertBox({monitor: monitor([ready(1, undefined)]), now: NOW}).items[0];
    expect(noWords.word).toBe('NO LONGER READY');
    expect(noWords.line).not.toContain('Ready, verified');           // old: the label said it
    expect(evaluate({monitor: monitor([ready(1, undefined)]), now: NOW}).effects[0].verified).toBe(false);
  });
  it('no ring, no flow place, and it may ring when Ready again', () => {
    const {effects} = evaluate({monitor: monitor([ready(1, gone)]), now: NOW});
    expect(effects[0].sound).toBeNull();
    expect(soundsToPlay(effects)).toEqual([]);
    expect(handledIds(effects, new Map())).toEqual([]);
    const crowd = [ready(50, gone), alert(1), alert(2), alert(3)];
    expect(soundsToPlay(evaluate({monitor: monitor(crowd), now: NOW}).effects).map((e) => e.id).sort()).toEqual(['a1', 'a2', 'a3']);
    const back = evaluate({monitor: monitor([ready(1, {ready: true, text: 'Ready, verified'})]), now: NOW});
    expect(back.effects[0].sound).toBe('double');
  });
  it('Ready, verified on any idea alert takes its word and tier from the verification', () => {
    const row = alertBox({monitor: monitor([alert(1, {verification: {ready: true, text: 'Ready, verified'}})]), now: NOW}).items[0];
    expect(row).toMatchObject({word: 'READY, VERIFIED', tier: 'dec'});
  });
});

describe('T-3114 the day set past its cap', () => {
  it('keeps every id still in the payload, prunes only ids no longer listed', () => {
    const old = Array.from({length: 400}, (_, i) => `gone${i}`), open = Array.from({length: 300}, (_, i) => `open${i}`);
    const kept = dayIdsToKeep(new Set([...open, ...old]), new Set(open));
    expect(kept).toHaveLength(500);
    expect(open.every((id) => kept.includes(id))).toBe(true);        // old: slice(-500) lost the earliest, the open ones
    expect(kept).not.toContain('gone0');
    expect(kept).toContain('gone399');
  });
  it('more open ids than the cap: all kept', () => {
    const open = Array.from({length: 700}, (_, i) => `open${i}`);
    expect(dayIdsToKeep(new Set(open), new Set(open))).toHaveLength(700);
  });
  it('a morning CRITICAL does not ring again after 600 later ids', () => {
    const kept = new Map(), st = {getItem: (k) => kept.get(k) ?? null, setItem: (k, v) => kept.set(k, v)};
    const stop = {event_id: 's1', alert_key: 'stop1', event_type: 'STOP_HIT', category: 'PERSONAL_TRADE', position_id: 'p1', tier: 'critical', event_at: FIRED, tradingsymbol: 'X'};
    const others = Array.from({length: 600}, (_, i) => `later${i}`);
    writeDaySet(st, 'k', '2026-11-06', new Set(['stop1', ...others]), new Set(['stop1']));
    const fired = readDaySet(st, 'k', '2026-11-06');
    expect(soundsToPlay(evaluate({monitor: monitor([stop]), now: NOW, fired}).effects)).toEqual([]);
  });
});

describe('T-3114 sounds about a held position outrank every idea ring', () => {
  const WINDOW = 5000, idea = {id: 'r', sound: 'double', everyEvent: true}, exit = {id: 'x', sound: 'coins'};
  it('a Ready sound never costs an exit its sound', () => {
    const state = {coal: {}, ideaCoal: {}};
    expect(FX.trySound(state, 1000, idea, WINDOW)).toBe(true);
    expect(state.coal).toEqual({});                                  // old: double:2 held coins:2 for 5 s
    expect(FX.trySound(state, 2000, exit, WINDOW)).toBe(true);
  });
  it('an idea waits while a position sound is in its window', () => {
    const state = {coal: {}, ideaCoal: {}};
    FX.trySound(state, 1000, exit, WINDOW);
    expect(FX.trySound(state, 2000, idea, WINDOW)).toBe(false);
    expect(FX.trySound(state, 7000, idea, WINDOW)).toBe(true);
  });
  it('a refused rate limit writes nothing, so the retry is not held back', () => {
    const state = {coal: {}, ideaCoal: {}};
    expect(FX.trySound(state, 1000, exit, WINDOW, () => false)).toBe(false);
    expect(state.coal).toEqual({});
  });
  const queues = (pending, rings = []) => ({pending: new Map(pending.map((e) => [e.id, {eff: e, at: NOW}])), rings: new Map(rings.map((e) => [e.id, {...e, firedAt: NOW}]))});
  const opts = (over) => ({fired: new Set(), isAcked: () => false, muted: false, now: NOW, freshMs: 600000, play: () => true, ...over});
  it('a position sound not played stays queued and unhandled; played first; then marked', () => {
    const q = queues([exit], [idea]);
    const refused = opts({play: (e) => e.id !== 'x'});
    drainSounds(q, refused);
    expect(q.pending.has('x')).toBe(true);
    expect(refused.fired.has('x')).toBe(false);                      // old: handled whether it played or not
    const order = [];
    const q2 = queues([exit], [idea]), run = opts({play: (e) => { order.push(e.id); return true; }});
    expect(drainSounds(q2, run)).toBe(true);
    expect(order).toEqual(['x', 'r']);
    expect([...run.fired].sort()).toEqual(['r', 'x']);
  });
  it('an effect waiting in either queue is not handled', () => {
    const {effects} = evaluate({monitor: monitor([{event_id: 's1', alert_key: 'stop1', event_type: 'STOP_HIT', category: 'PERSONAL_TRADE', position_id: 'p1', tier: 'critical', event_at: FIRED}]), now: NOW});
    expect(handledIds(effects, new Map([['stop1', {}]]))).toEqual([]);   // old: only an idea's sound could wait
  });
});

describe('T-3114 the queues hold only what is still open', () => {
  it('an id another tab already handled is dropped, never rung twice', () => {
    const q = {pending: new Map(), rings: new Map([['a1', {id: 'a1', firedAt: NOW}]])}, played = [];
    drainSounds(q, {fired: new Set(['a1']), isAcked: () => false, muted: false, now: NOW, freshMs: 600000, play: (e) => { played.push(e.id); return true; }});
    expect(played).toEqual([]);
    expect(q.rings.size).toBe(0);
  });
  it('a tab that lost sound keeps no queue; the new day starts empty', () => {
    const q = {pending: new Map([['x', {}]]), rings: new Map([['a', {}]])};
    rollSoundQueues(q, true, '2026-11-06');
    expect(q.rings.size).toBe(1);
    rollSoundQueues(q, false, '2026-11-06');
    expect([q.rings.size, q.pending.size]).toEqual([0, 0]);
    q.rings.set('a', {});
    rollSoundQueues(q, true, '2026-11-07');
    expect(q.rings.size).toBe(0);
  });
  it('a resolved, acknowledged or snoozed id leaves the queue; the waiting notice stays', () => {
    const list = [alert(1), alert(2), alert(3), alert(4), alert(5)];
    const acked = (id) => id === 'a5';
    const {effects} = evaluate({monitor: monitor(list), now: NOW, acked});
    const notice = evaluate({monitor: monitor(list), now: NOW}).effects.find((e) => e.flow === 'group');
    const q = new Map([['a5', {}], ['gone', {}], ['a4', {}], ['done', {}]]);
    q.set(notice.id, {});
    pruneSoundQueue(q, effects, new Set(['done']));
    expect([...q.keys()].sort()).toEqual(['a4', notice.id].sort());
    // once its members are handled the notice has no sound of its own to add, and still waits its turn
    const fired = new Set(list.map((a) => a.alert_key));
    const later = evaluate({monitor: monitor(list), now: NOW, fired}).effects;
    expect(pruneSoundQueue(new Map([[notice.id, {}]]), later, fired).has(notice.id)).toBe(true);
  });
});

describe('T-3114 every open alert is looked up, however many', () => {
  it('reads the acknowledgements in chunks and joins them', async () => {
    const ids = Array.from({length: 120}, (_, i) => `k${i}`), calls = [];
    const side = startSideReads({base: '/o', ids}, (url) => { calls.push(url); return Promise.resolve({snooze_minutes: [5], acks: [{key: `c${calls.length}`, acked: true}]}); });
    const body = await side.acks;
    expect(calls).toHaveLength(3);                                   // old: 50 keys only, the rest never looked up
    expect(decodeURIComponent(calls[2])).toContain('k119');
    expect(body.acks.map((a) => a.key)).toEqual(['c1', 'c2', 'c3']);
    expect(body.snooze_minutes).toEqual([5]);
  });
  it('a failed part says so; all failed is no body', async () => {
    const ids = Array.from({length: 60}, (_, i) => `k${i}`);
    let n = 0;
    expect((await startSideReads({base: '/o', ids}, () => Promise.resolve(n++ ? null : {acks: []})).acks).partial).toBe(true);
    expect(await startSideReads({base: '/o', ids}, () => Promise.resolve(null)).acks).toBeNull();
  });
});

describe('T-3114 a viewer never sees your held direction', () => {
  const words = '2nd bullish idea open now; you hold 2 bullish positions.';
  it('stripPrivate removes the line from idea rows and alert rows', () => {
    const body = stripPrivate({alerts: [{idea_id: 'i1', event_type: 'IDEA', direction_exposure: words, rank: 1}],
      queue: {items: [{event_id: 'e', direction_exposure: words, payload: {idea_id: 'i1'}}]}});
    expect(JSON.stringify(body)).not.toContain('you hold');          // old: read through /api/private-read/monitor
    expect(body.alerts[0].rank).toBe(1);
  });

  it('stripPrivate removes the correlated-exposure block that names held contracts', () => {
    const body = stripPrivate({queue: {items: [{event_id: 'e', exposure: {state: 'CORRELATED', text: 'you hold NIFTY 24500 CE'}}]}});
    expect(JSON.stringify(body)).not.toContain('you hold');
  });
});

describe('T-3114 a card and its alert row', () => {
  const blocked = (id) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: FIRED,
    direction_exposure: '2nd bullish idea open now.', exposure: {status: 'NONE'},
    payload: {symbol: 'S1', event_type: 'ACTIVATED', side: 'BUY', price: 121.5, idea_id: 'i1', contract: {tradingsymbol: 'S126NOV100CE', option_type: 'CE', lot_size: 100, underlying: 'S1'}, detail: {stop: 100, targets: [150]}},
    risk_gate: {verdict: 'PASS', checks: []}, desk_action: 'WATCH', watch_reason: 'x'});
  const build = (queue) => M.buildDesk({session: {mode: 'LIVE', calendar_verified: true}, limits: {},
    monitor: {config: {}, active: [], waiting: [], alerts: [], queue: {items: [], blocked: [], hard_to_exit: [], held: [], notices: [], watch: [], ...queue}}}, {now: NOW});
  it('an idea outside queue.items still shows its levels and opens its own card', () => {
    const card = {event_id: 'card-7', payload: {event_type: 'ACTIVATED', price: 121.5, detail: {stop: 100}}, risk_1_lot: {text: 'Risk 1 lot: ₹2,150'}};
    const row = alertBox({monitor: monitor([alert(1, {card})]), now: NOW}).items[0];
    expect(row.levels).toBe('Entry 121.50 · Stop 100.00 · Risk 1 lot: ₹2,150');    // old: ''
    expect(row.focus).toBe('card-7');                                              // old: the alert key, no card matched it
  });
  it('the Desk focus opens that card in any lane, watch too', () => {
    const held = build({held: [{...blocked('E-held'), status: 'HELD_BACKTEST'}]});
    expect(M.focusTarget(held, 'E-held', () => false)?.key).toBe('q:E-held');
    const watch = build({watch: [{event_id: 'E-watch', category: 'WATCHLIST', status: 'ALERT_ONLY', symbol: 'S1', event_at: FIRED, title: 'Watch', payload: {event_type: 'WATCHLIST', symbol: 'S1'}}]});
    const hit = M.focusTarget(watch, 'E-watch', () => false);
    expect(hit?.key).toBe('watch:E-watch');                                        // old: null, another row or nothing
  });
  it('the Desk card draws the direction line and Related reads the block', () => {
    const row = build({items: [blocked('E-1')]}).rows.find((r) => r.key === 'q:E-1');
    expect(row.exposure).toBe('2nd bullish idea open now.');                       // old: read item.exposure, cut from the list
  });
  it('a new idea on the Desk no longer says it has no sound', () => {
    const desk = build({items: [{...blocked('E-2'), desk_action: 'TAKE'}]}), row = desk.rows.find((r) => r.key === 'q:E-2');
    const step = M.caseSteps(row, {}, {now: NOW}).find((s) => s.id === 'alert');
    expect(step.notes.join(' ')).not.toContain('no sound');
  });
});

describe('T-3114 a hidden tab', () => {
  it('asks for the kept snapshot', () => {
    expect(monitorPath(true)).toBe(HIDDEN_MONITOR_PATH);
    expect(HIDDEN_MONITOR_PATH).toContain('view=alerts');
    expect(HIDDEN_MONITOR_PATH).toContain('hidden=1');                             // old: no way to tell a screen from it
    expect(monitorPath(false)).not.toContain('hidden');
  });
});
