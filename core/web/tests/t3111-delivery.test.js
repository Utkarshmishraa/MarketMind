// T-3111: the remaining delivery losses of the 6 Nov review: a critical sound lost on reload, a hidden never-clicked Desk tab
// owning sound, "not being watched" silent in the shell, a half-dead stream, a tab left open across a release; and the
// words: nothing is called "shown", the day's story, MONITORING_FAILED naming unreadable rules.
import {describe, expect, it, vi} from 'vitest';
import {BUILD_NOTICE, buildChanged, buildPlan, loadedBuild} from '@/lib/build-watch';
import {soundsToPlay, handledIds} from '@/components/alerts-global/model';
import {createShellSound} from '@/components/alerts-global/coordinator';
import fx from '@/components/alerts-global/fx';

const V = require('../lib/desk-logic/desk-view.js');
const REVIEW = require('../lib/desk-logic/desk-review.js');
const deskPoll = require('../lib/desk-logic/desk-poll.js');

describe('sound', () => {
  it('a critical sound waiting for the audio unlock is not handled yet: a reload still sounds it', () => {
    const e = {id: 'a1', isNew: true, visual: 'flash', severity: 'critical', sound: 'siren'};
    expect(handledIds([e], new Map(), new Map())).toEqual(['a1']);
    expect(handledIds([e], new Map(), new Map([['a1', {eff: e}]]))).toEqual([]);   // old code: written as fired before it played
  });
  it('a stale price and a failed monitoring pass sound in the shell', () => {
    const effect = (event, sound) => ({id: event, event, isNew: true, sound});
    expect(soundsToPlay([effect('QUOTE_STALE', 'consider'), effect('MONITORING_FAILED', 'consider')]).map(e => e.id))
      .toEqual(['QUOTE_STALE', 'MONITORING_FAILED']);   // old code: marked handled with no sound
    expect(fx.TONES.consider).toBeTruthy();
  });
  it('a tab whose audio runs owns sound before a hidden Desk tab nobody clicked', () => {
    const now = 1000;
    const desk = {id: 'desk', seen: now, desk: true, focusedAt: 5, audio: false};
    const page = {id: 'page', seen: now, desk: false, focusedAt: 1, audio: true};
    expect(fx.electSoundOwner([desk, page], now)).toBe('page');   // old code: 'desk', and the visible tab stayed silent
    expect(fx.electSoundOwner([{...desk, audio: true}, page], now)).toBe('desk');
    expect(fx.electSoundOwner([desk, {...page, audio: false}], now)).toBe('desk');   // nobody can sound: the old order
  });
  it('the election runs again when this tab\'s audio starts', () => {
    const items = new Map();
    const storage = {get length() { return items.size; }, key: i => [...items.keys()][i], getItem: k => items.get(k) ?? null,
      setItem: (k, v) => items.set(k, v), removeItem: k => items.delete(k)};
    let audio = false;
    storage.setItem(`${fx.OWNER_PREFIX}desk`, JSON.stringify({id: 'desk', seen: 1000, desk: true, focusedAt: 9, audio: false}));
    const tab = createShellSound({storage, now: () => 1000, id: 'tab', audioReady: () => audio});
    tab.start();
    expect(tab.isOwner()).toBe(false);
    audio = true;
    tab.tick();
    expect(tab.isOwner()).toBe(true);
  });
});

describe('stream silence', () => {
  function harness() {
    const made = [], timers = new Map();
    let n = 0;
    class ES {
      constructor(url) { this.url = url; this.readyState = 0; this.listeners = {}; made.push(this); }
      addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
      emit(type) { (this.listeners[type] || []).forEach(fn => fn({data: '{}'})); }
      close() { this.readyState = 2; this.closed = true; }
    }
    const env = {EventSource: ES, silenceMs: 45000, onHealth: vi.fn(),
      setTimeout: (fn, ms) => { timers.set(++n, {fn, ms}); return n; }, clearTimeout: id => timers.delete(id)};
    const fire = (ms) => { for (const [id, t] of [...timers]) if (t.ms === ms) { timers.delete(id); t.fn(); } };
    return {made, env, fire, timers};
  }
  it('a connection with no frame for the limit is closed and opened again', () => {
    const h = harness();
    const events = deskPoll.createEvents(h.env);
    events.on('change', () => {});
    const first = h.made[0];
    first.readyState = 1; first.onopen({});
    h.fire(45000);
    expect(first.closed).toBe(true);   // old code: no timeout: a half-dead stream read as open for ever
    expect(h.env.onHealth).toHaveBeenLastCalledWith(false);
    h.fire(3000);
    expect(h.made).toHaveLength(2);
  });
  it('a heartbeat frame keeps a quiet connection', () => {
    const h = harness();
    deskPoll.createEvents(h.env).on('change', () => {});
    const first = h.made[0];
    first.readyState = 1; first.onopen({});
    const armed = [...h.timers.keys()];
    first.emit('heartbeat');
    expect([...h.timers.keys()]).not.toEqual(armed);   // re-armed
    expect(first.closed).toBeUndefined();
  });
});

describe('a release while a tab is open', () => {
  it('the first readable build is the one the tab loaded with', () => {
    expect(loadedBuild('', 'not read yet')).toBe('');
    expect(loadedBuild('', 'abc1234')).toBe('abc1234');
    expect(loadedBuild('abc1234', 'def5678')).toBe('abc1234');
  });
  it('only a readable, different build is a change', () => {
    expect(buildChanged('abc1234', 'def5678')).toBe(true);
    expect(buildChanged('abc1234', 'abc1234')).toBe(false);
    expect(buildChanged('abc1234', undefined)).toBe(false);
    expect(buildChanged('', 'def5678')).toBe(false);
  });
  it('a hidden tab with no sound reloads; a visible tab or one that can sound says so instead', () => {
    expect(buildPlan({changed: true, hidden: true, audioRunning: false})).toBe('reload');
    expect(buildPlan({changed: true, hidden: false, audioRunning: false})).toBe('notice');
    expect(buildPlan({changed: true, hidden: true, audioRunning: true})).toBe('notice');
    expect(buildPlan({changed: false, hidden: true, audioRunning: false})).toBe('none');
    expect(BUILD_NOTICE.line).toMatch(/old alert rules/);
  });
});

describe('words', () => {
  it('no alert is called shown: a Desk model listing a row is no proof a person saw it', () => {
    const lanes = [{id: 'decide', cappedEvents: [9], rows: [{kind: 'idea', src: {event_id: 'x'}}]}];
    const rows = [{alerts: [{tier: 'critical', ids: ['c1']}, {tier: 'action', ids: ['a1']}]}];
    expect(V.displayMarks({lanes, rows, flood: null})).toEqual({collapsed: [], capped: ['9']});
    expect(V.displayMarks({lanes, rows, flood: {groups: []}})).toEqual({collapsed: ['a1'], capped: ['9']});
    const row = {event_at: '2026-11-06T05:00:00Z', tier: 'action', event_type: 'NEW_IDEA', name: 'X', summary: 's', acked: true};
    const text = JSON.stringify(REVIEW.alertsView({count: 1, items: [row, {...row, acked: false}]}, null));
    expect(text).toMatch(/seen/);
    expect(text).toMatch(/no one marked it seen/);
    expect(text).not.toMatch(/[Ss]hown/);
  });
  it('the day\'s story: what fired, what it did on paper (labelled), why it was held', () => {
    const view = REVIEW.dayStoryView({ledger_built_at: null, ideas: [{contract: 'X NOV 100 CE', fired: [{kind: 'NEW_IDEA', at: '2026-11-06T04:30:00Z'}],
      paper: {status: 'CLOSED', last_event: 'TARGET_3_HIT', net_r: null}, held: {ready: false, words: 'idea type not proven on paper', reason: 'Not proven yet'}}]});
    const row = view.blocks[0].rows[0];
    expect(row[0]).toBe('10:00');
    expect(row[1]).toBe('X NOV 100 CE');
    expect(row[3]).toMatch(/\(paper\)$/);
    expect(row[4]).toBe('idea type not proven on paper');
    expect(view.status).toMatch(/simulated/);
    expect(REVIEW.dayStoryView({ideas: []}).blocks[0].t).toBe('empty');
  });
});
