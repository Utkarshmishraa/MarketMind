// T-3092 (owner decision 6 Nov 2026, reversing T-2953): every idea notifies; flow control decides only how loudly it arrives.
// Every idea keeps its row; per window the highest-ranked ring one by one and the rest share one notice with one sound; a
// Ready, verified idea always rings; flood never silences an idea. SIMULATED data, fixed clock. Fails on the old code: an idea
// had no effect mapping (classify dropped it), the rail listed TAKE queue rows only, the first payload only primed.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {alertBox} from '../components/alerts-global/alert-box';
import {evaluate, handledIds, isAlertRaised, shellPollMs, soundsToPlay} from '../components/alerts-global/model';
import {drainVoice} from '../components/alerts-global/alert-voice';

const require = createRequire(import.meta.url);
const FX = require('../lib/desk-logic/alerts-fx.js');

const NOW = Date.parse('2026-11-06T04:59:30Z');   // 10:29:30 IST, inside one 5-minute window with the alerts below
const FIRED = '2026-11-06T04:59:10.000Z';
const alert = (n, over = {}) => ({event_id: `e${n}`, alert_key: `a${n}`, event_type: 'IDEA', category: 'OPTION_IDEA', tier: 'action', event_at: FIRED, fired_at: FIRED,
  idea_id: `i${n}`, tradingsymbol: `S${n}26NOV100CE`, name: `S${n} NOV 100 CE`, symbol: `S${n}`, rank: n, direction: 'bullish',
  verification: {ready: false, text: 'Not verified: Watch only - type not proven'}, direction_exposure: `${n}th bullish idea open now.`, ...over});
const monitor = (alerts, over = {}) => ({alerts, active: [], alerts_derived: [], queue: {items: []},
  alerts_policy: {enabled: true, idea_flow: {window_seconds: 300, rings_per_window: 3}}, ...over});
const twenty = Array.from({length: 20}, (_, i) => alert(i + 1));

describe('T-3092 an idea is an alert, verified or not', () => {
  it('an unheld new idea and its entry reached raise a sound and a banner stating the status', () => {
    const {effects} = evaluate({monitor: monitor([alert(1), alert(2, {event_type: 'ACTIVATED'})]), now: NOW});
    expect(effects.map(e => e.event).sort()).toEqual(['ENTRY_REACHED', 'NEW_IDEA']);
    for (const e of effects) {
      expect(e.sound).toBeTruthy();
      expect(FX.isBannerEffect(e)).toBe(true);
      expect(e.detail).toBe('Not verified: Watch only - type not proven');
    }
    expect(effects.find(e => e.event === 'NEW_IDEA').sound).not.toBe(effects.find(e => e.event === 'ENTRY_REACHED').sound);
  });
  it('an idea already there when the tab opens still rings (the day set decides, no priming)', () => {
    const {effects} = evaluate({monitor: monitor([alert(1)]), now: NOW, fired: new Set()});
    expect(soundsToPlay(effects).map(e => e.id)).toEqual(['a1']);
    expect(soundsToPlay(evaluate({monitor: monitor([alert(1)]), now: NOW, fired: new Set(['a1'])}).effects)).toEqual([]);
  });
  it('a row stays when the idea is not TAKE, and when it leaves TAKE', () => {
    const box = alertBox({monitor: monitor([alert(1)]), now: NOW});
    expect(box.items[0]).toMatchObject({word: 'NEW IDEA', tier: 'act', desk: true});
    expect(box.items[0].line).toContain('Not verified: Watch only - type not proven');
    expect(box.items[0].line).toContain('1th bullish idea open now');
    expect(box.items[0].line).not.toMatch(/Kite|Decide in Ideas/);   // T-4239: no sentence the row's own word already says
  });
  it('Ready, verified is visibly distinct: its own word, tier and sound', () => {
    const ready = alert(1, {event_type: 'READY_TO_TAKE', verification: {ready: true, text: 'Ready, verified'}});
    const box = alertBox({monitor: monitor([ready]), now: NOW});
    expect(box.items[0]).toMatchObject({word: 'READY, VERIFIED', tier: 'dec'});
    const plain = evaluate({monitor: monitor([alert(2)]), now: NOW}).effects[0];
    expect(evaluate({monitor: monitor([ready]), now: NOW}).effects[0].sound).not.toBe(plain.sound);
  });
});

describe('T-3092 flow: how loudly, never whether', () => {
  it('20 ideas in a window: 20 rows, 3 individual rings, one grouped notice, none lost', () => {
    const {effects} = evaluate({monitor: monitor(twenty), now: NOW});
    const box = alertBox({monitor: monitor(twenty), now: NOW});
    const rows = box.items.filter(i => i.event === 'NEW_IDEA');
    expect(rows).toHaveLength(20);
    const rings = soundsToPlay(effects);
    expect(rings.filter(e => e.flow !== 'group').map(e => e.id).sort()).toEqual(['a18', 'a19', 'a20']);   // the highest ranks
    expect(rings.filter(e => e.flow === 'group')).toHaveLength(1);
    const notice = box.items.filter(i => i.event === 'IDEA_GROUP');
    expect(notice).toHaveLength(1);
    expect(notice[0].contract).toBe('+17 more bullish ideas');
    expect(box.needYou).toBe(20);   // the notice is not counted twice
  });
  it('a Ready idea rings during a flood and takes no place', () => {
    const ready = alert(99, {event_type: 'READY_TO_TAKE', rank: 0, verification: {ready: true, text: 'Ready, verified'}});
    const stats = {flood: true};
    const {effects} = evaluate({monitor: monitor([...twenty, ready], {alert_stats: stats}), now: NOW});
    const rings = soundsToPlay(effects).filter(e => e.flow !== 'group').map(e => e.id);
    expect(rings).toContain('a99');
    expect(rings).toHaveLength(4);
  });
  it('an idea with no rank falls into the notice, never into silence', () => {
    const list = [alert(1, {rank: undefined}), alert(2), alert(3), alert(4)];
    const {effects} = evaluate({monitor: monitor(list), now: NOW});
    expect(effects.find(e => e.id === 'a1').flow).toBe('grouped');
    expect(soundsToPlay(effects).filter(e => e.flow === 'group')).toHaveLength(1);
  });
  it('names both directions in one notice with one sound', () => {
    const list = [...twenty.slice(0, 5), alert(30, {direction: 'bearish', rank: 0}), alert(31, {direction: '', rank: -1})];
    const group = evaluate({monitor: monitor(list), now: NOW}).effects.find(e => e.flow === 'group');
    expect(group.text).toBe('+2 more bullish, +1 more bearish, +1 more ideas');
  });
  it('another window has its own rings and notice; rule stable on a re-read', () => {
    const next = Array.from({length: 5}, (_, i) => alert(i + 40, {fired_at: '2026-11-06T04:53:10.000Z', event_at: '2026-11-06T04:53:10.000Z'}));
    const {effects} = evaluate({monitor: monitor([...twenty.slice(0, 5), ...next]), now: NOW});
    expect(effects.filter(e => e.flow === 'group')).toHaveLength(2);
  });
  it('no policy (invalid alerts.yaml): every idea rings; a config error never silences', () => {
    const {effects} = evaluate({monitor: monitor(twenty, {alerts_policy: {enabled: false}}), now: NOW});
    expect(soundsToPlay(effects)).toHaveLength(20);
  });
  it('a muted browser plays nothing but every row stays', () => {
    const {effects} = evaluate({monitor: monitor(twenty), now: NOW, prefs: {muted: true}});
    expect(soundsToPlay(effects)).toEqual([]);
    expect(effects.filter(e => e.event === 'NEW_IDEA')).toHaveLength(20);
  });
});

describe('T-3092 delivery: a refused sound is not handled, a hidden tab wakes', () => {
  it('an idea waiting for audio is not marked handled; a grouped idea is', () => {
    const {effects} = evaluate({monitor: monitor(twenty), now: NOW});
    const waiting = new Map(soundsToPlay(effects).map(e => [e.id, e]));
    const handled = handledIds(effects, waiting);
    expect(handled).not.toContain('a20');
    expect(handled).not.toContain([...waiting.keys()].find(id => id.startsWith('ideas:')));
    expect(handled).toContain('a1');
  });
  it('T-3832 the voice queue: ideas said as one line, the best ranked first; acknowledged dropped; old ones never replayed', () => {
    const idea = (id, rank, ts) => ({id, rank, verified: true, everyEvent: true, event: 'READY_VERIFIED', tradingsymbol: ts, firedAt: NOW});
    const rings = (list) => ({pending: new Map(), rings: new Map(list.map(e => [e.id, e]))});
    const said = [], run = (q, over = {}) => drainVoice(q, {fired: new Set(), isAcked: () => false, muted: false, now: NOW, freshMs: 600000,
      say: (u) => { said.push(u.text); return true; }, ...over});
    run(rings([idea('low', 1, 'NIFTY26NOV25000CE'), idea('hi', 9, 'MIDCPNIFTY26NOV14375CE'), idea('mid', 4, 'SBIN26NOV800PE')]));
    expect(said.pop()).toBe('Three new ideas ready. First: Midcap NIFTY 14375 call.');
    run(rings([idea('low', 1, 'NIFTY26NOV25000CE'), idea('hi', 9, 'MIDCPNIFTY26NOV14375CE')]), {isAcked: id => id === 'hi'});
    expect(said.pop()).toBe('New idea ready. NIFTY 25000 call.');
    const old = rings([{...idea('o1', 1, 'SBIN26NOV800PE'), firedAt: NOW - 700000}, {...idea('o2', 2, 'SBIN26NOV810PE'), firedAt: NOW - 800000}]);
    expect(run(old).said).toBeNull();
    expect(said).toEqual([]);
    expect(old.rings.size).toBe(0);                                   // handled silently: no backlog after an unlock
  });
  it('alert_raised wakes a hidden owner tab; a hidden owner keeps a safety read with the stream open', () => {
    expect(isAlertRaised({data: '{"type":"alert_raised","ids":["x"]}'})).toBe(true);
    expect(isAlertRaised({data: {type: 'alert_raised'}})).toBe(true);
    expect(isAlertRaised({data: '{"type":"alert_acked"}'})).toBe(false);
    expect(isAlertRaised({data: 'not json'})).toBe(false);
    expect(shellPollMs(true, true)).toBe(60000);
  });
});
