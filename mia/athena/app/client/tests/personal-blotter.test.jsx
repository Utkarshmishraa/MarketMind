import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import DaySummary from '../components/DaySummary.jsx';
import ClosedTradesTable from '../components/personal/ClosedTradesTable.jsx';
import OpenPositionsTable from '../components/personal/OpenPositionsTable.jsx';
import { DayBudget } from '../components/personal/PersonalTrades.jsx';
import { lastAlertAt, levelSummary, sizingChip } from '../lib/personal-trades';

// SIMULATED fixture (not live data): 3 open + 2 closed personal positions in the Tracker's response shape.
const open = (id, extra = {}) => {
  const row = {
  id, tradingsymbol: `NIFTY26O0622${id}00CE`, display_name: `NIFTY 6th w OCT 22${id}00 CE`, underlying: 'NIFTY', option_type: 'CE',
  exchange: 'NFO', product: 'NRML', quantity: 130, lots: 2, lot_size: 65, strike: 22000 + id * 100, expiry: '2026-10-06',
  avg_price: 124.38, ltp: 107.55, pnl: -2187.25, pnl_pct: -13.53, status: 'open',
  levels: { stop: 86, trailing_stop: null, targets: [176, 215, 255], underlying_invalidation: 22457.13 },
  verdict: { action: 'HOLD', tone: 'good', headline: 'Hold — stop 86.00 · T1 176.00' },
  // T-882 Tracker shape (SIMULATED): no personal 1R; the risk at the entry stop and per lot are facts.
  sizing: { budget: null, budget_label: null, risk_at_stop: 4988.75, one_lot_risk: 3150.5,
    lots_that_fit: null, flag: null, text: null, reason: 'no personal 1R (T-882): facts only' },
  risk: { rupees_to_stop: 4988.75, reward_risk_t1: 0.77, one_r: null },
  risk_now: { stop: 96, stop_source: 'MIA_RULE', risk_at_stop: 1653.89, risk_at_stop_r: 0.55, exit_charges: 41.2, exit_slippage: 32.5,
    entry_charges: 40.69, r_multiple_now: 0.06, r_multiple_basis: "the trade's own risk from the stop recorded at entry", reason: null, text: null },
  time_facts: { plan_exit_at: '2026-10-08T09:45:00Z', minutes_to_plan_exit: 70, mis_square_off_at: '15:26', minutes_to_mis_square_off: 81,
    mis_applies: false, mis_note: 'NRML: not auto squared off by Zerodha; an open position carries overnight (D-001)' },
  events: [{ at: '2026-10-05T09:49:00Z', type: 'STOP_NEAR', price: 98.55, message: 'near the stop' },
    { at: '2026-10-05T09:31:00Z', type: 'LIMIT_STOP_ADVISED', price: 111.7, message: 'old rule', retired: true, retired_label: 'retired rule' }],   // Tracker shape (T-905)
  ...extra,
  };
  return {...row, status: 'OPEN', gross_since_entry: row.gross_since_entry ?? row.pnl, gross_since_entry_basis: 'Kite mark × quantity'};
};
const OPEN = [open(1), open(2, { pnl: 530, pnl_pct: 4.2, sizing: { budget: null, one_lot_risk: 1200, lots_that_fit: null, flag: null, text: null }, verdict: { action: 'BOOK', tone: 'warn', headline: 'Book partial at T1' } }),
  open(3, { avg_price: null, ltp: null, pnl: null, pnl_pct: null, levels: null, verdict: null, sizing: null, events: [],
    risk_now: { stop: null, risk_at_stop: null, risk_at_stop_r: null, r_multiple_now: null, reason: 'no stop', text: 'UNKNOWN: no stop set' },
    time_facts: null })];
const CLOSED = [
  { id: 'c1', tradingsymbol: 'NIFTY26O0622000PE', kind: 'OPTION', underlying: 'NIFTY', entry_at: '2026-10-05T04:10:00Z', exit_at: '2026-10-05T04:40:00Z',
    entry_price: 100, exit_price: 120, quantity: 65, gross_pnl: 1300, net_pnl: 1250, gross_since_entry: 1300, gross_since_entry_basis: 'FIFO fills', charges_since_entry: 50, charges_since_entry_basis: 'broker charges incl. square-off', net_since_entry: 1250, net_since_entry_basis: 'gross − charges', r_multiple: 1.2, r_gross: 2, r_net: 1.92, r_basis: 'the stop recorded at entry',
    hold_minutes: 30, outcome: 'TARGET', levels_at_entry: { stop: 90, targets: [120] },
    exit_slip: { points: 1.5, rupees: 97.5, stop: 90, of_trade_risk: 0.15, r: 0.03, text: 'Exit 88.5 was 1.50 beyond the stop 90: ₹97.50 (0.03 R)' }, user_stop_moves: [] },
  { id: 'c2', tradingsymbol: 'NIFTY26O0622100CE', entry_at: '2026-10-05T05:10:00Z', exit_at: null, entry_price: 90, exit_price: 70, quantity: 65,
    gross_pnl: -1300, net_pnl: null, gross_since_entry: -1300, gross_since_entry_basis: 'FIFO fills', charges_since_entry: null, charges_since_entry_reason: 'closed leg not priced', net_since_entry: null, net_since_entry_reason: 'charges unavailable', r_multiple: null, hold_minutes: null, outcome: null },
];
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const render = (props = {}) => renderToStaticMarkup(<OpenPositionsTable items={OPEN} onSync={() => {}} syncing={false} {...props} />);

describe('open positions blotter', () => {
  it('renders one row per open position inside a real table with column headers', () => {
    const html = render();
    expect(html).toContain('<table');
    expect(html.match(/<tr class="[^"]*row[^"]*"/g)).toHaveLength(3);
    for (const h of ['Side · qty', 'Avg ₹', 'LTP', 'P&amp;L ₹', 'P&amp;L %', 'SL / trail', 'T1', 'T2', 'Verdict', 'Size', 'Alert']) expect(html).toContain(h);
    expect(html).toContain('scope="col"');
    expect(html).toContain('Personal trade');
    expect(html).toContain('decision support, not advice');
  });

  it('shows the key figures in the row and keeps the detail hidden until expanded', () => {
    const html = render();
    const t = text(html);
    expect(t).toContain('NIFTY 6th w OCT 22100 CE');
    expect(t).toContain('BUY CE · 130');
    expect(t).toContain('124.38');
    expect(t).toContain('107.55');
    expect(t).toContain('−₹2,187.25');
    expect(t).toContain('−13.53%');
    expect(t).toContain('86.00 / —');
    expect(t).toContain('176.00');
    expect(t).toContain('215.00');
    expect(t).toContain('HOLD');
    expect(t).toContain('₹3,150.50/lot');
    expect(t).not.toMatch(/SKIP SIZE|1R|within/);
    expect(t).not.toContain('Sync now');
    expect(html).toContain('aria-expanded="false"');
  });

  it('puts the verdict reason and sizing text in hover titles, from the server fields unchanged', () => {
    const html = render();
    expect(html).toContain('Hold — stop 86.00 · T1 176.00');
    expect(html).toContain('Risk of one lot from the average entry to the entry stop');
  });

  it('expands a row to the level ladder, contract details, events and Sync now', () => {
    const html = render({ defaultOpen: ['1'] });
    expect(html.match(/aria-expanded="true"/g)).toHaveLength(1);
    const t = text(html);
    expect(t).toContain('MIA rule levels');
    expect(t).toContain('NIFTY inval.');
    expect(t).toContain('22,457.13');
    expect(t).toContain('exp 6th Oct');
    expect(t).toContain('2 lots × 65');
    expect(t).toContain('Stop near @ 98.55');
    expect(t).toContain('Limit stop advised (retired rule)');
    expect(t).toContain('Sync now');
    expect(t).toContain('Reward:risk T1 0.77');
    // T-885: facts only; risk per lot and at the stop in rupees, no 1R / budget wording; R-multiple and time facts from the Tracker.
    expect(t).toContain('Risk per lot ₹3,150.50 per lot (entry to the entry stop, gross)');
    expect(t).not.toMatch(/1R|Risk per trade|lots that fit|Per-trade budget|risk\.yaml|0\.55 R/);
    expect(t).toContain('Risk at stop 96.00: ₹1,653.89 (incl. charges and slippage)');
    expect(t).toContain('Now R-multiple +0.06 (LTP 107.55)');
    expect(t).toContain('Plan exit 15:15 · 70 min');
    expect(t).toContain('NRML: not auto squared off by Zerodha; an open position carries overnight (D-001)');
    expect(t).not.toContain('MIS square-off');
    expect(html).toContain('role="img"');
  });

  it('keeps unknown values as a dash, never 0', () => {
    const only = renderToStaticMarkup(<OpenPositionsTable items={[OPEN[2]]} onSync={() => {}} syncing={false} defaultOpen={['3']} />);
    const t = text(only);
    expect(t).toContain('— / —');
    expect(t).not.toMatch(/₹0\.00|\b0\.00%/);
    expect(t).toContain('No MIA rule levels yet');
    expect(t).toContain('No tracker events yet');
    expect(t).toContain('UNKNOWN: no stop set');
    expect(t).toContain('Risk per lot —');
    expect(t).not.toContain('1R');
  });

  it('shows MIS square-off only when MIS applies', () => {
    const mis = open(4, { product: 'MIS', time_facts: { ...OPEN[0].time_facts, mis_applies: true, mis_note: null } });
    const t = text(renderToStaticMarkup(<OpenPositionsTable items={[mis]} onSync={() => {}} syncing={false} defaultOpen={['4']} />));
    expect(t).toContain('MIS square-off 15:26 · 81 min');
    expect(t).not.toContain('NRML:');
  });

  it('renders nothing for an empty list (the page shows the empty-state message)', () => {
    expect(renderToStaticMarkup(<OpenPositionsTable items={[]} />)).toBe('');
    expect(renderToStaticMarkup(<OpenPositionsTable items={null} />)).toBe('');
  });

  it('has a Copy control per row and no order buttons', () => {
    const html = render();
    expect(html.match(/Copy Kite symbol/g)).toHaveLength(3);
    expect(html).not.toMatch(/place_order|modify_order|cancel_order|>Buy<|>Sell<|>Exit<|Square off/i);
  });
});

describe('blotter display helpers', () => {
  it('summarises levels, last alert and the sizing chip without computing a verdict', () => {
    expect(levelSummary(OPEN[0])).toEqual({ stop: 86, trail: null, t1: 176, t2: 215 });
    expect(levelSummary({})).toEqual({ stop: null, trail: null, t1: null, t2: null });
    expect(lastAlertAt(OPEN[0])).toBe('2026-10-05T09:49:00Z');
    expect(lastAlertAt(OPEN[2])).toBeNull();
    expect(sizingChip(OPEN[0])).toMatchObject({ label: '₹3,150.50/lot', tone: undefined });
    expect(sizingChip(OPEN[1])).toMatchObject({ label: '₹1,200.00/lot', tone: undefined });
    expect(sizingChip(OPEN[2]).label).toBe('—');
  });
});

describe('closed trades and the slim day line', () => {
  it('lists closed trades per leg with totals, unknown net as a dash', () => {
    const t = text(renderToStaticMarkup(<ClosedTradesTable items={CLOSED} />));
    expect(t).toContain('+₹1,300.00');
    expect(t).toContain('+₹1,250.00');
    expect(t).toContain('2 trades');
    expect(t).toContain('(of 1 with net P&L)');
    expect(t).toContain('—');
    // T-400: R-multiple gross / net (of the trade's own risk) and the exit slip text from the Tracker.
    expect(t).toContain('R-multiple (gross / net)');
    expect(t).toContain('+2.00 / +1.92');
    expect(t).toContain('Exit 88.5 was 1.50 beyond the stop 90: ₹97.50 (0.03 R)');
  });

  it('shows the empty state for no closed trades', () => {
    expect(text(renderToStaticMarkup(<ClosedTradesTable items={[]} />))).toContain('No closed personal trades in this range.');
  });

  it('prints the day on one slim line with the same figures and wording', () => {
    const day = { trades: 18, open_legs: 2, entries_today: 17, entries_limit: 2, wins: 7, losses: 11, realised: -2410.5, unrealised: 312.25, total: -2098.25 };
    const html = renderToStaticMarkup(<DaySummary day={day} compact title="Today" />);
    const t = text(html);
    for (const part of ['Open 2', 'Closed 18', 'Realised −₹2,410.50', 'Open P&L +₹312.25', 'Day P&L −₹2,098.25', '17 entries today']) expect(t).toContain(part);
    expect(t).not.toContain('(limit 2)');
    expect(html).toContain('aria-label="Today"');
    const unknown = text(renderToStaticMarkup(<DaySummary day={null} compact />));
    expect(unknown).toContain('Open —');
    expect(unknown).toContain('Day P&L —');
  });
});

describe('day facts header (T-400 design 9.2; T-885 facts only)', () => {
  // T-882 /risk-day shape (SIMULATED): no daily budget or 1R; realised net and open risk are facts.
  const day = { entries_today: 3, minutes_since_last_loss: 12, budget: { daily_budget: null, realised_net: -2399.65, open_risk: 1653.89,
    used: 4053.54, remaining: null, used_pct: null, one_r: null, one_r_available: null, unavailable: { daily_budget: 'removed (T-882): no personal rule' } } };
  it('prints realised net and the open risk at the stops, with the discipline facts, and no daily budget', () => {
    const t = text(renderToStaticMarkup(<DayBudget day={day} />));
    expect(t).toContain('Realised net −₹2,399.65 · open risk at the stops ₹1,653.89 · trade 3 today · last loss closed 12 min ago');
    expect(t).not.toMatch(/budget|1R|UNAVAILABLE|used/i);
  });
  it('shows unknown facts as a dash, never ₹0', () => {
    const html = renderToStaticMarkup(<DayBudget day={{ budget: { daily_budget: null, unavailable: { one_r: 'removed (T-882)' } } }} />);
    expect(text(html)).toContain('Realised net — · open risk at the stops —');
    expect(text(html)).not.toMatch(/budget|1R/i);
    expect(text(html)).not.toContain('₹0');
    expect(renderToStaticMarkup(<DayBudget day={null} />)).toBe('');
  });
});
