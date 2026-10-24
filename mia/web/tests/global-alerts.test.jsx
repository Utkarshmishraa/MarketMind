// T-394.3 / T-1399 global alerts (the one Alert box) + one-tab sound ownership. SIMULATED monitor payloads only (never market evidence).
import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';

let currentPath = '/dashboard';
let hookState = { items: [], readOnly: false, soundBlocked: false, announce: '', ack: () => {} };
vi.mock('next/navigation', () => ({ usePathname: () => currentPath, useRouter: () => ({ push: () => {} }) }));
vi.mock('../components/CardGuide', async (actual) => ({ ...(await actual()), default: () => null }));   // PageHelp stays real
vi.mock('../components/alerts-global/useGlobalAlerts', () => ({ useGlobalAlerts: () => hookState }));
// T-1655: in the app the box's code arrives after the first paint (tests/t1655-alerts-after-paint.test.jsx covers the
// frame drawn until then); here the shell renders the live box at once, so its content can be read from the markup.
vi.mock('../components/alerts-global/GlobalAlerts', async () => ({ default: (await import('../components/alerts-global/LiveAlerts.jsx')).default }));

import Shell from '../components/shell/Shell.jsx';
import { alertBox, checkedView } from '../components/alerts-global/alert-box.js';
import fx from '../components/alerts-global/fx.js';
import { deskAudioRequest } from '../components/alerts-global/desk-audio.js';
import { createShellSound, DESK_WAIT_MS } from '../components/alerts-global/coordinator.js';
import { ackBody, bannerItems, bannerLine, canAcknowledge, evaluate, isBannerEffect, PREFS_KEY, readDaySet, readPrefs, soundsToPlay,
  unacked, writeDaySet, writePrefs } from '../components/alerts-global/model.js';
import { createSoundToggle, isSoundToggleEvent } from '../components/alerts-global/sound-toggle.js';
import { SoundButton } from '../components/alerts-global/AlertBox.jsx';

function renderShell(props = {}, children = 'page') {
  const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
  return renderToStaticMarkup(<QueryClientProvider client={client}><Shell {...props}>{children}</Shell></QueryClientProvider>);
}

const NOW = Date.parse('2026-10-08T11:00:00+05:30');
const iso = (secAgo) => new Date(NOW - secAgo * 1000).toISOString();
const held = { position_id: 'P1', key: 'P1', tradingsymbol: 'NIFTY26OCT24500CE', name: 'NIFTY 24500 CE', side: 'BUY', avg_price: 200, current_stop: 184, ltp: 182.4, targets: [240] };
const stopHit = { event_id: 'E-STOP-1', event_type: 'STOP_HIT', position_id: 'P1', tradingsymbol: 'NIFTY26OCT24500CE', name: 'NIFTY 24500 CE', category: 'PERSONAL_TRADE', event_at: iso(3) };
const monitor = (extra = {}) => ({ alerts: [stopHit], active: [held], ...extra });

describe('model: the desk rules decide what is CRITICAL (alerts-fx.js, imported, never copied)', () => {
  it('a STOP_HIT on a held trade is a banner item with contract, rule stop, LTP, age and "your decision"', () => {
    const { effects } = evaluate({ monitor: monitor(), now: NOW });
    const items = bannerItems(effects, monitor(), NOW);
    expect(items).toHaveLength(1);
    expect(items[0]).toMatchObject({ id: 'E-STOP-1', event: 'STOP_HIT', severity: 'critical', contract: 'NIFTY26OCT24500CE' });
    expect(bannerLine(items[0])).toBe('NIFTY26OCT24500CE · rule stop 184.00 reached · LTP 182.40 · 3 s · your decision');
    expect(soundsToPlay(effects).map((e) => e.sound)).toEqual(['siren']);
  });

  it('T-1115: a STOP_HIT after a trail names the trailing stop and its history on the banner line', () => {
    const trailed = { ...held, current_stop: 184, alerts: [{ type: 'STOP_TRAILED', at: new Date(NOW - 60000).toISOString(), detail: { previous_stop: 150, new_stop: 184 } }] };
    const m = { alerts: [stopHit], active: [trailed] };
    const items = bannerItems(evaluate({ monitor: m, now: NOW }).effects, m, NOW);
    expect(bannerLine(items[0])).toMatch(/^NIFTY26OCT24500CE · Trailing stop reached: your plan says exit · Trail history: 150\.00 → 184\.00 at \d\d:\d\d · LTP 182\.40/);
    expect(bannerLine(items[0])).not.toContain('rule stop');
  });

  it('code review 23 Oct #3: a TRAILING_STOP_HIT carries the trail history to the banner (old code: no trail)', () => {
    const trailed = { ...held, current_stop: 147.45, alerts: [{ type: 'TRAIL_MOVED', at: new Date(NOW - 60000).toISOString(), detail: { previous_stop: 108.4, new_stop: 147.45 } }] };
    const m = { alerts: [{ ...stopHit, event_id: 'E-TSTOP-1', event_type: 'TRAILING_STOP_HIT' }], active: [trailed] };
    const items = bannerItems(evaluate({ monitor: m, now: NOW }).effects, m, NOW);
    expect(items[0].trail).toMatch(/Trail history: 108\.40 → 147\.45 at \d\d:\d\d/);
    expect(bannerLine(items[0])).toMatch(/^NIFTY26OCT24500CE · Trailing stop reached: your plan says exit · Trail history: 108\.40 → 147\.45/);
  });

  it('a stop approaching (derived from the held row) is on the banner; a target reached is not (coins, desk only banner)', () => {
    const near = { ...held, ltp: 186 };
    const { effects } = evaluate({ monitor: { alerts: [], active: [near] }, now: NOW });
    const items = bannerItems(effects, { active: [near] }, NOW);
    expect(items.map((i) => i.event)).toEqual(['STOP_APPROACHING']);
    expect(bannerLine(items[0])).toBe('NIFTY26OCT24500CE · stop 184.00 approaching · LTP 186.00 · your decision');
    const target = { ...stopHit, event_id: 'E-T1', event_type: 'TARGET_1_HIT' };
    const t = evaluate({ monitor: { alerts: [target], active: [held] }, now: NOW });
    expect(t.effects.filter(isBannerEffect)).toHaveLength(0);
    expect(soundsToPlay(t.effects).map((e) => e.sound)).toEqual(['coins']);
  });

  it('acknowledge hides it: an acknowledged id gives no banner item and no sound', () => {
    const acked = (id) => id === 'E-STOP-1';
    const { effects } = evaluate({ monitor: monitor(), now: NOW, acked });
    expect(bannerItems(effects, monitor(), NOW)).toHaveLength(0);
    expect(soundsToPlay(effects)).toHaveLength(0);
    const items = bannerItems(evaluate({ monitor: monitor(), now: NOW }).effects, monitor(), NOW);
    expect(unacked(items, acked)).toHaveLength(0);
    expect(ackBody(items[0])).toEqual({ key: 'E-STOP-1', symbol: 'NIFTY 24500 CE', kind: 'STOP_HIT', tier: 'critical', source: 'web-shell' });
  });

  it('mute, an already handled id and an earlier day never sound; mute keeps the banner', () => {
    const muted = evaluate({ monitor: monitor(), now: NOW, prefs: { muted: true } });
    expect(soundsToPlay(muted.effects)).toHaveLength(0);
    expect(bannerItems(muted.effects, monitor(), NOW)).toHaveLength(1);
    expect(soundsToPlay(evaluate({ monitor: monitor(), now: NOW, fired: new Set(['E-STOP-1']) }).effects)).toHaveLength(0);
    const old = { ...stopHit, event_at: new Date(NOW - 86400000).toISOString() };
    expect(evaluate({ monitor: { alerts: [old], active: [held] }, now: NOW }).effects).toHaveLength(0);
  });

  it('the shared per-day id store forgets an earlier day and survives blocked storage', () => {
    const m = new Map(); const st = { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v) };
    writeDaySet(st, 'k', '2026-10-08', new Set(['a']));
    expect([...readDaySet(st, 'k', '2026-10-08')]).toEqual(['a']);
    expect(readDaySet(st, 'k', '2026-10-09').size).toBe(0);
    expect(readDaySet({ getItem: () => { throw new Error('blocked'); } }, 'k', 'x').size).toBe(0);
  });
});

describe('T-1399 the one Alert box (T-1360): on every page; CRITICAL pinned; Seen folds; read-only gets no Seen', () => {
  it.each(['/dashboard', '/personal-trades', '/ai/news', '/system', '/chart', '/market-insight', '/orchestrator'])('the rail holds the Alert box on %s, no banner', (p) => {
    currentPath = p;
    const html = renderShell();
    expect(html.match(/data-testid="alert-box"/g)).toHaveLength(1);
    expect(html).not.toContain('data-global-alert');
    expect(html).not.toContain('Show on the desk');
    expect(html).not.toContain('<header class="topbar"');   // T-1198: the v1 top bar is retired
  });

  it('orders unacknowledged CRITICAL first (newest first), then the rest newest first; INFO folded; Seen folded', () => {
    const target = { ...stopHit, event_id: 'E-T1', event_type: 'TARGET_HIT', event_at: iso(1) };
    const m = { alerts: [stopHit, target], active: [held], alerts_derived: [], queue: { items: [{ event_id: 'I-1', tradingsymbol: 'SBIN26OCT820CE' }] } };
    const box = alertBox({ monitor: m, now: NOW, firstSeen: new Map() });
    expect(box.items.map((i) => [i.tier, i.word])).toEqual([['crit', 'YOUR STOP'], ['dec', 'NEW IDEA'], ['ok', 'TARGET']]);
    expect(box.needYou).toBe(3);
    const seen = alertBox({ monitor: m, now: NOW, firstSeen: new Map(), isAcked: (id) => id === 'E-STOP-1' });
    expect(seen.items.map((i) => i.word)).not.toContain('YOUR STOP');
    expect(seen.seen.map((i) => i.id)).toEqual(['E-STOP-1']);
    expect(box.items.every((i) => !/STOP_HIT|PENDING_APPROVAL|TARGET_HIT/.test(i.line)), 'plain words, no codes').toBe(true);
  });

  it('says when it cannot read: positions unreadable is CRITICAL, alerts unreadable keeps the last list', () => {
    const blind = alertBox({ monitor: { alerts: [], active: null, alerts_derived: null, queue: { items: [] } }, now: NOW });
    expect(blind.items.map((i) => [i.tier, i.contract])).toEqual([['crit', 'Your positions'], ['act', 'Alert checks']]);
    const stale = alertBox({ monitor: monitor(), error: 'unavailable', now: NOW });
    expect(stale.state).toBe('stale');
    expect(stale.items.map((i) => i.contract)).toContain('Alerts');
    expect(alertBox({ monitor: null, error: 'unavailable', now: NOW }).state).toBe('unreadable');
    expect(checkedView(NOW - 2000, NOW, 15000)).toEqual({ text: 'Checked 10:59:58 · 2 s', stale: false });
    expect(checkedView(NOW - 60_000, NOW, 15000).stale).toBe(true);
  });

  it('T-1576: the page explanation is "About this page" in the rail foot beside Checked; nothing floats over the page', () => {
    currentPath = '/portfolio';
    const html = renderShell();
    const box = html.slice(html.indexOf('data-testid="alert-box"'));
    const foot = box.slice(box.indexOf('data-testid="alert-checked"'));
    expect(foot).toMatch(/^[^]*?<\/p><span data-popover="[^"]*"><button type="button" class="[^"]*ui-plain[^"]*" aria-label="About this page"[^>]*>About this page<\/button>/);
    expect(html).not.toContain('page-learning-help');
    expect(html).not.toContain('Explain this information');
    currentPath = '/dashboard';
  });

  it('read-only (and unknown) sessions get no Seen control; the hook acknowledges with the desk fields', () => {
    expect(canAcknowledge(false)).toBe(true);
    expect(canAcknowledge(true)).toBe(false);
    expect(canAcknowledge(undefined)).toBe(false);
    const item = bannerItems(evaluate({ monitor: monitor(), now: NOW }).effects, monitor(), NOW)[0];
    expect(ackBody(item)).toEqual({ key: 'E-STOP-1', symbol: 'NIFTY 24500 CE', kind: 'STOP_HIT', tier: 'critical', source: 'web-shell' });
  });
});

describe('sound ownership: exactly one tab or frame plays', () => {
  const origin = () => {
    const m = new Map();
    return { get length() { return m.size; }, key: (i) => [...m.keys()][i] ?? null, getItem: (k) => (m.has(k) ? m.get(k) : null),
      setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) };
  };
  const WEB = 'http://127.0.0.1:3000', DESK = 'http://127.0.0.1:8001';
  function shells(n) {
    let t = 1000;
    const storage = origin(), posts = [];
    const now = () => t;
    const list = Array.from({ length: n }, (_, i) => createShellSound({ storage, id: `S${i}`, now,
      post: (target, msg, o) => posts.push({ target, msg, o }), originAllowed: (o) => o === WEB || o === DESK }));
    list.forEach((s) => { s.start(); s.setPath('/dashboard'); });
    return { list, posts, step: (ms = 1000) => { t += ms; return t; }, elect: () => list.forEach((s) => s.onStorage({ key: fx.OWNER_PREFIX })) };
  }
  const playing = (list) => list.filter((s) => s.shellPlays()).length + list.filter((s) => s.deskConnected() && s.isOwner()).length;

  it('the most recently focused tab owns sound; exactly one plays', () => {
    const { list, step, elect } = shells(3);
    step(); list[1].focus(); elect();
    expect(list.map((s) => s.isOwner())).toEqual([false, true, false]);
    step(); list[2].focus(); elect();
    expect(list.map((s) => s.shellPlays())).toEqual([false, false, true]);
    expect(playing(list)).toBe(1);
  });

  it('a desk tab wins and hands sound to its frame (the shell itself is silent); the verdict is posted to the frame', () => {
    const { list, posts, step, elect } = shells(3);
    step(); list[2].focus(); elect();
    const frame = { name: 'desk frame' };
    list[0].setPath('/orchestrator');
    expect(list[0].handleMessage({ data: { mm: 'desk-hello', v: 1 }, source: frame, origin: DESK })).toBe(true);
    elect();
    expect(list[0].isOwner()).toBe(true);
    expect(list[0].shellPlays()).toBe(false);          // the frame plays for this tab
    expect(list[2].shellPlays()).toBe(false);
    expect(playing(list)).toBe(1);
    const last = posts.filter((p) => p.target === frame).at(-1);
    expect(last.msg).toMatchObject({ mm: 'sound-owner', owner: true, tabId: 'S0' });
    expect(last.o).toBe(DESK);
    // leaving the desk page: the frame is gone, the most recently focused tab owns sound again
    list[0].setPath('/news'); elect();
    expect(list.map((s) => s.shellPlays())).toEqual([false, false, true]);
  });

  it('only the owner keeps reading /monitor while hidden; the desk tab never reads it (its frame does)', () => {
    const { list, step, elect } = shells(2);
    step(); list[1].focus(); elect();
    expect(list[0].shouldPoll(true)).toBe(false);
    expect(list[0].shouldPoll(false)).toBe(true);
    expect(list[1].shouldPoll(true)).toBe(true);
    list[1].setPath('/orchestrator');
    list[1].handleMessage({ data: { mm: 'desk-hello' }, source: {}, origin: WEB });
    expect(list[1].shouldPoll(false)).toBe(false);
  });

  it('a hello from another origin or without the protocol marker is ignored', () => {
    const { list } = shells(1);
    list[0].setPath('/orchestrator');
    expect(list[0].handleMessage({ data: { mm: 'desk-hello' }, source: {}, origin: 'http://evil.example' })).toBe(false);
    expect(list[0].handleMessage({ data: { hello: true }, source: {}, origin: DESK })).toBe(false);
    expect(list[0].deskConnected()).toBe(false);
  });

  it('on the desk page the shell waits for the frame (no beep while it loads); a frame that never says hello leaves the shell in charge', () => {
    const { list, step } = shells(1);
    list[0].setPath('/orchestrator');
    expect(list[0].shellPlays()).toBe(false);
    expect(list[0].shouldPoll(false)).toBe(false);
    step(DESK_WAIT_MS); list[0].tick();
    expect(list[0].shellPlays()).toBe(true);
    expect(list[0].shouldPoll(false)).toBe(true);
  });

  it('a silent desk frame expires: the shell plays again', () => {
    const { list, step } = shells(1);
    list[0].setPath('/orchestrator');
    list[0].handleMessage({ data: { mm: 'desk-hello' }, source: {}, origin: DESK });
    expect(list[0].shellPlays()).toBe(false);
    step(fx.DESK_STALE_MS + 1); list[0].tick();
    expect(list[0].deskConnected()).toBe(false);
    expect(list[0].shellPlays()).toBe(true);
  });
});

describe('T-394 §7: the phone never sounds', () => {
  it('shellPlays is false on a phone even for the owner tab', async () => {
    const { createShellSound } = await import('@/components/alerts-global/coordinator');
    const mem = new Map();
    const storage = { getItem: k => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, String(v)), removeItem: k => mem.delete(k) };
    const phone = createShellSound({ storage, now: () => 1000, id: 'p1', isPhone: () => true });
    const pc = createShellSound({ storage: { ...storage }, now: () => 1000, id: 'p2', isPhone: () => false });
    expect(phone.shellPlays()).toBe(false);
    expect(typeof pc.shellPlays()).toBe('boolean');
  });
});

// T-803 RECURRING (16 Oct): the framed Desk plays through the shell's audio; only a child frame of an allowed origin,
// only known tones, plays bounded (T-909: no volume; the shell plays at full level while its sound button is on).
describe('T-803 desk audio requests to the shell', () => {
  const win = {}, frame = {}, allowed = new Set(['http://127.0.0.1:3300']);
  const ev = (data, over = {}) => ({ source: frame, origin: 'http://127.0.0.1:3300', data, ...over });
  it('answers a state question and a bounded play of a known tone', () => {
    expect(deskAudioRequest(ev({ mm: 'shell-audio?', v: 1 }), win, allowed, fx.TONES)).toEqual({ kind: 'state' });
    expect(deskAudioRequest(ev({ mm: 'shell-play', v: 1, name: 'siren', times: 9 }), win, allowed, fx.TONES))
      .toEqual({ kind: 'play', name: 'siren', times: 3 });
    // an old desk's volume is ignored: full level
    expect(deskAudioRequest(ev({ mm: 'shell-play', v: 1, name: 'chime', volume: 0.2 }), win, allowed, fx.TONES))
      .toEqual({ kind: 'play', name: 'chime', times: 1 });
  });
  it('ignores other origins, this window itself and unknown tones', () => {
    expect(deskAudioRequest(ev({ mm: 'shell-audio?', v: 1 }, { origin: 'http://evil.test' }), win, allowed, fx.TONES)).toBe(null);
    expect(deskAudioRequest(ev({ mm: 'shell-audio?', v: 1 }, { source: win }), win, allowed, fx.TONES)).toBe(null);
    expect(deskAudioRequest(ev({ mm: 'shell-play', v: 1, name: 'toString', volume: 1 }), win, allowed, fx.TONES)).toBe(null);
  });
});

// T-909 (owner 17 Oct): ONE sound on / off button in the shell's top bar, on every page; no volume.
describe('T-909 the one sound on / off button', () => {
  const store = () => { const m = new Map(); return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)) }; };
  it('saves on / off only; an old saved volume is ignored and an old mute is honoured', () => {
    const s = store();
    expect(readPrefs(s)).toEqual({ muted: false });
    s.setItem(PREFS_KEY, JSON.stringify({ muted: true, volume: 0.35, v: 2 }));
    expect(readPrefs(s)).toEqual({ muted: true });
    s.setItem(PREFS_KEY, JSON.stringify({ muted: false, volume: 0 }));   // old "volume 0" no longer silences: the button is on
    expect(readPrefs(s)).toEqual({ muted: false });
    s.setItem(PREFS_KEY, 'not json');
    expect(readPrefs(s)).toEqual({ muted: false });
    writePrefs(s, true);
    expect(JSON.parse(s.getItem(PREFS_KEY))).toEqual({ muted: true, v: 3 });
    expect(fxContextMuted({ muted: false, volume: 0 })).toBe(false);
  });
  it('a click turns sound on, only unlocks when the browser still blocks it, else turns it off', () => {
    expect(fx.soundAction({ muted: true, ready: false })).toBe('on');
    expect(fx.soundAction({ muted: true, ready: true })).toBe('on');
    expect(fx.soundAction({ muted: false, ready: false })).toBe('unlock');
    expect(fx.soundAction({ muted: false, ready: true })).toBe('off');
    expect(fx.soundButton({ muted: false, ready: true })).toMatchObject({ state: 'on', text: 'Sound on', pressed: true });
    expect(fx.soundButton({ muted: true, ready: true })).toMatchObject({ state: 'off', text: 'Sound off', pressed: false });
    expect(fx.soundButton({ muted: false, ready: false })).toMatchObject({ state: 'blocked', text: 'Enable sound', pressed: true });
  });
  it('the store notifies only on a change and forwards the click to the hook', () => {
    const t = createSoundToggle();
    let n = 0, clicks = 0;
    t.subscribe(() => { n += 1; });
    const detach = t.attach(() => { clicks += 1; });
    t.set({ muted: false, ready: true }); t.set({ muted: false, ready: true });
    expect(n).toBe(1);
    expect(t.get()).toEqual({ muted: false, ready: true, attached: true });
    t.click(); expect(clicks).toBe(1);
    detach(); t.click(); expect(clicks).toBe(1);
    expect(isSoundToggleEvent({ target: { closest: (q) => (q === '[data-sound-toggle]' ? {} : null) } })).toBe(true);
    expect(isSoundToggleEvent({ target: { closest: () => null } })).toBe(false);
  });
  it('T-1399: the Alert box header shows exactly one sound button on every page, with every label reserved (no layout shift)', () => {
    for (const path of ['/dashboard', '/orchestrator', '/personal-trades', '/market-insight', '/session']) {
      currentPath = path;
      const html = renderShell();
      expect(html.match(/data-sound-toggle/g)).toHaveLength(1);
      expect(html).not.toMatch(/type="range"|Sound test|Alert volume/);
    }
    currentPath = '/dashboard';
    const btn = renderToStaticMarkup(<SoundButton />);
    expect(btn).toContain('data-control="sound"');
    expect(btn).toMatch(/Sound on[\s\S]*Sound off[\s\S]*Enable sound/);   // the three labels share one grid cell
    expect(btn).toContain('data-sound="blocked"');                       // a fresh page: one click is needed
  });
});

function fxContextMuted(prefs) {
  return evaluate({ monitor: monitor(), now: NOW, prefs }).ctx.muted;
}
