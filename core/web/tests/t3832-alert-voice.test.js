// T-3832 (owner 17 Nov 2026: "we should not sound generic, it is becoming difficult to understand what alert sound is
// coming"): a short spoken line and a distinct tone per family of alert, said as one line when several arrive together,
// your trades first, a trade or system alert repeated while unacknowledged, settings per browser, the browser's block said.
// Fails on the old code: alert-voice.js did not exist and every alert played a siren / coins / chime with no words.
// Fixed alerts, fixed clock; AudioContext and speechSynthesis are fakes: no real sound, no sleeps.
import {describe, expect, it} from 'vitest';
import {
  DEFAULT_VOICE_PREFS, FAMILY_ORDER, FAMILY_TONES, IDEA_QUEUE_MAX, REPEAT_MAX, REPEAT_MS, SPEAKER_FAMILIES_BEYOND_ACT_NOW, VOICE_PREFS_KEY,
  boundIdeas, createAlertVoice, drainVoice, dueRepeat as dueRepeatIn, familyOf, groupLine, loadVoicePrefs, noteRepeat, pickVoice, readVoicePrefs, REPEATING_TRADE_EVENTS, repeatsWhileOpen,
  sampleLine, saveVoicePrefs, speakerEffects, speechAllowed, spokenContract, spokenLine, toneSeconds,
} from '../components/alerts-global/alert-voice';
import {evaluate} from '../components/alerts-global/model';

const NOW = Date.parse('2026-11-17T05:00:00Z');   // 10:30 IST
// the shell's served market state on this fixed day (GET /api/ideas/session/mode): in session at NOW (10:30 IST), same day
const DAY = {date: '2026-11-17', state: 'OPEN', verified: true, segments: {CM_CAS: {continuous: ['09:15', '15:15']}, FO: {continuous: ['09:15', '15:40']}}};
const LIVE = {mode: 'LIVE', schedule: DAY};
// a repeat is judged against the served state; these older cases run on the in-session day
const dueRepeat = (repeats, now, isOpen, held = [], session = LIVE) => dueRepeatIn(repeats, now, isOpen, held, session);
const stop = {id: 'stop', event: 'STOP_HIT', severity: 'critical', tradingsymbol: 'NIFTY26NOV25200CE', isNew: true, sound: 'siren', visual: 'flash'};
const target = {id: 't1', event: 'TARGET_HIT', level: 1, severity: 'good', tradingsymbol: 'PAGEIND26NOV32000CE', symbol: 'PAGEIND', isNew: true, sound: 'coins', visual: 'flash'};
const ready = (id, ts, rank = 1) => ({id, event: 'READY_VERIFIED', everyEvent: true, verified: true, rank, tradingsymbol: ts, firedAt: NOW, isNew: true, sound: 'double', visual: 'flash'});
const ADVICE = /\b(buy|sell|exit now|take it|enter)\b/i;
const words = (s) => s.split(/\s+/).filter(Boolean).length;

describe('the spoken line: what and which, as a trader says it', () => {
  it('names the event and the contract, and nothing else', () => {
    expect(spokenLine(stop)).toBe('Stop hit. NIFTY 25200 call.');
    expect(spokenLine(target)).toBe('Target one reached. PAGEIND 32000 call.');
    expect(spokenLine(ready('a', 'MIDCPNIFTY26NOV14375CE'))).toBe('New idea ready. Midcap NIFTY 14375 call.');
    expect(spokenLine({event: 'PLAN_EXIT_NEAR', tradingsymbol: 'NIFTY26N1725200CE'})).toBe('Exit time near. NIFTY 25200 call.');
    expect(spokenLine({event: 'KITE_LOGIN'})).toBe('Kite login needed.');
    expect(spokenLine({event: 'STOP_HIT', type: 'TRAILING_STOP_HIT', tradingsymbol: 'BANKNIFTY26NOV61800PE'})).toBe('Trailing stop hit. Bank NIFTY 61800 put.');
    expect(spokenLine({event: 'TARGET_HIT', tradingsymbol: 'BANKNIFTY27JANFUT'})).toBe('Target reached. Bank NIFTY future.');
    expect(spokenLine({event: 'SERVICE_DOWN', service: {service: 'market-data', label: 'Market data'}})).toBe('Service down. Market data.');
    expect(spokenLine({event: 'CAPTURE_LOSS', capture: {symbol_count: 4, minutes: 3}})).toBe('Live data gap.');   // no figure from the block
  });
  it('reads a display name when the alert has no Kite symbol, and a bare stock symbol', () => {
    expect(spokenContract({symbol: 'NIFTY 17th w NOV 25000 CE'})).toBe('NIFTY 25000 call');
    expect(spokenContract({symbol: 'MAHABANK'})).toBe('MAHABANK');
    expect(spokenContract({symbol: 'Stop reached at 184.50'})).toBe('');   // a sentence with a price is never read out
  });
  it('says the expiry only when you hold two contracts that differ only by it', () => {
    const e = {event: 'STOP_HIT', tradingsymbol: 'NIFTY26N1725200CE'};
    expect(spokenContract(e, ['NIFTY26N1725200CE', 'NIFTY26NOV25300CE'])).toBe('NIFTY 25200 call');
    expect(spokenContract(e, ['NIFTY26N1725200CE', 'NIFTY26NOV25200CE'])).toBe('NIFTY 17 November 25200 call');
    expect(spokenContract({tradingsymbol: 'NIFTY26NOV25200CE'}, ['NIFTY26N1725200CE'])).toBe('NIFTY November 25200 call');
  });
  it('never says undefined, null or NaN, never advice, never a price, about eight words at most', () => {
    const kinds = ['STOP_HIT', 'STOP_APPROACHING', 'EARLY_EXIT_WARNING', 'TARGET_HIT', 'TARGET_APPROACHING', 'TRAIL_PROFIT', 'QUOTE_STALE',
      'PLAN_EXIT_REACHED', 'PLAN_EXIT_NEAR', 'PLAN_EXIT_OVERDUE', 'TIME_EXIT', 'EXPIRY_EXIT', 'WATCH_LOST', 'MONITORING_FAILED', 'APPROACHING',
      'NEW_IDEA', 'ENTRY_REACHED', 'READY_VERIFIED', 'ENTRY_AGAINST_EVIDENCE', 'SERVICE_DOWN', 'CAPTURE_LOSS', 'BACKUP_DRIVE_MISSING',
      'KITE_LOGIN', 'HARD_TO_EXIT', 'STOP_PRICE_DOUBT', 'PULLBACK_READ', 'SOMETHING_NEW'];
    for (const event of kinds) {
      for (const e of [{event}, {event, tradingsymbol: 'MIDCPNIFTY26NOV14375CE', symbol: undefined, level: null},
        {event, tradingsymbol: '', symbol: null, service: {}}, {event, text: 'NIFTY: stop 184.00 · LTP 182.40', symbol: 'Stop at 184.50'}]) {
        const line = spokenLine(e);
        expect(line, event).not.toMatch(/undefined|null|NaN|\[object/);
        expect(line, event).not.toMatch(ADVICE);
        expect(line, event).not.toMatch(/184|182/);
        expect(words(line), `${event}: ${line}`).toBeLessThanOrEqual(8);
      }
    }
  });
});

describe('families and what reaches the speaker', () => {
  it('maps every alert to one family', () => {
    expect(familyOf(stop)).toBe('trade');
    expect(familyOf(target)).toBe('trade');
    expect(familyOf({event: 'WATCH_LOST', severity: 'warn'})).toBe('trade');      // your positions are not watched: your trades
    expect(familyOf(ready('r', 'X'))).toBe('idea');
    expect(familyOf({event: 'NEW_IDEA', everyEvent: true})).toBe('watch');          // not verified: a watch-level change
    expect(familyOf({event: 'READY_VERIFIED', everyEvent: true, verified: true, lapsed: true})).toBe('watch');
    expect(familyOf({event: 'IDEA_GROUP', flow: 'group', members: [{verified: true}]})).toBe('idea');
    expect(familyOf({event: 'TARGET_APPROACHING', severity: 'good'})).toBe('watch');
    expect(familyOf({event: 'SERVICE_DOWN', severity: 'critical', service: {}})).toBe('system');
    expect(familyOf({event: 'CAPTURE_LOSS', severity: 'warn', capture: {}})).toBe('system');
    expect(FAMILY_ORDER).toEqual(['trade', 'system', 'idea', 'watch']);
  });
  it('act now reaches the speaker; owner 17 Nov: a service down and lost live data too; a watch change stays silent', () => {
    expect(SPEAKER_FAMILIES_BEYOND_ACT_NOW).toEqual(['system']);
    const svc = {id: 'svc', event: 'SERVICE_DOWN', severity: 'critical', service: {service: 'ideas'}, isNew: true, sound: 'siren', visual: 'flash'};
    const cap = {id: 'cap', event: 'CAPTURE_LOSS', severity: 'warn', capture: {}, isNew: true, sound: 'consider', visual: 'static'};
    const near = {id: 'near', event: 'STOP_APPROACHING', severity: 'warn', isNew: true, sound: 'siren', visual: 'flash'};
    const idea = {id: 'new', event: 'NEW_IDEA', everyEvent: true, verified: false, isNew: true, sound: 'chime', visual: 'flash'};
    expect(speakerEffects([stop, svc, cap, near, idea]).map(e => e.id)).toEqual(['stop', 'svc', 'cap']);   // old: ['stop']
    expect(speakerEffects([near, idea], ['system', 'watch']).map(e => e.id)).toEqual(['near', 'new']);      // the one line, turned on
  });
  it('a real service-down alert from the payload reaches the speaker', () => {
    const monitor = {alerts: [{event_id: 'S1', alert_key: 'S1', event_type: 'SERVICE_DOWN', tier: 'critical', event_at: new Date(NOW - 5000).toISOString(),
      title: 'Ideas service down', service: {service: 'ideas', label: 'Ideas'}}], active: []};
    const {effects} = evaluate({monitor, now: NOW});
    expect(speakerEffects(effects).map(e => [e.id, familyOf(e), spokenLine(e)])).toEqual([['S1', 'system', 'Service down. Ideas.']]);
  });
});

describe('several together are said as one line', () => {
  it('counts and names the first', () => {
    const ideas = [ready('a', 'MIDCPNIFTY26NOV14375CE', 9), ready('b', 'NIFTY26NOV25000CE'), ready('c', 'SBIN26NOV800PE'), ready('d', 'TCS26NOV4000CE')];
    expect(groupLine('idea', ideas)).toBe('Four new ideas ready. First: Midcap NIFTY 14375 call.');
    expect(groupLine('trade', [stop, target])).toBe('Two alerts on your trades. First: Stop hit. NIFTY 25200 call.');
    expect(groupLine('idea', [{event: 'IDEA_GROUP', flow: 'group', members: [{id: 1, verified: true}, {id: 2}, {id: 3}]}])).toBe('Three new ideas ready.');
    expect(groupLine('trade', [])).toBe('');
  });
});

const queues = (pending, rings = []) => ({pending: new Map(pending.map((e) => [e.id, {eff: e, at: NOW}])), rings: new Map(rings.map((e) => [e.id, e]))});
const pass = (q, over = {}) => {
  const said = [];
  const out = drainVoice(q, {fired: new Set(), isAcked: () => false, muted: false, now: NOW, freshMs: 600000,
    say: (u, interrupt) => { said.push([u.family, u.text, interrupt]); return true; }, ...over});
  return {...out, said};
};

describe('order, interruption, bound, settings, mute and no backlog', () => {
  it('your trades first, then system, then ideas, one family per pass', () => {
    const svc = {id: 'svc', event: 'SERVICE_DOWN', severity: 'critical', service: {label: 'Ideas'}};
    const q = queues([svc, stop], [ready('a', 'MIDCPNIFTY26NOV14375CE')]);
    expect(pass(q).said).toEqual([['trade', 'Stop hit. NIFTY 25200 call.', false]]);
    expect(pass(q).said).toEqual([['system', 'Service down. Ideas.', false]]);
    expect(pass(q).said).toEqual([['idea', 'New idea ready. Midcap NIFTY 14375 call.', false]]);
    expect(pass(q).said).toEqual([]);
  });
  it('an idea line waits while another plays; a trade line interrupts any other family, never a trade line', () => {
    const q = queues([], [ready('a', 'MIDCPNIFTY26NOV14375CE')]);
    expect(pass(q, {playing: 'system'}).said).toEqual([]);
    expect(q.rings.size).toBe(1);
    const t = queues([stop]);
    expect(pass(t, {playing: 'idea'}).said).toEqual([['trade', 'Stop hit. NIFTY 25200 call.', true]]);
    const t2 = queues([stop]);
    expect(pass(t2, {playing: 'trade'}).said).toEqual([]);
    expect(t2.pending.size).toBe(1);                                  // waits its turn, never dropped
  });
  it('the idea queue is bounded; your trades never are', () => {
    const rings = new Map(Array.from({length: IDEA_QUEUE_MAX + 5}, (_, i) => [`i${i}`, {...ready(`i${i}`, 'X'), firedAt: NOW + i}]));
    expect(boundIdeas(rings)).toEqual(['i0', 'i1', 'i2', 'i3', 'i4']);
    expect(rings.size).toBe(IDEA_QUEUE_MAX);
    const q = queues(Array.from({length: 50}, (_, i) => ({...stop, id: `s${i}`})));
    const {said} = pass(q);
    expect(said[0][1]).toBe('50 alerts on your trades. First: Stop hit. NIFTY 25200 call.');
  });
  it('a family switched off is handled silently; voice off still plays its tone', () => {
    const prefs = readVoicePrefs({families: {idea: {tone: false, voice: false}}});
    const q = queues([], [ready('a', 'X')]), fired = new Set();
    expect(pass(q, {prefs, fired}).said).toEqual([]);
    expect(fired.has('a')).toBe(true);
    expect(pass(queues([], [ready('b', 'X')]), {prefs: readVoicePrefs({voice: false})}).said).toHaveLength(1);
  });
  it('muted, acknowledged or handled in another tab: nothing is said', () => {
    expect(pass(queues([stop]), {muted: true}).said).toEqual([]);
    expect(pass(queues([stop]), {isAcked: () => true}).said).toEqual([]);
    expect(pass(queues([stop]), {fired: new Set(['stop'])}).said).toEqual([]);
  });
  it('after the unlock click only what still needs you is said: no backlog of old lines, a late critical trade still is', () => {
    const old = (e, ms) => ({...e, firedAt: NOW - ms});
    const q = {pending: new Map([['stop', {eff: stop, at: NOW - 900000}], ['t1', {eff: target, at: NOW - 900000}]]),
      rings: new Map(['a', 'b', 'c'].map((id) => [id, old(ready(id, 'SBIN26NOV800PE'), 900000)]))};
    const {said} = pass(q);
    expect(said).toEqual([['trade', 'Stop hit. NIFTY 25200 call.', false]]);   // the critical stop only, said once
    expect(pass(q).said).toEqual([]);
    expect(q.rings.size + q.pending.size).toBe(0);
  });
  it('a line the speaker refuses stays queued and unhandled', () => {
    const q = queues([stop]), fired = new Set();
    expect(pass(q, {say: () => false, fired}).said).toEqual([]);
    expect([q.pending.has('stop'), fired.has('stop')]).toEqual([true, false]);
  });
});

describe('repeat: a trade or system alert left unacknowledged, nothing else', () => {
  it('says it again after the interval, a bounded number of times, and stops once acknowledged', () => {
    const repeats = new Map();
    noteRepeat(repeats, {family: 'idea', effects: [ready('a', 'X')]}, NOW);
    expect(repeats.size).toBe(0);                                      // ideas never repeat
    noteRepeat(repeats, {family: 'trade', effects: [stop]}, NOW);
    noteRepeat(repeats, {family: 'system', effects: [{id: 'svc', event: 'SERVICE_DOWN', service: {label: 'Ideas'}}]}, NOW);
    const open = new Set(['stop', 'svc']);
    expect(dueRepeat(repeats, NOW + REPEAT_MS - 1, (id) => open.has(id))).toBeNull();
    expect(dueRepeat(repeats, NOW + REPEAT_MS, (id) => open.has(id)).text).toBe('Stop hit. NIFTY 25200 call.');   // trade first
    expect(dueRepeat(repeats, NOW + REPEAT_MS, (id) => open.has(id)).text).toBe('Service down. Ideas.');
    let n = 1;
    for (let k = 2; k <= REPEAT_MAX + 3; k += 1) if (dueRepeat(repeats, NOW + k * REPEAT_MS, (id) => id === 'stop')) n += 1;
    expect(n).toBe(REPEAT_MAX);
    const again = new Map();
    noteRepeat(again, {family: 'trade', effects: [stop]}, NOW);
    expect(dueRepeat(again, NOW + REPEAT_MS, () => false)).toBeNull();   // acknowledged: never again
    expect(again.size).toBe(0);
  });
});

describe('repeat: only an alert that protects money is said again (owner report 19 Nov 2026: a target hit said five times)', () => {
  const trade = (id, event, extra = {}) => ({id, event, tradingsymbol: 'BANKNIFTY26JANFUT', ...extra});
  const open = () => true;
  it('a target hit is said once: never due for a repeat, however long it stays unacknowledged', () => {
    for (const event of ['TARGET_HIT', 'TARGET_3_HIT']) {
      const repeats = new Map();
      noteRepeat(repeats, {family: 'trade', effects: [trade('t3', event, {level: 3})]}, NOW);
      expect(repeats.size).toBe(0);
      for (let k = 1; k <= REPEAT_MAX + 2; k += 1) expect(dueRepeat(repeats, NOW + k * REPEAT_MS, open)).toBeNull();
    }
  });
  it('a stop hit and a trailing stop hit still repeat, at most REPEAT_MAX times', () => {
    for (const e of [trade('s1', 'STOP_HIT', {severity: 'critical'}), trade('s2', 'STOP_HIT', {type: 'TRAILING_STOP_HIT', severity: 'critical'})]) {
      const repeats = new Map();
      noteRepeat(repeats, {family: 'trade', effects: [e]}, NOW);
      expect(dueRepeat(repeats, NOW + REPEAT_MS - 1, open)).toBeNull();
      let n = 0;
      for (let k = 1; k <= REPEAT_MAX + 3; k += 1) if (dueRepeat(repeats, NOW + k * REPEAT_MS, open)) n += 1;
      expect(n).toBe(REPEAT_MAX);
    }
  });
  it('a target and a stop in one line: only the stop is kept for a repeat', () => {
    const repeats = new Map();
    noteRepeat(repeats, {family: 'trade', effects: [trade('t3', 'TARGET_HIT', {level: 3}), stop]}, NOW);
    expect([...repeats.keys()]).toEqual(['stop']);
    expect(dueRepeat(repeats, NOW + REPEAT_MS, open).text).toBe('Stop hit. NIFTY 25200 call.');
  });
  it('the rule: money protection and system health repeat; good news and information are said once', () => {
    // STOP_APPROACHING and HARD_TO_EXIT are the silent watch family today (familyOf), so they are never said, repeat or not
    for (const event of REPEATING_TRADE_EVENTS) expect(repeatsWhileOpen(trade('x', event)), event).toBe(familyOf(trade('x', event)) === 'trade');
    for (const event of ['STOP_HIT', 'PLAN_EXIT_REACHED', 'PLAN_EXIT_OVERDUE', 'TIME_EXIT', 'EXPIRY_EXIT', 'WATCH_LOST']) expect(repeatsWhileOpen(trade('x', event)), event).toBe(true);
    for (const event of ['STOP_HIT', 'STOP_APPROACHING', 'PLAN_EXIT_REACHED', 'HARD_TO_EXIT']) expect(REPEATING_TRADE_EVENTS.has(event)).toBe(true);
    for (const event of ['TARGET_HIT', 'TARGET_APPROACHING', 'TRAIL_PROFIT', 'POSITION_ADDED', 'ENTRY_DETECTED', 'USER_STOP_MOVED',
      'EARLY_EXIT_WARNING', 'PLAN_EXIT_NEAR', 'ENTRY_AGAINST_EVIDENCE']) expect(repeatsWhileOpen(trade('x', event)), event).toBe(false);
    for (const event of ['SERVICE_DOWN', 'CAPTURE_LOSS', 'KITE_LOGIN']) expect(repeatsWhileOpen({id: 'y', event}), event).toBe(true);
  });
});

describe('tones: one per family, told apart by rhythm and contour, short and gentle', () => {
  it('each under 700 ms, levels at most 0.9, every family its own pattern', () => {
    const shape = (f) => {
      const n = FAMILY_TONES[f].notes;
      const contour = n.slice(1).map((x, i) => ({'-1': '-', 0: '0', 1: '1'}[Math.sign(x[0] - n[i][0])])).join('');
      return `${n.length}:${contour}`;
    };
    for (const f of FAMILY_ORDER) {
      expect(toneSeconds(f), f).toBeLessThan(0.7);
      expect(FAMILY_TONES[f].level).toBeLessThanOrEqual(0.9);
    }
    expect(new Set(FAMILY_ORDER.map(shape)).size).toBe(4);
    expect(shape('trade')).toMatch(/^6:--1--$/);                   // three falling, twice
    expect(shape('idea')).toBe('2:1');                             // two rising
    expect(shape('watch')).toBe('1:');                             // one note
    expect(shape('system')).toBe('2:0');                           // two at one pitch
  });
});

function fakes({running = true} = {}) {
  const log = {notes: [], spoken: [], cancels: 0};
  const param = () => ({value: 0, setValueAtTime() {}, linearRampToValueAtTime() {}});
  const ac = {state: running ? 'running' : 'suspended', currentTime: 0, destination: {},
    createGain: () => ({gain: param(), connect() {}}),
    createOscillator() { const o = {frequency: {value: 0}, connect() {}, start() {}, stop() {}}; log.notes.push(o); return o; }};
  const speech = {speaking: false, pending: false, getVoices: () => [{name: 'US', lang: 'en-US'}, {name: 'Heera', lang: 'en-IN'}],
    speak(u) { log.spoken.push(u); }, cancel() { log.cancels += 1; }};
  class Utterance { constructor(text) { this.text = text; } }
  let t = NOW;
  const later = [];
  const voice = createAlertVoice({audio: () => ac, speech, Utterance, prefs: () => readVoicePrefs(null), now: () => t, later: (fn) => later.push(fn)});
  return {voice, log, later, tick: (ms) => { t += ms; }};
}

describe('the player: tone first, then the words, with the chosen voice', () => {
  it('plays the family tone, then speaks with an Indian English voice by default', () => {
    const {voice, log, later} = fakes();
    expect(voice.say({family: 'trade', text: 'Stop hit. NIFTY 25200 call.'})).toBe(true);
    expect(log.notes).toHaveLength(FAMILY_TONES.trade.notes.length);
    expect(log.spoken).toHaveLength(0);                            // the words wait for the tone
    later.forEach((fn) => fn());
    expect(log.spoken.map((u) => [u.text, u.voice.name])).toEqual([['Stop hit. NIFTY 25200 call.', 'Heera']]);
    expect(voice.playing()).toBe('trade');
  });
  it('respects the settings: voice off, a family off, the volume, a picked voice', () => {
    const {voice, log, later} = fakes();
    voice.say({family: 'watch', text: 'Target near.'});            // watch: tone only by default
    later.splice(0).forEach((fn) => fn());
    expect([log.notes.length, log.spoken.length]).toEqual([1, 0]);
    voice.say({family: 'idea', text: 'x'}, false, readVoicePrefs({tones: false, volume: 0.3, voiceName: 'US'}));
    expect(log.spoken.at(-1)).toMatchObject({text: 'x', volume: 0.3});
    expect(log.spoken.at(-1).voice.name).toBe('US');
  });
  it('a sample plays tone and sample line whatever the family setting', () => {
    const {voice, log, later} = fakes();
    voice.sample('watch', readVoicePrefs({families: {watch: {tone: false, voice: false}}}));
    later.forEach((fn) => fn());
    expect(log.notes.length).toBeGreaterThan(0);
    expect(log.spoken.map((u) => u.text)).toEqual([sampleLine('watch')]);
    expect(FAMILY_ORDER.map(sampleLine)).toEqual(['Sample. Stop hit. NIFTY 25200 call.', 'Sample. Kite login needed.', 'Sample. New idea ready. Midcap NIFTY 14375 call.', 'Sample. Target near. Bank NIFTY 61800 call.']);   // every sample says it is one (owner 17 Nov)
  });
  it('blocked audio plays no tone; the words still follow', () => {
    const {voice, log} = fakes({running: false});
    expect(voice.say({family: 'idea', text: 'New idea ready.'})).toBe(true);
    expect([log.notes.length, log.spoken.length]).toEqual([0, 1]);
  });
  it('pickVoice: saved name, then en-IN, then English, then the browser default', () => {
    const v = [{name: 'A', lang: 'hi-IN'}, {name: 'B', lang: 'en-GB'}, {name: 'C', lang: 'en_IN'}];
    expect(pickVoice(v, 'B').name).toBe('B');
    expect(pickVoice(v).name).toBe('C');
    expect(pickVoice(v.slice(0, 2)).name).toBe('B');
    expect(pickVoice([{name: 'A', lang: 'hi-IN'}])).toBeNull();
  });
});

describe('the blocked state and the settings store', () => {
  it('speech is allowed only after a click or key on the page (sticky activation); no API: allowed', () => {
    expect(speechAllowed({userActivation: {hasBeenActive: false}})).toBe(false);
    expect(speechAllowed({userActivation: {hasBeenActive: true}})).toBe(true);
    expect(speechAllowed({})).toBe(true);
  });
  it('defaults: tones on, voice on for trades, ideas and system, off for watch; broken values never turn a family off', () => {
    expect(readVoicePrefs('not json')).toEqual(readVoicePrefs(null));
    const d = readVoicePrefs(null);
    expect([d.voice, d.tones, d.volume]).toEqual([true, true, DEFAULT_VOICE_PREFS.volume]);
    expect(Object.fromEntries(FAMILY_ORDER.map((f) => [f, [d.families[f].tone, d.families[f].voice]])))
      .toEqual({trade: [true, true], system: [true, true], idea: [true, true], watch: [true, false]});
    expect(readVoicePrefs({volume: 7, families: {trade: {voice: 'no'}}})).toMatchObject({volume: 1, families: {trade: {voice: true}}});
  });
  it('remembered per browser under its own key, so the sound on / off button never wipes it', () => {
    const m = new Map(), store = {getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v)};
    saveVoicePrefs(store, {...readVoicePrefs(null), voiceName: 'Heera', families: {...readVoicePrefs(null).families, idea: {tone: true, voice: false}}});
    expect(VOICE_PREFS_KEY).not.toBe('mia-fx-prefs');
    expect(loadVoicePrefs(store)).toMatchObject({voiceName: 'Heera', families: {idea: {tone: true, voice: false}}});
    expect(loadVoicePrefs({getItem: () => { throw new Error('blocked'); }})).toEqual(readVoicePrefs(null));
  });
});

describe('settings rows on System > Chrome notifications', () => {
  it('one row per family; watch says it is silent today and stays off; samples are the real lines', async () => {
    const {familyRows, SILENT_TODAY, DESKTOP_ONLY} = await import('../components/alerts-global/SoundSettings.jsx');
    const rows = familyRows(null);
    expect(rows.map((r) => [r.family, r.sounds, r.tone, r.voice, r.value])).toEqual([
      ['trade', true, true, true, 'Tone and voice'], ['system', true, true, true, 'Tone and voice'], ['idea', true, true, true, 'Tone and voice'],
      ['watch', false, false, false, 'Silent today']]);
    expect(rows.find((r) => r.family === 'watch').sentence).toBe(SILENT_TODAY);
    expect(familyRows({families: {trade: {voice: false}}})[0]).toMatchObject({tone: true, voice: false, value: 'Tone only'});
    for (const s of [SILENT_TODAY, DESKTOP_ONLY, ...rows.map((r) => r.sentence)]) expect(s.length).toBeLessThan(100);
  });
  it('renders the blocked state with its one click, and a sample button per family', async () => {
    const {renderToStaticMarkup} = await import('react-dom/server');
    const {createElement} = await import('react');
    const {SoundSettings} = await import('../components/alerts-global/SoundSettings.jsx');
    const html = renderToStaticMarkup(createElement(SoundSettings));
    expect(html).toContain('data-state="blocked"');
    expect(html).toMatch(/The browser blocks alert sound and voice until one click on the page\.[\s\S]*Blocked[\s\S]*data-action="sound-allow"[^>]*>Allow sound</);
    expect(html.match(/>Play a sample</g)).toHaveLength(4);
    expect(html).toMatch(/Silent today[\s\S]*data-family="watch" data-sounds="false"/);
    expect(html.match(/type="checkbox"/g)).toHaveLength(2 * 3 + 2);   // tone + voice for the three families that sound, voice + tones
  });
  it('a sample goes through the app\'s one audio (the hook\'s handler); none attached: not played', async () => {
    const {createSoundToggle} = await import('../components/alerts-global/sound-toggle.js');
    const t = createSoundToggle(), asked = [];
    expect(await t.sample('idea')).toBe(false);
    const detach = t.attach(() => {}, async (f) => { asked.push(f); return true; });
    expect(await t.sample('idea')).toBe(true);
    detach();
    expect(await t.sample('trade')).toBe(false);
    expect(asked).toEqual(['idea']);
  });
});
