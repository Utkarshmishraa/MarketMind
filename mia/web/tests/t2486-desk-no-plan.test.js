// T-2486 (owner 30 Oct): Today's plan lives on the Dashboard; the Desk shows no plan strip, no 'plan' row and no plan
// range sentence. Fails on the old code (the Desk model built a 'plan:today' row from the premarket-plan read).
import {createRequire} from 'node:module';
import {readFileSync, existsSync} from 'node:fs';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const PLAN = {as_of: '2026-10-30T09:15:00+05:30', session: 'LIVE', backdrop: {indices: {NIFTY: {spot: 25184.3, pdh: 25300, pdl: 25100}}, regime: {canonical: 'TREND_UP'}}, checklist: []};

describe("T-2486 the Desk no longer shows Today's plan", () => {
  it('a plan read produces no plan row and no plan strip', () => {
    const src = M.srcBundle({monitor: {active: [], waiting: [], alerts: [], queue: {items: [], watch: []}}, plan: PLAN});
    const desk = M.buildDesk(src, {now: Date.parse('2026-10-30T04:00:00Z')});
    expect(desk.rows.some(r => r.kind === 'plan' || r.key === 'plan:today')).toBe(false);
    expect((desk.reviewRows || []).some(r => r.kind === 'plan')).toBe(false);
    expect(existsSync(new URL('../components/desk/TodayPlanStrip.jsx', import.meta.url))).toBe(false);
    expect(readFileSync(new URL('../components/desk/DeskApp.jsx', import.meta.url), 'utf8')).not.toContain('TodayPlanStrip');
  });
});
