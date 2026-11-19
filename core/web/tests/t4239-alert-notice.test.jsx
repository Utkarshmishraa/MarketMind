// T-4239 / T-3734 (owner 19 Nov 2026: "notify the owner off-screen like Liquide does with its ideas: clean, evidence-first messages,
// remove unwanted text"; "i dont want any bot": the delivery is the owner's own browser). The ONE message every surface reads
// (alert-notice.js alertMessage: Chrome title and body, the Alert box row's line, the spoken line) and the delivery rules in
// chrome-notify.js: one notice per alert id, protective alerts repeat only as the voice does, information none unless switched
// on, a takeable idea only inside the session window, a per-minute cap, a click opens the idea. Synthetic ideas (SIMULATED
// prices), fixed clock, mocked Notification. Fails on the old code: the module and every rule here did not exist, and the
// notice said "Every check passed." / "Needs you now." / "Decide in Ideas; you buy in Kite if you choose.".
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

const NOW = Date.parse('2026-11-17T05:02:00Z');   // 10:32 IST
const SIGNAL = '2026-11-17T04:45:00Z';            // 10:15 IST
const NOTICE = {dir: 1, rule: 'Opening range breakout', signal: '5-min close above 25,300', entry: 120, top: 124.05, stop: 98,
  stop_note: 'trailed up from 90.00 at 10:20', targets: [140, 160], at: SIGNAL, since: 0.4, live: true,
  record: {state: 'rate', n: 31, wins: 18, pct: 58, low: 41, high: 74, line: 'sent', min: 30, small: true}};
const idea = (over = {}) => ({id: 'r1', event: 'READY_VERIFIED', everyEvent: true, verified: true, severity: 'good', isNew: true, sound: 'double',
  visual: 'static', why: [], symbol: 'NIFTY26NOV25300CE', tradingsymbol: 'NIFTY26NOV25300CE', at: NOW - 1000, firedAt: NOW, notice: NOTICE, ...over});
const eff = (over = {}) => ({id: 'a1', event: 'STOP_HIT', severity: 'critical', symbol: 'NIFTY', isNew: true, visual: 'flash', sound: 'siren', why: [], at: NOW - 1000, positionId: '', category: '', ...over});

let shown, permission, memoryStore, CN, NM;
class FakeNotification {
  static get permission() { return permission; }
  static requestPermission = vi.fn(async () => permission);
  constructor(title, opts) { this.title = title; this.opts = opts; this.close = vi.fn(); shown.push(this); }
}
const memory = () => { const m = new Map(); return {getItem: k => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: k => m.delete(k)}; };
let win;

beforeEach(async () => {
  vi.resetModules();
  shown = []; permission = 'granted';
  win = {localStorage: memory(), matchMedia: () => ({matches: false}), addEventListener() {}, removeEventListener() {}, focus: vi.fn(), dispatchEvent: vi.fn(),
    location: {pathname: '/home', assign: vi.fn(), origin: 'http://127.0.0.1:4000'}};
  memoryStore = win.localStorage;
  vi.stubGlobal('window', win);
  vi.stubGlobal('Notification', FakeNotification);
  vi.stubGlobal('CustomEvent', class { constructor(t, o) { this.type = t; this.detail = o.detail; } });
  vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200})));
  CN = await import('../components/alerts-global/chrome-notify.js');
  NM = await import('../components/alerts-global/alert-notice.js');
  win.localStorage.setItem(CN.PREF_KEY, 'on');
});
afterEach(() => vi.unstubAllGlobals());
const owner = (over = {}) => ({plays: true, readOnly: false, now: NOW, market: 'open', ...over});   // owner 19 Nov 2026: notices only while the market is open

describe('the one message', () => {
  it('a verified idea is five short evidence lines (golden)', () => {
    const m = NM.alertMessage(idea());
    expect(m.title).toBe('NIFTY NOV 25300 CE · Bullish · Opening range breakout');
    expect(m.lines).toEqual([
      'Entry 120.00-124.05 · Stop 98.00 (trailed up from 90.00 at 10:20) · Targets 140.00 / 160.00',
      'Signal 10:15 5-min close above 25,300 · alert 10:32 (17 min later) · +0.4 % since the signal',
      'Our record for this setup: 31 alerts, 58 % reached target 1 (95 % range 41-74 %, measured, small sample)']);
    expect(m.body).toBe(m.lines.join('\n'));
    expect(m.lines.length + 1).toBeLessThanOrEqual(8);
    expect(m.spoken).toBe('New idea ready. NIFTY 25300 call.');
  });
  it('the backtest edge grade is one short line after the record, left out without a record (owner 19 Nov 2026)', () => {
    const m = NM.alertMessage(idea({notice: {...NOTICE, edge: {grade: 'no edge', n: 138}}}));
    expect(m.lines.at(-1)).toBe('Record: no edge yet (n 138)');
    expect(m.line).not.toMatch(/Record:/);   // the Alert box row keeps levels and times only
    expect(NM.edgeLine({grade: 'small edge', n: 466})).toBe('Record: small edge (n 466)');
    expect(NM.edgeLine({grade: 'PROVEN', n: 900})).toBe('Record: proven edge (n 900)');
    expect(NM.edgeLine({grade: 'not tested', n: 12})).toBe('Record: not tested (n 12)');
    expect(NM.edgeLine({grade: 'invented', n: 5})).toBe('');   // only the table's grade words
    expect(NM.edgeLine(null)).toBe('');
    expect(NM.alertMessage(idea()).lines.some(l => l.startsWith('Record:'))).toBe(false);
  });
  it('a line with no facts is left out and nothing is invented', () => {
    const thin = idea({notice: {dir: -1, entry: 50, at: SIGNAL, record: {state: 'none'}, live: true}, firedAt: Date.parse(SIGNAL)});
    const m = NM.alertMessage(thin);
    expect(m.title).toBe('NIFTY NOV 25300 CE · Bearish');
    expect(m.lines).toEqual(['Entry 50.00', 'Signal 10:15 · alert 10:15 (same minute)', 'Our record for this setup: none yet']);
    expect(m.body).not.toMatch(/Stop|Targets|since the signal/);
  });
  it('a record under the reporting minimum shows the count and no rate; a modelled premium is said', () => {
    expect(NM.recordLine({state: 'few', n: 12, min: 30, line: 'sent'})).toBe('Our record for this setup: not enough alerts yet (12 of 30)');
    expect(NM.recordLine({state: 'few', n: 12, min: 30, line: 'paper'})).not.toMatch(/%/);
    expect(NM.recordLine({state: 'rate', n: 300, pct: 40, low: 35, high: 45, line: 'paper', modelled: 12})).toBe(
      'Our record for this setup: 300 paper alerts, 40 % reached target 1 (95 % range 35-45 %, 12 of 300 on a modelled premium)');
  });
  it('no boilerplate, emoji, codes or repeated name in what the owner reads', () => {
    for (const e of [idea(), eff({tradingsymbol: 'NIFTY26NOV25300CE'}), idea({verified: false, notice: undefined})]) {
      const {title, body} = CN.notificationText(e);
      const said = `${title}\n${body}`;
      expect(said).not.toMatch(/Every check passed|Needs you now|Look at it soon|Check it in Ideas|Decide in Ideas|you buy in Kite|MarketMind/i);
      expect(said).not.toMatch(/[\u{1F300}-\u{1FAFF}☀-➿]/u);
      expect(said).not.toMatch(/\b[A-Z]+_[A-Z_]+\b/);
      const name = 'NIFTY NOV 25300 CE';
      expect(said.split(name).length - 1).toBeLessThanOrEqual(1);
    }
  });
  it('a protective alert is its event and contract: one line, no price', () => {
    expect(CN.notificationText(eff({tradingsymbol: 'NIFTY26NOV25300CE'}))).toEqual({title: 'Stop hit · NIFTY NOV 25300 CE', body: ''});
  });
  it('an unverified idea says so and nothing else', () => {
    expect(CN.notificationText(idea({verified: false, notice: undefined, event: 'NEW_IDEA'})).body).toBe('Not verified yet.');
  });
  it('the Alert box row reads the same words, without the old sentence', async () => {
    const {ideaLine} = await import('../components/alerts-global/alert-box.js');
    const line = ideaLine(idea({detail: 'Ready, verified'}), 'Exit plan: older plan line');
    expect(line).toBe('Entry 120.00-124.05 · Stop 98.00 (trailed up from 90.00 at 10:20) · Targets 140.00 / 160.00. Signal 10:15 5-min close above 25,300 · alert 10:32 (17 min later) · +0.4 % since the signal.');
    expect(ideaLine(idea({notice: null, detail: 'Ready, verified'}), 'Entry 121.68 · Stop 100.00.')).toBe('Entry 121.68 · Stop 100.00.');
  });
});

describe('the delivery rules', () => {
  it('one notice per alert id: a second read of the same alert shows nothing', () => {
    CN.offerToChrome([idea()], owner());
    CN.offerToChrome([idea({isNew: true})], owner({now: NOW + 5000}));
    expect(shown.map(n => n.opts.tag)).toEqual(['r1']);
  });
  it('the Chrome title and body are the message, and a click opens the idea on Ideas', () => {
    CN.offerToChrome([idea()], owner());
    const [n] = shown;
    expect(n.title).toBe('NIFTY NOV 25300 CE · Bullish · Opening range breakout');
    expect(n.opts.body.split('\n')).toHaveLength(3);
    n.onclick();
    expect(win.location.assign).toHaveBeenCalledWith(expect.stringMatching(/^\/ideas\?focus=r1$/));
  });
  it('a takeable idea outside the session window is not shown; a stop at any time is', () => {
    CN.offerToChrome([idea({notice: {...NOTICE, live: false}}), eff({id: 's1'})], owner());
    expect(shown.map(n => n.opts.tag)).toEqual(['s1']);
    const sent = JSON.parse(memoryStore.getItem(CN.NOTIFIED_KEY)).ids;
    expect(sent).toContain('r1');   // handled (quiet, with its reason), so it does not pop later outside a read
  });
  it('information (target hit, entry found) is none unless the owner switches it on', () => {
    const target = eff({id: 't1', event: 'TARGET_HIT', severity: 'good', sound: 'coins'});
    CN.offerToChrome([target], owner());
    expect(shown).toEqual([]);
    memoryStore.setItem(CN.INFO_PREF_KEY, 'on');
    CN.offerToChrome([eff({id: 't2', event: 'TARGET_HIT', severity: 'good', sound: 'coins'})], owner({now: NOW + 1000}));
    expect(shown.map(n => n.opts.tag)).toEqual(['t2']);
    expect(CN.isInformational({event: 'ENTRY_DETECTED'})).toBe(true);
    expect(CN.isInformational({event: 'STOP_HIT'})).toBe(false);
  });
  it('only a protective alert repeats, as the voice does: REPEAT_MS apart, REPEAT_MAX times, until seen', async () => {
    const V = await import('../components/alerts-global/alert-voice.js');
    const stop = eff({id: 's1'});
    CN.offerToChrome([stop, idea({id: 'r9', notice: NOTICE})], owner());
    expect(shown.map(n => n.opts.tag)).toEqual(['s1', 'r9']);
    let t = NOW;
    for (let i = 0; i < V.REPEAT_MAX + 3; i += 1) {
      t += V.REPEAT_MS;
      CN.offerToChrome([{...stop, isNew: false}, {...idea({id: 'r9'}), isNew: false}], owner({now: t}));
    }
    const again = shown.filter(n => n.opts.renotify);
    expect(again).toHaveLength(V.REPEAT_MAX);
    expect(new Set(again.map(n => n.opts.tag))).toEqual(new Set(['s1']));   // the idea never repeats
    expect(V.REPEATING_TRADE_EVENTS.has('STOP_HIT')).toBe(true);
  });
  it('a seen protective alert stops repeating', async () => {
    const V = await import('../components/alerts-global/alert-voice.js');
    const stop = eff({id: 's1'});
    CN.offerToChrome([stop], owner());
    CN.offerToChrome([{...stop, isNew: false}], owner({now: NOW + V.REPEAT_MS, isAcked: (id) => id === 's1'}));
    expect(shown).toHaveLength(1);
  });
  it('past the per-minute cap only a critical alert still shows; the rest wait for the next read', () => {
    const {LAYOUT} = {LAYOUT: {cap: 2}};
    expect(CN.minuteRoom([NOW - 61000, NOW - 1000], NOW, LAYOUT.cap)).toBe(1);
    expect(CN.minuteRoom([NOW - 1000, NOW - 2000, NOW - 3000], NOW, LAYOUT.cap)).toBe(0);
    const many = Array.from({length: 4}, (_, i) => idea({id: `i${i}`, tradingsymbol: `NIFTY26NOV2530${i}CE`, symbol: `NIFTY26NOV2530${i}CE`}));
    CN.offerToChrome(many, owner());
    expect(shown.length).toBeLessThanOrEqual(3);   // notifyMax per read, then the summary
  });
  it('the per-minute cap is a layout value, and the repeat rule is the voice\'s own', () => {
    const layout = JSON.parse(fs.readFileSync(path.join(__dirname, '../../config/ui/layout.json'), 'utf8'));
    expect(layout.alerts.notifyPerMinute).toBeGreaterThanOrEqual(layout.alerts.notifyMax);
    const src = fs.readFileSync(path.join(__dirname, '../components/alerts-global/chrome-notify.js'), 'utf8');
    expect(src).toMatch(/REPEAT_MAX, REPEAT_MS, repeatsWhileOpen/);   // no second repeat rule here
  });
  it('the session window is the server\'s, never a clock rule of the browser', () => {
    const src = fs.readFileSync(path.join(__dirname, '../components/alerts-global/chrome-notify.js'), 'utf8');
    expect(src).not.toMatch(/getHours|09:15|15:30|9 \* 60/);
  });
});
