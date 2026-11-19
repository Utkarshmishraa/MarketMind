// Owner 19 Nov 2026 (the market state rule, ./alert-session.js) together with the notice rules of T-4239 (chrome-notify.js): a Chrome
// notice obeys BOTH. A takeable idea notifies only when the server says it is live (notice.live) AND the market is open; a protective
// trade alert (stop, plan exit ...) only while the market is open, and its renotify repeats the same; system health at any hour; a
// market state not known yet shows nothing and marks nothing (the alert is judged again when the schedule arrives). Fixed clock, mocked
// Notification; synthetic alerts.
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';

const NOW = Date.parse('2026-11-19T05:02:00Z');   // 10:32 IST
const AFTER = Date.parse('2026-11-19T13:38:00Z'); // 19:08 IST
const NOTICE = {dir: 1, rule: 'Opening range breakout', entry: 120, stop: 98, targets: [140], at: '2026-11-19T04:45:00Z', live: true, record: {state: 'none'}};
const idea = (over = {}) => ({id: 'r1', event: 'READY_VERIFIED', everyEvent: true, verified: true, severity: 'good', isNew: true, sound: 'double',
  visual: 'static', why: [], symbol: 'NIFTY26NOV25300CE', tradingsymbol: 'NIFTY26NOV25300CE', at: NOW - 1000, firedAt: NOW, notice: NOTICE, ...over});
const eff = (over = {}) => ({id: 'a1', event: 'STOP_HIT', severity: 'critical', symbol: 'NIFTY', isNew: true, visual: 'flash', sound: 'siren', why: [], at: NOW - 1000, positionId: '', category: '', ...over});
const down = (over = {}) => ({id: 'svc', event: 'SERVICE_DOWN', severity: 'critical', service: {service: 'market-data', label: 'Market data'}, isNew: true, visual: 'flash', sound: 'siren', why: [], at: NOW - 1000, ...over});

let shown, CN, store;
class FakeNotification {
  static get permission() { return 'granted'; }
  static requestPermission = vi.fn(async () => 'granted');
  constructor(title, opts) { this.title = title; this.opts = opts; this.close = vi.fn(); shown.push(this); }
}
const memory = () => { const m = new Map(); return {getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k)}; };

beforeEach(async () => {
  vi.resetModules();
  shown = [];
  store = memory();
  vi.stubGlobal('window', {localStorage: store, matchMedia: () => ({matches: false}), addEventListener() {}, removeEventListener() {}, focus: vi.fn(),
    dispatchEvent: vi.fn(), location: {pathname: '/home', assign: vi.fn(), origin: 'http://127.0.0.1:4000'}});
  vi.stubGlobal('Notification', FakeNotification);
  vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200})));
  CN = await import('../components/alerts-global/chrome-notify.js');
  store.setItem(CN.PREF_KEY, 'on');
});
afterEach(() => vi.unstubAllGlobals());
const ask = (effects, over = {}) => CN.offerToChrome(effects, {plays: true, readOnly: false, now: NOW, ...over});

describe('a Chrome notice obeys the notice rules and the market state together', () => {
  it('open: a live idea and a stop notify (the notice rules of T-4239 unchanged)', () => {
    ask([idea(), eff()], {market: 'open'});
    expect(shown.map((n) => n.opts.tag).sort()).toEqual(['a1', 'r1']);
  });
  it('open: an idea the server says is not live is still held back', () => {
    ask([idea({notice: {...NOTICE, live: false}})], {market: 'open'});
    expect(shown).toEqual([]);
  });
  it('closed: a live idea and a stop do not notify, system health does, and the quiet ones are recorded as handled', () => {
    const late = {at: AFTER - 1000, firedAt: AFTER};   // raised just now, in the evening
    ask([idea(late), eff(late), down(late)], {market: 'closed', now: AFTER});
    expect(shown.map((n) => n.opts.tag)).toEqual(['svc']);
    const sent = JSON.parse(store.getItem(CN.NOTIFIED_KEY)).ids;
    expect(sent).toEqual(expect.arrayContaining(['r1', 'a1', 'svc']));
  });
  it('unknown (owner: a silent stop is worse than one needless notice): a stop and system health notify once; the idea waits unmarked', () => {
    ask([idea(), eff(), down()], {market: 'unknown'});
    expect(shown.map((n) => n.opts.tag).sort()).toEqual(['a1', 'svc']);
    expect(JSON.parse(store.getItem(CN.NOTIFIED_KEY) || '{"ids":[]}').ids).not.toContain('r1');
    ask([idea(), eff(), down()], {market: 'open', now: NOW + 5000});
    expect(shown.map((n) => n.opts.tag).sort()).toEqual(['a1', 'r1', 'svc']);   // the idea now; the stop is not shown a second time
  });
  it('unknown: information and a takeable idea wait, a protective alert shows', () => {
    const target = eff({id: 't1', event: 'TARGET_HIT', severity: 'good', sound: 'coins'});
    ask([idea(), target, eff({id: 'p1', event: 'PLAN_EXIT_OVERDUE'})], {market: 'unknown'});
    expect(shown.map((n) => n.opts.tag)).toEqual(['p1']);
  });
  it('no state given at all behaves as unknown', () => {
    ask([eff(), idea()]);
    expect(shown.map((n) => n.opts.tag)).toEqual(['a1']);
  });
});

describe('the notice repeats follow the market state too', () => {
  it('a protective alert repeats only while the market is open; a system alert at any hour', async () => {
    const V = await import('../components/alerts-global/alert-voice.js');
    const stop = eff(), svc = down();
    const repeats = new Map([['a1', {plays: 0, next: NOW, day: '2026-11-19'}], ['svc', {plays: 0, next: NOW, day: '2026-11-19'}]]);
    expect(CN.dueRepeats(repeats, [stop, svc], AFTER, () => false, 'open').map((e) => e.id)).toEqual(['a1', 'svc']);
    expect(CN.dueRepeats(repeats, [stop, svc], AFTER, () => false, 'closed').map((e) => e.id)).toEqual(['svc']);
    expect(CN.dueRepeats(repeats, [stop, svc], AFTER, () => false, 'unknown').map((e) => e.id)).toEqual(['svc']);
    expect(CN.dueRepeats(repeats, [stop, svc], AFTER, () => false).map((e) => e.id)).toEqual(['svc']);   // no state: not open
    expect(repeats.has('a1')).toBe(true);   // paused, not lost
    expect(V.REPEAT_MAX).toBeGreaterThan(0);
  });
  it('an alert left from an earlier day never repeats in a later session', () => {
    const repeats = new Map([['a1', {plays: 0, next: 0, day: '2026-11-18'}]]);
    expect(CN.dueRepeats(repeats, [eff()], NOW, () => false, 'open')).toEqual([]);
    expect(repeats.size).toBe(0);
  });
  it('through offerToChrome: a stop shown while open renotifies, and nothing renotifies once the market is closed', async () => {
    const V = await import('../components/alerts-global/alert-voice.js');
    ask([eff()], {market: 'open'});
    expect(shown).toHaveLength(1);
    ask([{...eff(), isNew: false}], {market: 'open', now: NOW + V.REPEAT_MS});
    expect(shown).toHaveLength(2);
    expect(shown[1].opts.renotify).toBe(true);
    ask([{...eff(), isNew: false}], {market: 'closed', now: NOW + 2 * V.REPEAT_MS});
    expect(shown).toHaveLength(2);
    ask([{...eff(), isNew: false}], {market: 'unknown', now: NOW + 3 * V.REPEAT_MS});
    expect(shown).toHaveLength(2);   // an unknown state never renotifies
  });
});
