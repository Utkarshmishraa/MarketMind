// T-3102 (owner 6 Nov 2026: "web view is the current target on chrome"): a Chrome system notification for an alert while an
// app tab is open: short plain words, one per ringing alert, one for a group, one across tabs, click opens the alert, a
// delivery record, a sign in the header, no service worker. Mocked Notification, fixed clock, fixture effects. Fails on the
// old code: the module and the card did not exist.
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

const NOW = Date.parse('2026-11-06T04:30:00Z');   // 10:00 IST
const eff = (over = {}) => ({id: 'a1', event: 'STOP_HIT', severity: 'critical', symbol: 'NIFTY', isNew: true, visual: 'flash', sound: 'siren', why: [], at: NOW - 1000, positionId: '', category: '', ...over});
const group = (over = {}) => eff({id: 'ideas:9', event: 'IDEA_GROUP', flow: 'group', everyEvent: true, visual: 'static', severity: 'warn', sound: 'chime', symbol: '', members: [{id: 'g1', direction: 'bullish'}, {id: 'g2', direction: 'bullish'}], ...over});

let shown, permission, posts, CN;
class FakeNotification {
  static get permission() { return permission; }
  static requestPermission = vi.fn(async () => { permission = 'granted'; return permission; });
  constructor(title, opts) { this.title = title; this.opts = opts; this.close = vi.fn(); shown.push(this); }
}
const memory = () => { const m = new Map(); return {getItem: k => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: k => m.delete(k)}; };

beforeEach(async () => {
  vi.resetModules();
  shown = []; permission = 'granted'; posts = [];
  const win = {localStorage: memory(), matchMedia: () => ({matches: false}), addEventListener() {}, removeEventListener() {}, focus: vi.fn(), dispatchEvent: vi.fn(),
    location: {pathname: '/home', assign: vi.fn(), origin: 'http://127.0.0.1:4000'}};
  vi.stubGlobal('window', win);
  vi.stubGlobal('Notification', FakeNotification);
  vi.stubGlobal('CustomEvent', class { constructor(t, o) { this.type = t; this.detail = o.detail; } });
  vi.stubGlobal('fetch', vi.fn(async (url, init) => { posts.push(...JSON.parse(init.body).records); return {ok: true, status: 200}; }));
  CN = await import('../components/alerts-global/chrome-notify.js');
  win.localStorage.setItem(CN.PREF_KEY, 'on');
});
afterEach(() => vi.unstubAllGlobals());
const flush = () => new Promise(r => setTimeout(r, 0));
const owner = {plays: true, readOnly: false, now: NOW, market: 'open'};   // owner 19 Nov 2026: a trade alert notifies only while the market is open (tests/alert-quiet-after-close-19-nov.test.js)

describe('the words', () => {
  it('holds kind, symbol and a plain status, and no price, P&L or alert title', () => {
    const {title, body} = CN.notificationText(eff({text: 'NIFTY: rule stop 184.00 reached · LTP 182.40', label: 'P&L -2500', detail: 'stop 184'}));
    expect(title).toBe('Stop hit. NIFTY');   // T-3832: the spoken line's words
    expect(body).toBe('');   // T-4239: no status filler under the event
    expect(`${title} ${body}`).not.toMatch(/\d|₹|P&L|LTP/);
  });
  it('T-3885: a contract is named as the cards name it (never the raw code), the strike its only figure', () => {
    const {title, body} = CN.notificationText(eff({tradingsymbol: 'NIFTY26NOV25200CE', text: 'NIFTY: rule stop 184.00 reached · LTP 182.40'}));
    expect(title).toBe('Stop hit · NIFTY NOV 25200 CE');               // T-3832: 'Stop hit. NIFTY 25200 call'
    expect(`${title} ${body}`.match(/\d+/g)).toEqual(['25200']);
  });
  it('drops a symbol that is really a sentence with a price', () => {
    expect(CN.notificationText(eff({symbol: 'Stop reached at 184.50'})).title).toBe('Stop hit');
  });
  it('states an idea\'s verification', () => {
    expect(CN.notificationText(eff({event: 'NEW_IDEA', everyEvent: true, severity: 'warn'})).body).toMatch(/^Not verified/);
    expect(CN.notificationText(eff({event: 'READY_VERIFIED', everyEvent: true, verified: true, severity: 'good'})).body).toBe('');   // T-4239: the title says it is ready
  });
});

describe('the plan follows the alert rules (T-3092 loudness)', () => {
  it('one per ringing alert and idea, nothing for a grouped idea, one for the group', () => {
    const effects = [eff({id: 'ring'}), eff({id: 'idea', event: 'NEW_IDEA', everyEvent: true, severity: 'warn', sound: 'chime'}),
      eff({id: 'g1', event: 'NEW_IDEA', everyEvent: true, flow: 'grouped', sound: null}), eff({id: 'g2', event: 'NEW_IDEA', everyEvent: true, flow: 'grouped', sound: null}), group()];
    expect(CN.chromePlan(effects, NOW, 600000).show.map(e => e.id)).toEqual(['ring', 'idea', 'ideas:9']);
    CN.offerToChrome(effects, owner);
    expect(shown.map(n => n.title)).toEqual(['Stop hit. NIFTY', 'New idea. NIFTY', '+2 more bullish ideas']);
  });
  it('follows the real rules: applyFlow and plan decide, this module does not', async () => {
    const fx = (await import('../components/alerts-global/fx.js')).default;
    const ideas = ['a', 'b', 'c'].map((id, i) => ({id, event: 'NEW_IDEA', source: 'alert', symbol: 'NIFTY', ageS: 1, at: NOW - 1000, firedAt: NOW - 1000, rank: 3 - i, direction: 'bullish', dedupe: id}));
    const planned = fx.plan(ideas, {fired: new Set(), acked: () => false, quiet: false, flood: false, reduced: false, muted: false, soundReady: false});
    const effects = fx.applyFlow(planned, {window_seconds: 300, rings_per_window: 1}, new Set());
    expect(CN.chromePlan(effects, NOW, 600000).show.map(e => e.flow === 'group' ? 'group' : e.id)).toEqual(['a', 'group']);
  });
  it('skips what does not ring; says why for flood and too old', () => {
    const {show, quiet} = CN.chromePlan([eff({id: 'old', isNew: false}), eff({id: 'silent', sound: null}), eff({id: 'consider', severity: 'warn', sound: 'consider'}),
      eff({id: 'other', severity: 'warn', sound: 'chime'}),
      eff({id: 'flood', sound: null, why: ['flood mode: sound for CRITICAL only']}), eff({id: 'late', at: NOW - 3600000})], NOW, 600000);
    // T-3111 (owner review 6 Nov): the consider sound plays ("not being watched" was silent), so Chrome shows what rings
    expect(show.map(e => e.id)).toEqual(['consider']);
    expect(quiet.map(q => q.id).sort()).toEqual(['flood', 'late']);
  });
});

describe('one notification, for the owner', () => {
  it('only the tab that owns sound asks', () => {
    CN.offerToChrome([eff()], {...owner, plays: false});
    expect(shown).toEqual([]);
  });
  it('a viewer or a role not known yet never asks', () => {
    CN.offerToChrome([eff()], {...owner, readOnly: true});
    CN.offerToChrome([eff()], {...owner, readOnly: undefined});
    expect(shown).toEqual([]);
  });
  it('the next read, or the next owner tab, does not show it again', () => {
    CN.offerToChrome([eff()], owner);
    CN.offerToChrome([eff()], owner);
    expect(shown).toHaveLength(1);
    expect(shown[0].opts.tag).toBe('a1');
    expect(shown[0].opts.requireInteraction).toBe(true);
  });
});

describe('the delivery record', () => {
  it('records shown, and a grouped member as shown in its group', async () => {
    CN.offerToChrome([group(), eff()], owner);
    await flush();
    expect(posts).toEqual(expect.arrayContaining([{key: 'g1', action: 'NOTIFY_SHOWN', reason: 'grouped'}, {key: 'a1', action: 'NOTIFY_SHOWN', reason: ''}]));
  });
  it('records why not when off or blocked, and shows nothing', async () => {
    window.localStorage.setItem(CN.PREF_KEY, 'off');
    CN.offerToChrome([eff({id: 'x'})], owner);
    permission = 'denied';
    CN.offerToChrome([eff({id: 'y'})], owner);
    await flush();
    expect(shown).toEqual([]);
    expect(posts).toEqual(expect.arrayContaining([{key: 'x', action: 'NOTIFY_NOT_SHOWN', reason: 'Chrome notifications off'}, {key: 'y', action: 'NOTIFY_NOT_SHOWN', reason: 'blocked by Chrome'}]));
  });
  it('records a Chrome refusal instead of failing the alert read', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    vi.stubGlobal('Notification', Object.assign(function () { throw new TypeError('Illegal constructor'); }, {permission: 'granted'}));
    CN.offerToChrome([eff()], owner);
    await flush();
    expect(posts).toContainEqual({key: 'a1', action: 'NOTIFY_NOT_SHOWN', reason: 'Chrome refused it'});
    expect(warn).toHaveBeenCalled();
  });
  it('keeps the records when the save fails, for the next read', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    fetch.mockImplementationOnce(async () => { throw new Error('down'); });
    CN.offerToChrome([eff()], owner);
    await flush();
    expect(posts).toEqual([]);
    expect(warn).toHaveBeenCalled();
    await CN.flushDelivery();
    expect(posts).toHaveLength(1);
  });
});

describe('the click', () => {
  it('focuses the tab, opens the alert and records it', async () => {
    CN.offerToChrome([eff()], owner);
    shown[0].onclick();
    await flush();
    expect(window.focus).toHaveBeenCalled();
    expect(window.location.assign).toHaveBeenCalledWith('/ideas?focus=a1');
    expect(posts).toContainEqual({key: 'a1', action: 'NOTIFY_CLICKED', reason: ''});
  });
  it('in Ideas it flashes the card without a reload', () => {
    window.location.pathname = '/ideas';
    CN.offerToChrome([eff()], owner);
    shown[0].onclick();
    expect(window.location.assign).not.toHaveBeenCalled();
    expect(window.dispatchEvent.mock.calls[0][0].detail).toEqual({id: 'a1'});
  });
  it('an idea opens its Desk card by the card\'s event id, as the alert box does', () => {
    const monitor = {queue: {items: [{event_id: 'E-7', payload: {idea_id: 'I-7'}}]}};
    const idea = eff({id: 'k1', event: 'NEW_IDEA', everyEvent: true, severity: 'warn', sound: 'chime', ideaId: 'I-7'});
    CN.offerToChrome([idea], {...owner, monitor});
    shown[0].onclick();
    expect(window.location.assign).toHaveBeenCalledWith('/ideas?focus=E-7');
    expect(CN.deskFocus(eff(), monitor)).toBe('a1');
  });
  it('a service alert opens the services and a group opens the Desk', () => {
    expect(CN.clickTarget(eff({event: 'SERVICE_DOWN'}))).toBe('/system');
    expect(CN.clickTarget({flow: 'group'})).toBe('/ideas');
    expect(CN.clickTarget(eff({positionId: 'p1', category: 'PERSONAL_TRADE'}))).toMatch(/^\/trades/);
  });
});

describe('the state', () => {
  it('reads on, off and blocked, and not available on a touch screen', () => {
    expect(CN.chromeState()).toBe('on');
    window.localStorage.setItem(CN.PREF_KEY, 'off');
    expect(CN.chromeState()).toBe('off');
    permission = 'default';
    window.localStorage.removeItem(CN.PREF_KEY);
    expect(CN.chromeState()).toBe('off');
    permission = 'denied';
    expect(CN.chromeState()).toBe('blocked');
    window.matchMedia = () => ({matches: true});
    expect(CN.chromeState()).toBe('unsupported');
  });
  it('enable asks Chrome and turns it on; turn off is remembered; a test needs it on', async () => {
    permission = 'default';
    window.localStorage.removeItem(CN.PREF_KEY);
    expect(CN.sendChromeTest()).toBe(false);
    expect(await CN.enableChrome()).toBe('on');
    expect(CN.sendChromeTest()).toBe(true);
    expect(shown[0].title).toBe('MarketMind test');
    CN.disableChrome();
    expect(CN.chromeState()).toBe('off');
  });
  it('says plainly it needs Chrome running with an app tab open', () => {
    expect(CN.NEEDS_TAB).toMatch(/Chrome running with a MarketMind tab open/);
  });
});

describe('the words on screen', () => {
  it('gives the last chain and the counts in plain words', async () => {
    const {chainWords, todayWords} = await import('../components/system/ChromeNotify.jsx');
    expect(chainWords(null)).toBe('No alert handled today.');
    expect(chainWords({kind: 'STOP_HIT', symbol: 'NIFTY', not_shown: 'blocked by Chrome'})).toBe('stop hit NIFTY: not shown (blocked by Chrome)');
    expect(chainWords({kind: 'STOP_HIT', symbol: 'NIFTY', shown_at: '2026-11-06T04:30:00+00:00', seen_at: '2026-11-06T04:31:00+00:00'})).toMatch(/shown 10:00.*Seen 10:01/);
    expect(todayWords({alerts: 3, shown: 2, clicked: 1, seen: 1, not_shown: 0, no_record: 1})).toMatch(/1 with no tab open/);
    expect(todayWords({alerts: 3, shown: 2, clicked: 1, seen: 1, not_shown: 0, blocked: 2, no_record: 1})).toMatch(/2 met a browser that Chrome blocks/);   // T-3896
    expect(todayWords({alerts: 3, shown: 3, clicked: 0, seen: 0, not_shown: 0, blocked: 0, no_record: 0})).not.toMatch(/blocks/);
  });
  it('the card face says what it needs in a few words, the full sentence behind it', async () => {
    const {faceRows} = await import('../components/system/ChromeNotify.jsx');
    const rows = faceRows('off', {today: {alerts: 3, shown: 2, clicked: 0, seen: 0, not_shown: 0, no_record: 1}, last: {kind: 'STOP_HIT', shown_at: 'x'}});
    expect(rows.find(r => r.key === 'needs')).toMatchObject({value: 'Chrome and an open tab', sentence: CN.NEEDS_TAB});
    expect(rows.find(r => r.key === 'state').value).toBe('Off');
    expect(rows.find(r => r.key === 'today').value).toBe('2 of 3 shown');
    expect(faceRows('blocked', null).find(r => r.key === 'state').value).toBe('Blocked by Chrome');
    expect(faceRows('on', null, true).find(r => r.key === 'record').value).toBe('Not read');
  });
  it('the header sign is for the owner only, when off or blocked', async () => {
    const {chromeSign} = await import('../components/shell/StatusChips.jsx');
    expect(chromeSign('owner', 'off').text).toBe('Chrome alerts off');
    expect(chromeSign('owner', 'blocked').text).toBe('Chrome alerts blocked');
    for (const [who, state] of [['owner', 'on'], ['owner', 'unsupported'], ['viewer', 'off'], ['tester', 'blocked'], [undefined, 'off']]) expect(chromeSign(who, state)).toBeNull();
  });
});

describe('no service worker (T-480 UD-6 stands)', () => {
  it('the module uses the plain Notification API', () => {
    const text = fs.readFileSync(path.join(__dirname, '..', 'components', 'alerts-global', 'chrome-notify.js'), 'utf8');
    expect(text).not.toMatch(/serviceWorker\.|showNotification|PushManager/);
    expect(fs.existsSync(path.join(__dirname, '..', 'public', 'sw.js'))).toBe(false);
  });
});
