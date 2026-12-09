// Owner 19 Nov 2026 (paper capital 1-5 lakh): the paper-capital card. Before it the Paper page said every paper result per
// lot and never in rupees on a capital. Fixture bodies of GET /api/ideas/paper-capital (SIMULATED figures); no clock, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('@/hooks/usePaperLedger', () => ({usePaperCapital: capital => globalThis.__capital(capital)}));

import {capitalChoices, capitalLabel, capitalView, familyRows, scenarioRows} from '../components/paper-ledger/paper-capital';
import {usePaperCapitalCard} from '../components/paper-ledger/PaperCapital';

const REASONS = {NOT_AFFORDABLE_RISK: 'not affordable: one lot risks more than the risk budget', HEAT_CAP: 'heat cap: too much risk already open'};
const block = (net, over = {}) => ({ideas: 100, taken: 4, skipped: {NOT_AFFORDABLE_RISK: 90, HEAT_CAP: 6}, lots: 4, shares: 0, net_rupees: net,
  return_pct: net / 1000, max_drawdown_pct: 1.5, worst_day: net < 0 ? {session: '2026-11-17', rupees: net, pct: net / 1000} : null,
  net_rupees_per_month: net * 0.84, taken_per_session: 0.16, wins: 3, ...over});
const body = (capital = 100000) => ({status: 'OK', capital_rupees: capital, label: 'PAPER / SIMULATED', reasons: REASONS, scenario_rupees: [100000, 200000],
  note: 'PAPER / SIMULATED: replayed', slippage: 'the paper cost basis of each session',
  rules: {risk_per_trade_pct: 0.5, risk_budget_rupees: 500, heat_cap_pct: 2, daily_loss_limit_pct: 2},
  sessions: {from: '2026-10-15', to: '2026-11-19', count: 25},
  total: block(-379), families: [{family: 'MY_DEMA_10_20_15_BREAKDOWN', ...block(-379, {ideas: 10, taken: 2, lots: 2})}],
  family_names: {MY_DEMA_10_20_15_BREAKDOWN: 'DEMA 10/20, 15 min breakdown (my strategy)'},
  scenarios: [{capital_rupees: 100000, risk_budget_rupees: 500, risk_budget: block(-379), one_lot_each: block(-68720, {taken: 213, skipped: {}})},
    {capital_rupees: 200000, risk_budget_rupees: 1000, risk_budget: block(-1116), one_lot_each: block(-163592, {taken: 287, skipped: {}})}],
  instruments: [{symbol: 'NIFTY', ideas: 36, lot_size: 65, catalogue_lot: 75, lot_check: 'differs', one_lot_cost_rupees: 13731,
    one_lot_risk_rupees: 2883, capital_for_one_lot_rupees: 576550, pass_by_capital: {100000: 0, 200000: 0}}]});

describe('paper capital model', () => {
  it('says capitals in lakh and offers the served capitals, the chosen one pressed', () => {
    expect(capitalLabel(100000)).toBe('1 lakh');
    expect(capitalLabel(250000)).toBe('2.5 lakh');
    expect(capitalChoices(body(), 100000)).toEqual([{rupees: 100000, label: '1 lakh', pressed: true}, {rupees: 200000, label: '2 lakh', pressed: false}]);
  });
  it('a scenario row reads in rupees and percent, with the risk rule and one lot each apart, and the reasons in words', () => {
    const [one] = scenarioRows(body());
    expect(one.label).toBe('1 lakh');
    expect(one.budget).toBe('₹500');
    expect(one.risk.net).toBe('−₹379');
    expect(one.risk.winRate).toBe('75.0%');
    expect(one.risk.winSample).toBe('3 of 4 paper entries');
    expect(one.risk.meanNet).toBe('−₹95');
    expect(one.risk.skips).toEqual(['90 not affordable: one lot risks more than the risk budget', '6 heat cap: too much risk already open']);
    expect(one.oneLot.net).toBe('−₹68,720');
    expect(one.oneLot.worst).toContain('Tue 17 Nov');
  });
  it('a family reads by its served plain name, never its register id', () => {
    const [{key, ...fam}] = familyRows(body());   // the key is internal; what is shown is the rest
    expect(fam.title).toBe('DEMA 10/20, 15 min breakdown (my strategy)');
    expect(JSON.stringify(fam)).not.toMatch(/MY_DEMA|NOT_AFFORDABLE|HEAT_CAP/);
  });
  it('the view says how many ideas one lot is too big for, from the served count, and flags a lot that differs from the list', () => {
    const v = capitalView(body());
    expect(v.tooBig).toBe(90);
    expect(v.instruments[0].lotCheck).toBe('The lot list says 75: check it');
    expect(v.instruments[0].risk).toBe('₹2,883');
    expect(v.window).toContain('25 sessions');
    expect(capitalView({status: 'UNAVAILABLE'})).toBeNull();
  });
  it('leaves rates and averages missing without any paper entries', () => {
    const data = body();
    data.scenarios[0].risk_budget = block(0, {taken: 0, wins: 0});
    expect(scenarioRows(data)[0].risk).toMatchObject({winRate: '—', winSample: '', meanNet: '—'});
  });
});

describe('paper capital card', () => {
  it('shows an exploratory shortlist beside its baseline, with the paper sample and costs', () => {
    const comparison = {
      status: 'EXPLORATORY', max_candidates_per_session: 3,
      limitations: 'Previously examined paper rows. Drawdown uses booked exits.',
      baseline: block(-1745.50, {taken: 40, wins: 25, profit_factor: 0.6209, max_drawdown_pct: 2.6}),
      shortlist: block(630.90, {ideas: 46, taken: 16, wins: 12, profit_factor: 1.4682, max_drawdown_pct: 0.81,
        skipped: {NOT_PRICED: 25}}),
    };
    globalThis.__capital = () => ({data: {...body(), pullback_comparison: comparison}, error: null});
    let out;
    function Probe() { out = usePaperCapitalCard(); return null; }
    renderToStaticMarkup(<Probe />);
    const html = renderToStaticMarkup(out.detail);
    expect(html).toContain('Rising-market pullback shortlist');
    expect(html).toContain('Up to 3 candidates per session');
    expect(html).toContain('12 of 16');
    expect(html).toContain('75.0%');
    expect(html).toContain('1.47');
    expect(html).toContain('0.81%');
    expect(html).toContain('25 unpriced candidates');
    expect(html).toContain('Previously examined paper rows');
  });

  it('the card carries the simulated label, the capital selector and the table of every capital', () => {
    globalThis.__capital = () => ({data: body(), error: null});
    let out;
    function Probe() { out = usePaperCapitalCard(); return null; }
    renderToStaticMarkup(<Probe />);
    expect(out.provenance).toBe('Simulated · paper · costs included');
    const html = renderToStaticMarkup(out.body);
    expect(html).toContain('data-testid="paper-capital-selector"');
    expect(html).toContain('1 lakh');
    expect(html).toContain('2 lakh');
    expect(html).toContain('Risk per trade ₹500');   // the sentences are in the popup: the face stays glance rows (T-2532)
    const detail = renderToStaticMarkup(out.detail);
    expect(detail).toContain('Booked drawdown');
    expect(detail).toContain('3 of 4 paper entries');
    expect(detail).toContain('Still-open ideas are skipped');
    expect(detail).toContain('90 of 100 ideas risk more in one lot');
    expect(detail).not.toContain('Rising-market pullback shortlist');
    expect(detail).toContain('data-testid="paper-capital-reading"');   // T-4313 item 5: one sentence on what the table says
    expect(detail).toContain('read each row by ideas taken');
    expect(detail).not.toMatch(/NOT_AFFORDABLE|HEAT_CAP/);
    expect(html).not.toMatch(/NOT_AFFORDABLE|HEAT_CAP|T-\d/);
  });
  it('T-4292: while another capital is replayed the selector and the last figures stay, named by their own capital', () => {
    globalThis.__capital = () => ({data: body(200000), error: null});   // the answer of 2 lakh is on screen; 1 lakh is the one asked
    let out;
    function Probe() { out = usePaperCapitalCard(); return null; }
    renderToStaticMarkup(<Probe />);
    const html = renderToStaticMarkup(out.body);
    expect(html).toContain('data-testid="paper-capital-selector"');
    expect(html).toContain('Replaying 1 lakh; the figures below are for 2 lakh.');
    expect(html).toMatch(/data-testid="paper-capital-summary">2 lakh:/);
    expect(html).toContain('data-updating');
    globalThis.__capital = () => ({data: body(), error: null});
    renderToStaticMarkup(<Probe />);
    expect(renderToStaticMarkup(out.body)).not.toContain('paper-capital-updating');
  });
  it('an unavailable ledger is a stated reason, never an empty table', () => {
    globalThis.__capital = () => ({data: {status: 'UNAVAILABLE', reason: 'the paper ledger holds no live rows yet'}, error: null});
    let out;
    function Probe() { out = usePaperCapitalCard(); return null; }
    renderToStaticMarkup(<Probe />);
    expect(out.state).toBe('na');
    expect(out.reason).toBe('the paper ledger holds no live rows yet');
  });
});
