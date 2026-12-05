// T-2182 (follow-up of T-2139): the Tracker's MIA_STOP_REACHED notice (core's trailed / rule stop or invalidation crossed
// while your plan / GTT stop is the stop in force) is a QUIET info item with plain words: no sound, no banner, no flash,
// never counted as needing you. Before: alerts-fx had no mapping, so the notice was dropped from the alert box and Desk.
// SIMULATED alert, fixed clock.
import { describe, expect, it } from 'vitest';

const fx = (await import('../lib/desk-logic/alerts-fx.js')).default;
const { alertBox } = await import('../components/alerts-global/alert-box');

const NOW = Date.parse('2026-10-29T11:00:00+05:30');
const alert = {
  event_id: 'E-MSR', alert_key: 'k-msr', event_type: 'MIA_STOP_REACHED', position_id: 'P1', category: 'PERSONAL_TRADE',
  tradingsymbol: 'SIMULATED26OCT2140PE', name: 'SIMULATED 2140 PE', event_at: new Date(NOW - 30_000).toISOString(),
  title: 'SIMULATED: core trail 54.25 crossed; your broker GTT stop 45.0 is the stop in force and still holds.',
};
const ctx = { fired: new Set(), acked: () => false, quiet: false, flood: false, reduced: false, muted: false, soundReady: true };

describe('T-2182 MIA_STOP_REACHED is a quiet info notice', () => {
  it('maps to an info effect with plain words: no sound, no banner, no flash', () => {
    expect(fx.CONFIG.alert_types.MIA_STOP_REACHED).toBe('MIA_STOP_REACHED');
    const [e] = fx.plan(fx.classify({ now: NOW, alerts: [alert], active: [] }), ctx);
    expect(e).toBeTruthy();
    expect([e.severity, e.sound, e.banner, e.visual]).toEqual(['info', null, false, 'static']);
    expect(fx.CONFIG.events.MIA_STOP_REACHED.label).toMatch(/Rule trail reached \(your stop still holds\)/);
  });

  it('the alert box folds it as INFO with its own word, never a badge or a CRITICAL item', () => {
    const box = alertBox({ now: NOW, monitor: { alerts: [alert], active: [], alerts_derived: [], queue: { items: [] } } });
    expect(box.info.map((i) => i.id)).toEqual(['k-msr']);
    expect(box.info[0].word).toBe('RULE TRAIL');
    expect(box.needYou).toBe(0);
    expect(box.critical).toBe(0);
    expect(box.items).toEqual([]);
  });
});
