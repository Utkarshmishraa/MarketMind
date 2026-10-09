// T-513 (re-review 9 Oct D-02, D-03): the same live position shows the same risk at the stop and the same daily
// budget used on Personal trades, the desk and Dashboard v2. Fixtures: live 9 Oct 09:24 IST bodies (trimmed).
import { createRequire } from 'node:module';
import { describe, expect, it } from 'vitest';
import { riskNowLine } from '../lib/personal-trades.js';
import { riskSentence } from '../components/personal-v2/plain.js';
import { budgetLine } from '../components/personal-v2/model.js';
import { dailyBudgetView } from '../components/dashboard-v2/model.js';

const require = createRequire(import.meta.url);
const desk = require('../../../../orchestrator/dashboard/desk-model.js');

const item = { tradingsymbol: 'NIFTY26O1322200CE', quantity: 390, side: 'BUY', ltp: 229.2,
  risk: { rupees_to_stop: 3155.75, one_r: 1628.69 },
  risk_now: { stop: 214.3, stop_source: 'MIA_RULE', risk_at_stop: 8563.48, risk_at_stop_r: 5.26, exit_charges: 184.1, exit_slippage: 417.89, entry_charges: 83.49, r_multiple_now: 1.13 },
  sizing: { budget: 1628.69, risk_at_stop: 45045.0, one_lot_risk: 7507.5, lots_that_fit: 0, flag: 'SKIP_SIZE' } };
const monitorRow = { name: 'NIFTY 13th w OCT 22200 CE', tradingsymbol: 'NIFTY26O1322200CE', quantity: 390, avg_price: 234.5, stop: 119, current_stop: 214.3, closing: false };
const riskDay = { daily_limit_r: 3, one_r: 1628.69, daily_budget: 4886.07, realised_net: 0, open_risk: 8563.48, used: 8563.48, remaining: -3677.41, used_pct: 175.3,
  legs: [{ name: 'NIFTY 13th w OCT 22200 CE', pnl_at_stop: -8563.48, current_stop: 214.3 }], unavailable: {} };
const riskBudget = { one_r: 1628.69, daily_budget_rupees: 4886.07, confirmed: true, unavailable: {} };   // no `daily` key (live)

describe('T-513 one risk at the stop, one daily budget figure', () => {
  it('Personal trades and the desk read the same risk at the current stop (₹8,563.48), never 3,155.75 or 45,045', () => {
    expect(riskNowLine(item).text).toContain('₹8,563.48');
    expect(riskSentence(item).text).toContain('₹8,563.48');
    expect(desk.riskAtStopNow(item, null)).toBe(8563.48);
    expect(desk.riskAtStopNow(monitorRow, riskDay)).toBe(8563.48);
    expect(JSON.stringify([riskNowLine(item), riskSentence(item)])).not.toMatch(/3,155\.75|45,045/);
  });
  it('Dashboard v2 shows the same 175.3 % and rupees as Personal trades (both GET /risk-day)', () => {
    const dash = dailyBudgetView(riskBudget, { active: [monitorRow] }, { riskDay });
    expect(dash.main).toBe('175.3 % · ₹8,563.48 of ₹4,886.07');
    expect(budgetLine(riskDay)).toContain('used 175.3 %');
    expect(budgetLine(riskDay)).toContain('₹4,886.07');
  });
  it('the old Personal card names the sizing figure for what it is (entry stop, gross)', async () => {
    const src = (await import('node:fs')).readFileSync(new URL('../components/personal/OpenPositionCard.jsx', import.meta.url), 'utf8');
    expect(src).toContain('Entry-size risk (entry stop, gross)');
    expect(src).not.toContain('<dt>Risk at rule stop</dt>');
  });
});
