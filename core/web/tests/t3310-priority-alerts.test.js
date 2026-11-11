// T-3310 (owner 12 Nov 2026: "make sure their alerts reach the Desk on priority and with alerts"): an idea alert whose setup is
// on the night's paper priority list (the server stamps `priority` {label, evidence}) always rings on its own, never folds into
// the "+N more" notice, states its label and evidence, and always gets its own Chrome notice. Only loudness: the alert exists
// because the server raised it. SIMULATED data, fixed clock. Fails on the old code: applyFlow grouped it with the rest, the detail
// had no label, and chromePlan folded it into the summary notice.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {evaluate, soundsToPlay} from '../components/alerts-global/model';
import {chromePlan, notificationText} from '../components/alerts-global/chrome-notify.js';

const require = createRequire(import.meta.url);
const FX = require('../lib/desk-logic/alerts-fx.js');

const NOW = Date.parse('2026-11-12T04:59:30Z');   // 10:29:30 IST
const FIRED = '2026-11-12T04:59:10.000Z';
const PRIORITY = {label: 'Priority: small edge on paper', evidence: '42 paper trades over 9 sessions, under stress Rs +12,000'};
const alert = (n, over = {}) => ({event_id: `e${n}`, alert_key: `a${n}`, event_type: 'IDEA', category: 'OPTION_IDEA', tier: 'action',
  event_at: FIRED, fired_at: FIRED, idea_id: `i${n}`, tradingsymbol: `S${n}26NOV100CE`, symbol: `S${n}`, rank: 20 - n, direction: 'bullish',
  verification: {ready: false, text: 'Not verified: Watch only'}, ...over});
const monitor = (alerts) => ({alerts, active: [], alerts_derived: [], queue: {items: []},
  alerts_policy: {enabled: true, idea_flow: {window_seconds: 300, rings_per_window: 2}}});

describe('T-3310 a setup on the paper priority list', () => {
  const ten = Array.from({length: 10}, (_, i) => alert(i + 1));
  const listed = alert(10, {rank: 0, priority: PRIORITY});   // ranked last by the server's order on purpose
  const {effects} = evaluate({monitor: monitor([...ten.slice(0, 9), listed]), now: NOW});
  const mine = effects.find(e => e.id === 'a10');

  it('rings on its own however many ideas share its window', () => {
    expect(mine.flow).toBeUndefined();
    expect(mine.sound).toBeTruthy();
    expect(soundsToPlay(effects).map(e => e.id)).toContain('a10');
    expect(effects.filter(e => e.flow === 'grouped').map(e => e.id)).not.toContain('a10');
    expect(FX.isBannerEffect(mine)).toBe(true);
  });

  it('states its label and evidence first, and keeps its verification status', () => {
    expect(mine.priority).toEqual(PRIORITY);
    expect(mine.detail.startsWith(`${PRIORITY.label}: ${PRIORITY.evidence}`)).toBe(true);
    expect(mine.detail).toContain('Not verified: Watch only');
    expect(mine.verified).toBe(false);   // priority never makes an idea Ready
  });

  it('an idea not on the list is unchanged (no label, still grouped past the window)', () => {
    const plain = effects.find(e => e.id === 'a9');
    expect(plain.priority).toBeNull();
    expect(plain.detail).not.toContain('Priority');
  });

  it('always gets its own Chrome notice saying Priority, never the "+N more" summary', () => {
    const many = Array.from({length: 6}, (_, i) => ({id: `w${i}`, event: 'NEW_IDEA', everyEvent: true, severity: 'warn', isNew: true,
      sound: 'chime', visual: 'static', symbol: `W${i}`, tradingsymbol: `W${i}CE`, firedAt: NOW - 1000}));
    const top = {...many[0], id: 'p1', symbol: 'P1', tradingsymbol: 'P1CE', priority: PRIORITY};
    const {show} = chromePlan([...many, top], NOW, 600000, {max: 3});
    expect(show.map(e => e.id)).toContain('p1');
    expect(notificationText(top).body).toBe('Priority: small edge on paper. Not verified yet. Check it on the Desk.');
  });
});
