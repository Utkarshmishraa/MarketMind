import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import KpiStrip from '../components/personal/KpiStrip.jsx';
import Performance from '../components/personal/Performance.jsx';
import ClosedTradesTable from '../components/personal/ClosedTradesTable.jsx';
import { chargesTitle, metricText, outcomeLabel } from '../lib/personal-trades';

// SIMULATED fixtures (not live data) in the Tracker's response shapes.
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const CHARGES = { total: 107.11, brokerage: 60, stt: 23.06, exchange: 10.82, sebi: 0.03, ipft: 0, stamp_duty: 0.45, gst: 12.75, dp: 0, orders: 3, orders_basis: 'FILLS_ORDER_IDS' };
const DAY = { trades: 2, open_legs: 1, entries_today: 3, entries_limit: 2, closed_gross: -450, costs: 161.76, closed_net: -611.76,
  charges_breakdown: { brokerage: 100, stt: 27.56, exchange: 13.22, sebi: 0.04, ipft: 0, stamp_duty: 0.56, gst: 20.38, dp: 0 }, unrealised: 120, total: -330 };
const TODAY = Date.parse('2026-10-07T11:45:00+05:30');
const DAY_TRADES = [
  {status: 'CLOSED', exit_at: '2026-10-07T10:00:00+05:30', gross_since_entry: -400, charges_since_entry: 100, net_since_entry: -500,
    pnl_today: -400, pnl_today_basis: 'FIFO fills', charges_today: 100, charges_today_basis: 'broker charges incl. square-off', net_today: -500, net_today_basis: 'gross − charges'},
  {status: 'CLOSED', exit_at: '2026-10-07T10:30:00+05:30', gross_since_entry: -50, charges_since_entry: 61.76, net_since_entry: -111.76,
    pnl_today: -50, pnl_today_basis: 'FIFO fills', charges_today: 61.76, charges_today_basis: 'broker charges incl. square-off', net_today: -111.76, net_today_basis: 'gross − charges'},
];
const LOW = { value: null, n: 4, reason: 'LOW_SAMPLE', min_n: 20 };
const ANALYTICS = {
  period: { from: '2026-10-01', to: '2026-10-07' }, coverage: { trades: 4, sessions: 2, r_unknown: 4 },
  overview: { win_rate: { value: 0.5, ci95: [0.15, 0.85], n: 4, headline: false }, expectancy: LOW, expectancy_r: { ...LOW, n: 0, r_unknown: 4 },
    max_drawdown: { value: -500, n: 4 } },
  equity: [{ at: '2026-10-01T05:00:00Z', equity: 500, drawdown: 0, id: 'a' }, { at: '2026-10-01T06:00:00Z', equity: 300, drawdown: -200, id: 'b' },
    { at: '2026-10-02T05:00:00Z', equity: 0, drawdown: -500, id: 'c' }],
  calendar: [{ date: '2026-10-01', net_pnl: 300, n_trades: 2, n_unknown: 0 }, { date: '2026-10-02', net_pnl: -300, n_trades: 1, n_unknown: 0 }],
  behaviour: [{ id: 'REVENGE', title: 'Bigger entries right after a loss', rule: 'r', status: 'LOW_SAMPLE', have: 1, need: 10, n_flagged: 0, n_base: 4, trades: [] }],
  fixes: [{ id: 'OPENING_MINUTES', title: 'Entries in the first minutes', rule: 'entries 09:15-09:20 IST', n_flagged: 12, n_base: 60, impact_inr: -4200,
    effect: { expectancy_flagged: -310, expectancy_rest: 40, n_rest: 48 }, caption: 'A pattern in your records, not a diagnosis.',
    trades: [{ id: 't1', name: 'NIFTY CE', entry_at: '2026-10-01T03:46:00Z', pnl: -310, lots: 1, r: null }] }],
  limitations: ['Computed from the stored legs.'],
};

describe('compact KPI strip', () => {
  it('shows today net = gross − charges with a breakdown on hover, and n / insufficient-data states', () => {
    const html = renderToStaticMarkup(<KpiStrip day={DAY} positions={[]} trades={DAY_TRADES} now={TODAY} analytics={ANALYTICS} periodLabel="week" />);
    const t = text(html);
    expect(t).toContain('Net today −₹611.76');
    expect(t).toContain('Gross today −₹450.00');
    expect(t).toContain('Charges ₹161.76');
    expect(html).toContain('Brokerage: ₹100.00');
    expect(t).toContain('Week Win rate 50%');
    expect(t).toContain('n=4 · 15%–85% · small sample');
    expect(t).toContain('needs n ≥ 20 (have 4)');
    expect(t).toContain('Max drawdown −₹500.00');
    expect(t).not.toContain('refreshes every');
    // T-417: the two counts say what they count (same basis as the desk day block)
    expect(t).toContain('2 completed legs (incl. carried)');
    expect(t).toContain('Entries today 3');
    expect(t).toContain('opened today, carried excluded');
    expect(t).not.toMatch(/limit 2|\(info\)/);   // T-885: no personal trades-per-day limit
    expect(t).not.toContain('Trades today');
    expect(html).toContain('Counting basis (T-417)');
  });

  it('keeps unknown figures as a dash', () => {
    const t = text(renderToStaticMarkup(<KpiStrip day={null} analytics={null} />));
    expect(t).toContain('Net today —');
    expect(t).toContain('Entries today —');
    expect(t).not.toMatch(/₹0\.00/);
  });
});

describe('outcome and charges wording', () => {
  it('says "No stop set" with the reason, never a level', () => {
    const o = outcomeLabel({ outcome: 'NO_STOP_RECORDED', no_stop_reason: 'opened and closed between two Tracker reads' });
    expect(o).toMatchObject({ label: 'No stop set', noStop: true });
    expect(o.title).toContain('between two Tracker reads');
    expect(outcomeLabel({ outcome: 'NEITHER', stop_source: 'USER' }).label).toBe('Neither level hit (your stop)');
  });
  it('charges hover adds up to the total', () => {
    const t = chargesTitle(CHARGES);
    expect(t).toContain('Brokerage: ₹60.00 (3 orders)');
    expect(t).toContain('Total: ₹107.11');
    expect(chargesTitle({ total: null, reason: 'no tariff' })).toBe('Charges unknown: no tariff');
    expect(metricText(LOW).value).toBe('—');
  });
  it('closed table shows charges and No stop set', () => {
    const row = { id: 'x', tradingsymbol: 'NIFTY26O0725000CE', entry_at: '2026-10-06T04:00:00Z', exit_at: '2026-10-06T04:20:00Z', entry_price: 100.5, exit_price: 102.5,
      quantity: 150, gross_pnl: 300, gross_since_entry: 300, gross_since_entry_basis: 'FIFO fills', costs: CHARGES, charges_since_entry: 107.11, charges_since_entry_basis: 'broker charges incl. square-off', net_pnl: 192.89, net_since_entry: 192.89, net_since_entry_basis: 'gross − charges', outcome: 'NO_STOP_RECORDED', no_stop_reason: 'levels unavailable' };
    const html = renderToStaticMarkup(<ClosedTradesTable items={[row]} />);
    expect(html).toContain('data-testid="no-stop"');
    expect(text(html)).toContain('₹107.11');
    expect(text(html)).toContain('+₹192.89');
  });
});

describe('Performance section', () => {
  it('renders equity with drawdown, calendar and the top fixes with their trades', () => {
    const html = renderToStaticMarkup(<Performance data={ANALYTICS} period="week" onPeriod={() => {}} />);
    const t = text(html);
    expect(html).toContain('aria-label="Realised net equity over 3 trades');
    expect(t).toContain('Entries in the first minutes');
    expect(t).toContain('12 of 60 trades');
    expect(t).toContain('Show the 1 trades');
    expect(t).toContain('not enough data (1 of 10)');
    expect(html).toContain('aria-pressed="true"');
    expect(html).toContain('Net P&amp;L by day, 2026-10');
  });
  it('refuses a curve below 2 trades and shows empty states', () => {
    const t = text(renderToStaticMarkup(<Performance data={{ ...ANALYTICS, equity: [], calendar: [], fixes: [], behaviour: [] }} period="today" />));
    expect(t).toContain('needs at least 2 closed trades');
    expect(t).toContain('No closed trades recorded in this period.');
    expect(t).toContain('Nothing to fix yet');
  });
});
