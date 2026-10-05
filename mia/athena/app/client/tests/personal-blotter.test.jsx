import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import DaySummary from '../components/DaySummary.jsx';
import ClosedTradesTable from '../components/personal/ClosedTradesTable.jsx';
import OpenPositionsTable from '../components/personal/OpenPositionsTable.jsx';
import { lastAlertAt, levelSummary, sizingChip } from '../lib/personal-trades';

// SIMULATED fixture (not live data): 3 open + 2 closed personal positions in the Tracker's response shape.
const open = (id, extra = {}) => ({
  id, tradingsymbol: `NIFTY26O0622${id}00CE`, display_name: `NIFTY 6th w OCT 22${id}00 CE`, underlying: 'NIFTY', option_type: 'CE',
  exchange: 'NFO', product: 'NRML', quantity: 130, lots: 2, lot_size: 65, strike: 22000 + id * 100, expiry: '2026-10-06',
  avg_price: 124.38, ltp: 107.55, pnl: -2187.25, pnl_pct: -13.53, status: 'open',
  levels: { stop: 86, trailing_stop: null, targets: [176, 215, 255], underlying_invalidation: 22457.13 },
  verdict: { action: 'HOLD', tone: 'good', headline: 'Hold — stop 86.00 · T1 176.00' },
  sizing: { budget: 1500, risk_at_stop: 4988.75, one_lot_risk: 2494.38, lots_that_fit: 0, flag: 'SKIP_SIZE', text: 'skip: one lot exceeds the budget' },
  risk: { reward_risk_t1: 0.77 },
  events: [{ at: '2026-10-05T09:49:00Z', type: 'STOP_NEAR', price: 98.55, message: 'near the stop' },
    { at: '2026-10-05T09:31:00Z', type: 'LIMIT_STOP_ADVISED', price: 111.7, message: 'old rule' }],
  ...extra,
});
const OPEN = [open(1), open(2, { pnl: 530, pnl_pct: 4.2, sizing: { budget: 1500, lots_that_fit: 2, flag: null, text: null }, verdict: { action: 'BOOK', tone: 'warn', headline: 'Book partial at T1' } }),
  open(3, { avg_price: null, ltp: null, pnl: null, pnl_pct: null, levels: null, verdict: null, sizing: null, events: [] })];
const CLOSED = [
  { id: 'c1', tradingsymbol: 'NIFTY26O0622000PE', kind: 'OPTION', underlying: 'NIFTY', entry_at: '2026-10-05T04:10:00Z', exit_at: '2026-10-05T04:40:00Z',
    entry_price: 100, exit_price: 120, quantity: 65, gross_pnl: 1300, net_pnl: 1250, r_multiple: 1.2, hold_minutes: 30, outcome: 'TARGET', levels_at_entry: { stop: 90, targets: [120] } },
  { id: 'c2', tradingsymbol: 'NIFTY26O0622100CE', entry_at: '2026-10-05T05:10:00Z', exit_at: null, entry_price: 90, exit_price: 70, quantity: 65,
    gross_pnl: -1300, net_pnl: null, r_multiple: null, hold_minutes: null, outcome: null },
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
    expect(t).toContain('SKIP SIZE');
    expect(t).not.toContain('Sync now');
    expect(html).toContain('aria-expanded="false"');
  });

  it('puts the verdict reason and sizing text in hover titles, from the server fields unchanged', () => {
    const html = render();
    expect(html).toContain('Hold — stop 86.00 · T1 176.00');
    expect(html).toContain('skip: one lot exceeds the budget');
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
    expect(html).toContain('role="img"');
  });

  it('keeps unknown values as a dash, never 0', () => {
    const only = renderToStaticMarkup(<OpenPositionsTable items={[OPEN[2]]} onSync={() => {}} syncing={false} defaultOpen={['3']} />);
    const t = text(only);
    expect(t).toContain('— / —');
    expect(t).not.toMatch(/₹0\.00|\b0\.00%/);
    expect(t).toContain('No MIA rule levels yet');
    expect(t).toContain('No tracker events yet');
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
    expect(sizingChip(OPEN[0])).toMatchObject({ label: 'SKIP SIZE', tone: 'warn' });
    expect(sizingChip(OPEN[1])).toMatchObject({ label: 'OK', tone: undefined });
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
  });

  it('shows the empty state for no closed trades', () => {
    expect(text(renderToStaticMarkup(<ClosedTradesTable items={[]} />))).toContain('No closed personal trades in this range.');
  });

  it('prints the day on one slim line with the same figures and wording', () => {
    const day = { trades: 18, open_legs: 2, entries_today: 17, entries_limit: 2, wins: 7, losses: 11, realised: -2410.5, unrealised: 312.25, total: -2098.25 };
    const html = renderToStaticMarkup(<DaySummary day={day} compact title="Today" />);
    const t = text(html);
    for (const part of ['Open 2', 'Closed 18', 'Realised −₹2,410.50', 'Open P&L +₹312.25', 'Day P&L −₹2,098.25', '17 entries today (limit 2)']) expect(t).toContain(part);
    expect(html).toContain('aria-label="Today"');
    const unknown = text(renderToStaticMarkup(<DaySummary day={null} compact />));
    expect(unknown).toContain('Open —');
    expect(unknown).toContain('Day P&L —');
  });
});
