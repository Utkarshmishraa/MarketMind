// Owner 16 Nov 2026 ("Alerts are coming as a banner, as a side menu and as a bell icon: make it useful and not run the
// same details in 3 places"): one job per surface (components/alerts-global/surfaces.js). The banner is only a NEW
// act-now alert, once, one line (what, entry, stop, T1) with one action, a second alert a count; the bell is the unread
// count and today's history with each alert's state now, filtered by kind; the rail is the live working list, compact
// rows with the one number that changed. All three read one Alert box answer and one acknowledgement. Sounds follow the
// banner rule. Fails on the old code: the rail repeated every sentence, the bell opened that same list, there was no
// history state and a new unverified idea rang. SIMULATED alerts; fixed clock.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {alertBox} from '../components/alerts-global/alert-box.js';
import {BANNER_MS, BANNER_NEW_MS, bannerLine, bannerView, bellView, changedNumber, railRows, stateNow} from '../components/alerts-global/surfaces.js';
import {soundsToPlay} from '../components/alerts-global/model.js';
import {actNowEffect} from '../lib/alert-view.js';
import AlertHistory from '../components/alerts-global/AlertHistory.jsx';
import {AlertRow} from '../components/alerts-global/AlertBox.jsx';

const NOW = Date.parse('2026-11-16T05:00:00Z');   // 10:30 IST
const idea = (over = {}) => ({id: 'i1', tier: 'dec', word: 'READY, VERIFIED', event: 'READY_VERIFIED', source: 'alert', kind: 'idea', actNow: true,
  contract: 'DRREDDY 1370 PE', line: 'Buy above 21.40 on a closed 5 min bar. Decide in Ideas; you buy in Kite if you choose.',
  levels: 'Entry 21.40 · Stop 18.20 · Risk 1 lot: ₹2,400', plan: {entry: 21.4, stop: 18.2, t1: 26.5}, nowPrice: 22.1,
  at: NOW - 5000, desk: true, focus: 'ev1', ...over});
const watch = idea({id: 'i2', tier: 'act', word: 'NEW IDEA', event: 'NEW_IDEA', actNow: false, contract: 'KEI 4100 CE', at: NOW - 3000,
  plan: {entry: 80, stop: 70, t1: 95}, nowPrice: null, line: 'A new idea, not verified yet.'});
const stop = {id: 's1', tier: 'crit', word: 'YOUR STOP', event: 'STOP_HIT', source: 'alert', kind: 'trade', actNow: true,
  contract: 'NIFTY26NOV25000PE', line: 'Stop level reached: your plan says exit', plan: {entry: 200, stop: 184, t1: 240}, nowPrice: 182.4,
  at: NOW - 2000, trade: '/trades?trade=P1', desk: false};
const box = (items, extra = {}) => ({items, seen: [], info: [], snoozed: [], needYou: items.length, critical: items.filter(i => i.tier === 'crit').length,
  state: 'ok', ...extra});

describe('the banner: a NEW act-now alert only, once, one line and one action', () => {
  it('a verified idea banners with what, entry, stop and T1 and "Open idea"; a watch idea never does', () => {
    const b = bannerView([idea(), watch], NOW);
    expect(b).toMatchObject({id: 'i1', line: 'READY, VERIFIED · DRREDDY 1370 PE: Entry 21.40 · Stop 18.20 · T1 26.50', action: 'Open idea', more: 0});
    expect(b.href).toBe('/ideas?focus=ev1');
    expect(bannerView([watch], NOW)).toBeNull();
    expect(bannerView([{...idea(), kind: 'system'}], NOW)).toBeNull();
  });
  it('a second act-now alert stacks as a count; the critical one leads; a trade opens on Trades', () => {
    const b = bannerView([idea(), stop], NOW);
    expect(b).toMatchObject({id: 's1', more: 1, action: 'Open trade', href: '/trades?trade=P1'});
  });
  it('once, for a short time: gone BANNER_MS after it first showed; an old alert never banners', () => {
    const shown = new Map([['i1', NOW]]);
    expect(bannerView([idea()], NOW + BANNER_MS - 1, shown)).not.toBeNull();
    expect(bannerView([idea()], NOW + BANNER_MS + 1, shown)).toBeNull();
    expect(bannerView([idea({at: NOW - BANNER_NEW_MS - 1})], NOW)).toBeNull();
  });
});

describe('the bell: unread count and today by time with the state now, filtered by kind', () => {
  it('folds every list of the box into one history, newest first, each with its state', () => {
    const b = box([idea()], {seen: [stop], info: [{...idea({id: 'i3', event: 'TARGET_HIT', word: 'TARGET', kind: 'trade', at: NOW - 60000})}],
      snoozed: [idea({id: 'i4', lapsed: true, at: NOW - 90000})]});
    const v = bellView(b);
    expect(v.unread).toBe(1);
    expect(v.rows.map(r => [r.id, r.state, r.unread])).toEqual([['s1', 'Stopped', false], ['i1', 'Sent', true], ['i3', 'Target hit', false], ['i4', 'Ended', false]]);
    expect(bellView(b, 'trade').rows.map(r => r.id)).toEqual(['s1', 'i3']);
    expect(stateNow({event: 'NEW_IDEA', life: 'NOT_CONFIRMED'})).toBe('Not sent');
    expect(stateNow({event: 'IDEA_TAKEN'})).toBe('Taken');
  });
});

describe('the rail: the live working list with the one number that changed', () => {
  it('now against entry and the distance to the stop; lapsed ideas and taken ideas are history', () => {
    expect(changedNumber(idea())).toBe('Now 22.10 vs entry 21.40 (+3.3%) · 17.6% to stop');
    expect(changedNumber(watch)).toBe('12.5% to stop');
    expect(railRows([idea(), idea({id: 'x', lapsed: true}), idea({id: 'y', event: 'IDEA_TAKEN'})]).map(r => r.id)).toEqual(['i1']);
  });
});

describe('no alert renders its full detail in two surfaces at once', () => {
  it('the sentence and the levels line live on the card; the banner, the rail and the bell each show only their part', () => {
    const items = [idea(), stop];
    const b = bannerView(items, NOW);
    const rail = railRows(items).map(i => renderToStaticMarkup(<AlertRow item={i} now={NOW} readOnly />)).join('');
    const bell = renderToStaticMarkup(<AlertHistory rows={bellView(box(items)).rows} />);
    for (const i of items) {
      for (const html of [rail, bell, b.line]) {
        expect(html).not.toContain(i.line);
        if (i.levels) expect(html).not.toContain(i.levels);
      }
    }
    // the banner's levels are in no other surface; the rail's number is in no other surface
    expect(rail).not.toContain(b.line);
    expect(bell).not.toContain(b.line);
    expect(bell).not.toContain('Entry 21.40');
    const number = changedNumber(idea());
    expect(rail).toContain(number);
    expect(bell).not.toContain(number);
    expect(b.line).not.toContain(number);
  });
});

describe('one source: the Alert box answer feeds all three, and Seen clears them all', () => {
  const held = {position_id: 'P1', key: 'P1', tradingsymbol: 'NIFTY26NOV25000PE', name: 'NIFTY 25000 PE', side: 'BUY', avg_price: 200, current_stop: 184, ltp: 182.4, targets: [240]};
  const stopHit = {event_id: 'E-STOP-1', event_type: 'STOP_HIT', position_id: 'P1', tradingsymbol: 'NIFTY26NOV25000PE', name: 'NIFTY 25000 PE',
    category: 'PERSONAL_TRADE', event_at: new Date(NOW - 3000).toISOString()};
  const monitor = {alerts: [stopHit], active: [held]};
  it('a stop on your trade: act now, its plan from the position; once seen it leaves the banner and the rail and stays in the bell', () => {
    const open = alertBox({monitor, now: NOW});
    const row = open.items.find(i => i.id === 'E-STOP-1');
    expect(row).toMatchObject({kind: 'trade', actNow: true, plan: {entry: 200, stop: 184, t1: 240}, nowPrice: 182.4});
    expect(bannerView(open.items, NOW)?.id).toBe('E-STOP-1');
    const seen = alertBox({monitor, now: NOW, isAcked: id => id === 'E-STOP-1'});
    expect(bannerView(seen.items, NOW)).toBeNull();
    expect(railRows(seen.items).map(i => i.id)).not.toContain('E-STOP-1');
    expect(bellView(seen).rows.find(r => r.id === 'E-STOP-1')).toMatchObject({state: 'Stopped', unread: false});
  });
});

describe('sounds follow the banner rule only', () => {
  it('a new unverified idea and a near stop are silent; a verified idea and a stop ring', () => {
    const base = {isNew: true, visual: 'flash', sound: 'chime'};
    const effects = [{...base, id: 'a', event: 'NEW_IDEA', everyEvent: true, verified: false},
      {...base, id: 'b', event: 'READY_VERIFIED', everyEvent: true, verified: true},
      {...base, id: 'c', event: 'STOP_APPROACHING', severity: 'warn', sound: 'siren'},
      {...base, id: 'd', event: 'STOP_HIT', severity: 'critical', sound: 'siren'},
      {...base, id: 'e', event: 'SERVICE_DOWN', severity: 'critical', sound: 'siren', service: {service: 'ideas'}}];
    expect(soundsToPlay(effects).map(e => e.id)).toEqual(['b', 'd']);
    expect(effects.filter(actNowEffect).map(e => e.id)).toEqual(['b', 'd']);
  });
});
