// T-461 (risk second opinion): today's charges in R on the Personal trades v2 day block when 1R is known; rupees only
// with "R unknown" otherwise; no charges figure stays a dash.
import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import { stripFigures } from '../components/personal-v2/model.js';

describe('charges today in R', () => {
  const today = Date.parse('2026-10-08T11:45:00+05:30');
  const leg = {status: 'CLOSED', exit_at: '2026-10-08T10:00:00+05:30', charges_today: 600, charges_today_basis: 'broker charges incl. square-off'};
  it('is rupees and R (acct) when 1R is known', () => {
    const s = stripFigures({ day: { costs: 600 }, positions: [leg], now: today, riskDay: { one_r: 6000 } });
    expect(s.charges.value).toBe(600);
    expect(s.charges.r).toBeCloseTo(0.1);
    expect(s.charges.rText).toMatch(/^= 0\.10 R \(acct\)$/);
  });
  it('says R unknown when 1R was not read', () => {
    const s = stripFigures({ day: { costs: 600 }, positions: [leg], now: today, riskDay: null });
    expect(s.charges.r).toBeNull();
    expect(s.charges.rText).toBe('R unknown (1R not read)');
  });
  it('a remote client shows the same sourced 1R value when the risk-day payload is available', () => {
    const s = stripFigures({ day: { costs: 600 }, positions: [leg], now: today, riskDay: { one_r: 6000 }, phone: true });
    expect(s.charges.r).toBeCloseTo(0.1);
    expect(s.charges.rText).toBe('= 0.10 R (acct)');
  });
  it('no charges figure: no R text, never a zero', () => {
    const s = stripFigures({ day: {}, riskDay: { one_r: 6000 } });
    expect(s.charges.value).toBeNull();
    expect(s.charges.rText).toBeNull();
  });
  it('the page labels it "Charges today" and shows the R text', () => {
    const src = fs.readFileSync(path.join(__dirname, '..', 'components', 'personal-v2', 'PersonalTradesV2.jsx'), 'utf8');
    expect(src).toMatch(/k\('Charges today', .*strip\.charges\.rText/);
  });
});
