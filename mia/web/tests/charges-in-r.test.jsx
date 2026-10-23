// T-461 (risk second opinion) superseded by T-885 (T-882 client half): today's charges on the Personal trades day
// block are rupees only. There is no account R unit any more, so no "R (acct)" text, even if an older risk-day body
// still carries a one_r; no charges figure stays a dash.
import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import { stripFigures } from '../components/personal/model.js';

describe('charges today (rupees only, T-885)', () => {
  const today = Date.parse('2026-10-08T11:45:00+05:30');
  const leg = {status: 'CLOSED', exit_at: '2026-10-08T10:00:00+05:30', charges_today: 600, charges_today_basis: 'broker charges incl. square-off'};
  it('is rupees with its basis and no R text (T-882 risk-day: one_r null)', () => {
    const s = stripFigures({ day: { costs: 600 }, positions: [leg], now: today, riskDay: { one_r: null } });
    expect(s.charges.value).toBe(600);
    expect(s.charges.sub).toBe('broker charges incl. square-off');
    expect(s.charges).not.toHaveProperty('rText');
    expect(JSON.stringify(s.charges)).not.toMatch(/R \(acct\)|1R/);
  });
  it('an older body with a one_r still shows no account R', () => {
    const s = stripFigures({ day: { costs: 600 }, positions: [leg], now: today, riskDay: { one_r: 6000 } });
    expect(JSON.stringify(s)).not.toMatch(/R \(acct\)|1R/);
  });
  it('no charges figure: never a zero', () => {
    const s = stripFigures({ day: {}, riskDay: null });
    expect(s.charges.value).toBeNull();
  });
  it('the page labels it "Charges today" in rupees only', () => {
    // T-1402: Charges today moved from the day band into the Net today KPI's drawer (inventory TRD-05), still rupees only
    const src = fs.readFileSync(path.join(__dirname, '..', 'components', 'personal', 'trades-kpis.jsx'), 'utf8');
    expect(src).toMatch(/const charges = num\(day\?\.costs\) \?\? num\(strip\?\.charges\?\.value\);/);
    expect(src).toMatch(/Charges today: <b>\{charges === null \? 'not available' : sentenceMoney\(charges\)\}<\/b> · \{strip\?\.charges\?\.sub/);
    expect(src).not.toContain('charges.rText');
  });
});
