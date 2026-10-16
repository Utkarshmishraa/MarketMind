// T-394.3 global CRITICAL banner + one-tab sound ownership. SIMULATED monitor payloads only (never market evidence).
import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';

let currentPath = '/dashboard';
let hookState = { items: [], readOnly: false, soundBlocked: false, announce: '', ack: () => {}, enableSound: () => {} };
vi.mock('next/navigation', () => ({ usePathname: () => currentPath, useRouter: () => ({ push: () => {} }) }));
vi.mock('../components/CardGuide', () => ({ default: () => null }));
vi.mock('../components/alerts-global/useGlobalAlerts', () => ({ useGlobalAlerts: () => hookState }));

import AppShell from '../components/AppShell.jsx';
import CriticalBanner from '../components/alerts-global/CriticalBanner.jsx';
import fx from '../components/alerts-global/fx.js';
import { deskAudioRequest } from '../components/alerts-global/useGlobalAlerts.js';
import { createShellSound, DESK_WAIT_MS } from '../components/alerts-global/coordinator.js';
import { ackBody, bannerItems, bannerLine, canAcknowledge, evaluate, isBannerEffect, readDaySet, soundsToPlay, unacked, writeDaySet }
  from '../components/alerts-global/model.js';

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
    expect(ackBody(items[0])).toEqual({ key: 'E-STOP-1', symbol: 'NIFTY 24500 CE', kind: 'STOP_HIT', tier: 'critical', source: 'athena-shell' });
  });

  it('mute, an already handled id and an earlier day never sound; mute keeps the banner', () => {
    const muted = evaluate({ monitor: monitor(), now: NOW, prefs: { muted: true, volume: 0.7 } });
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

describe('banner: on every page, both shells; Acknowledge not offered on a read-only session', () => {
  const item = bannerItems(evaluate({ monitor: monitor(), now: NOW }).effects, monitor(), NOW)[0];

  it.each(['/dashboard', '/personal-trades', '/news', '/settings', '/chart', '/market-insight'])('renders on %s in shell v1 and v2', (p) => {
    currentPath = p;
    hookState = { ...hookState, items: [item], readOnly: false };
    for (const shell of ['v1', 'v2', undefined]) {   // undefined = the default (v2 since D-30, 9 Oct)
      const html = renderToStaticMarkup(<AppShell initialShell={shell}>page</AppShell>);
      expect(html).toContain('data-global-alert="STOP_HIT"');
      expect(html).toContain('rule stop 184.00 reached');
      expect(html).toContain('Show on the desk');
      expect(html).toContain('>Acknowledge<');
    }
    // v1 header unchanged apart from the banner below it (?shell=v1)
    expect(renderToStaticMarkup(<AppShell initialShell="v1">page</AppShell>)).toContain('<header class="topbar"');
  });

  it('no banner without a critical alert; no "Show on the desk" on the desk page itself', () => {
    currentPath = '/news';
    hookState = { ...hookState, items: [] };
    for (const shell of ['v1', 'v2']) expect(renderToStaticMarkup(<AppShell initialShell={shell}>page</AppShell>)).not.toContain('data-global-alert');
    currentPath = '/orchestrator';
    hookState = { ...hookState, items: [item] };
    for (const shell of ['v1', 'v2']) expect(renderToStaticMarkup(<AppShell initialShell={shell}>page</AppShell>)).not.toContain('Show on the desk');
  });

  it('read-only (and unknown) sessions get no Acknowledge control', () => {
    expect(canAcknowledge(false)).toBe(true);
    expect(canAcknowledge(true)).toBe(false);
    expect(canAcknowledge(undefined)).toBe(false);
    const ro = renderToStaticMarkup(<CriticalBanner items={[item]} readOnly={true} />);
    expect(ro).not.toContain('>Acknowledge<');
    expect(ro).toContain('read-only: acknowledge on the PC');
    expect(ro).toContain('Show on the desk');
    expect(renderToStaticMarkup(<CriticalBanner items={[item]} readOnly={undefined} />)).not.toContain('>Acknowledge<');
    expect(renderToStaticMarkup(<CriticalBanner items={[item, { ...item, id: 'x' }]} readOnly={false} soundBlocked />))
      .toMatch(/\+1 more[\s\S]*Enable sound[\s\S]*Acknowledge/);
  });

  it('keeps one announced copy and hides the visual duplicate from assistive technology', () => {
    const html = renderToStaticMarkup(<CriticalBanner items={[item]} readOnly={false} announce={`Critical: ${bannerLine(item)}`} />);
    expect(html.match(/data-testid="global-alert-visible-text"/g)).toHaveLength(1);
    expect(html).toMatch(/data-testid="global-alert-visible-text" aria-hidden="true"/);
    expect(html).toContain(`role="alert" aria-live="assertive">Critical: ${bannerLine(item)}</div>`);
  });
});

describe('sound ownership: exactly one tab or frame plays', () => {
  const origin = () => {
    const m = new Map();
    return { get length() { return m.size; }, key: (i) => [...m.keys()][i] ?? null, getItem: (k) => (m.has(k) ? m.get(k) : null),
      setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) };
  };
  const ATHENA = 'http://127.0.0.1:3000', DESK = 'http://127.0.0.1:8001';
  function shells(n) {
    let t = 1000;
    const storage = origin(), posts = [];
    const now = () => t;
    const list = Array.from({ length: n }, (_, i) => createShellSound({ storage, id: `S${i}`, now,
      post: (target, msg, o) => posts.push({ target, msg, o }), originAllowed: (o) => o === ATHENA || o === DESK }));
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
    expect(list[0].handleMessage({ data: { mm: 'desk-hello', v: 1, prefs: { muted: false, volume: 0.5 } }, source: frame, origin: DESK })).toBe(true);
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
    list[1].handleMessage({ data: { mm: 'desk-hello' }, source: {}, origin: ATHENA });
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
// only known tones, volume and plays bounded.
describe('T-803 desk audio requests to the shell', () => {
  const win = {}, frame = {}, allowed = new Set(['http://127.0.0.1:3300']);
  const ev = (data, over = {}) => ({ source: frame, origin: 'http://127.0.0.1:3300', data, ...over });
  it('answers a state question and a bounded play of a known tone', () => {
    expect(deskAudioRequest(ev({ mm: 'shell-audio?', v: 1 }), win, allowed, fx.TONES)).toEqual({ kind: 'state' });
    expect(deskAudioRequest(ev({ mm: 'shell-play', v: 1, name: 'siren', volume: 7, times: 9 }), win, allowed, fx.TONES))
      .toEqual({ kind: 'play', name: 'siren', volume: 1, times: 3 });
  });
  it('ignores other origins, this window itself, unknown tones and bad volumes', () => {
    expect(deskAudioRequest(ev({ mm: 'shell-audio?', v: 1 }, { origin: 'http://evil.test' }), win, allowed, fx.TONES)).toBe(null);
    expect(deskAudioRequest(ev({ mm: 'shell-audio?', v: 1 }, { source: win }), win, allowed, fx.TONES)).toBe(null);
    expect(deskAudioRequest(ev({ mm: 'shell-play', v: 1, name: 'toString', volume: 1 }), win, allowed, fx.TONES)).toBe(null);
    expect(deskAudioRequest(ev({ mm: 'shell-play', v: 1, name: 'siren', volume: 'loud' }), win, allowed, fx.TONES)).toBe(null);
  });
});
