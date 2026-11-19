// @vitest-environment node
// T-3092 (owner decision 6 Nov 2026, reversing T-2953 "Verified only alert"): the rail lists every idea's alert, stating
// its status (the T-2952 NIFTY-day line on the old Desk card went with the old Desk).
// SIMULATED data, fixed clock; behaviour only, no pixels.
import {describe, expect, it, vi} from 'vitest';

vi.mock('next/navigation', () => ({usePathname: () => '/ideas', useRouter: () => ({push: () => {}}), useSearchParams: () => new URLSearchParams('')}));
const {alertBox} = await import('../components/alerts-global/alert-box');


const NOW = Date.parse('2026-11-05T05:00:00Z');   // 10:30 IST
const at = min => new Date(NOW - min * 60000).toISOString();
const card = (id, over = {}) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: at(2),
  payload: {symbol: 'SIMCO', event_type: 'ACTIVATED', side: 'BUY', price: 121.68, idea_id: id,
    contract: {tradingsymbol: `SIMCO26NOV${id}CE`, option_type: 'CE', lot_size: 100, underlying: 'SIMCO'}, detail: {stop: 100, targets: [150]}},
  risk_gate: {verdict: 'PASS', checks: []}, ...over});
const WITH = {ok: true, answer: 'yes', detail: 'NIFTY +0.42% since the open, +0.05% over the last 60 min',
  text: 'With the NIFTY day: yes (NIFTY +0.42% since the open, +0.05% over the last 60 min)'};
const AGAINST = {ok: false, answer: 'no', detail: 'NIFTY -0.35% since the open, -0.20% over the last 60 min; a bullish card needs it up at least 0.2% since the open and not down more than 0.1% over the last 60 min'};
AGAINST.text = `With the NIFTY day: no (${AGAINST.detail})`;
const VERIFIED = card('V1', {desk_action: 'TAKE', why_take: `Type proven · ${WITH.text} · Risk checks pass`, nifty_day: WITH});
const AGAINST_DAY = card('A1', {desk_action: 'WATCH', not_actionable: 'Not with the NIFTY day', watch_reason: AGAINST.text, nifty_day: AGAINST});
describe('T-3092: the rail lists every idea and states its status', () => {
  const row = (id, event_type, verification) => ({event_id: `E-${id}`, alert_key: `k-${id}`, event_type, category: 'OPTION_IDEA', tier: 'action', event_at: at(1), idea_id: id, verification});
  it('a not-verified idea alerts and says so; the verified one is distinct', () => {
    const alerts = [row('V1', 'READY_TO_TAKE', {ready: true, text: 'Ready, verified'}), row('A1', 'ACTIVATED', {ready: false, text: `Not verified: ${AGAINST.text}`})];
    const box = alertBox({now: NOW, monitor: {alerts, active: [], alerts_derived: [], queue: {items: [VERIFIED, AGAINST_DAY]}}});
    expect(box.items.find(i => i.id === 'k-V1')).toMatchObject({word: 'READY, VERIFIED', tier: 'dec'});
    expect(box.items.find(i => i.id === 'k-V1').line).not.toMatch(/Ready, verified/);   // T-4239: the row's own word says it; no repeat in its line
    expect(box.items.find(i => i.id === 'k-A1').line).toMatch(/^Not verified: /);
    expect(box.needYou).toBe(2);
  });
  it('the owner\'s position stop still alerts while every idea is unverified', () => {
    const stop = {event_id: 'e-stop', alert_key: 'k-stop', event_type: 'STOP_HIT', tier: 'critical', category: 'PERSONAL_TRADE',
      event_at: at(1), position_id: 'P7', tradingsymbol: 'SIMCO26NOV120CE'};
    const box = alertBox({now: NOW, monitor: {alerts: [stop], active: [], alerts_derived: [], queue: {items: [AGAINST_DAY]}}});
    expect(box.items.map(i => [i.id, i.tier])).toEqual([['k-stop', 'crit']]);
  });
});
