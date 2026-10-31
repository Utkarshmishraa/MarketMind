import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import DaySummary from '../components/DaySummary.jsx';
import { KiteTodayBody } from '../components/ManualTradeJournal.jsx';
import { dayFigures, dayRows, getPersonalDay } from '../lib/day-summary';
import { kiteTodayView } from '../lib/journal-view';
import { DASH } from '../lib/personal-trades';

// T-256 / FT-02: the SAME Tracker `day` block must give the SAME figures on Session control, the Dashboard header and
// everywhere else. SIMULATED fixture (the 5 Oct shape: 18 closed legs, 2 open, an entries limit of 2 shown as information).
const DAY = { date: '2026-10-05', trades: 18, open_legs: 2, entries_today: 17, entries_limit: 2, wins: 7, losses: 11,
  // T-2260: the money is the day net's (each leg from its own average price); the day block's own realised / unrealised /
  // total are the previous-close view and must never be shown
  realised: -1.11, unrealised: -2.22, total: -3.33, costs: null,
  day_net: { closed_gross: -2410.5, open_gross: 312.25, gross: -2098.25, value: -2150, charges: 51.75 } };
const json = (body, status = 200) => ({ ok: status < 300, status, json: async () => body });
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');

describe('one day summary everywhere', () => {
  const fig = dayFigures(DAY);

  it('formats the block once: same wording and number format', () => {
    expect(fig).toMatchObject({ total: '−₹2,098.25', realised: '−₹2,410.50', unrealised: '+₹312.25', counts: '18 closed · 2 open',
      entries: '17 entries today', winRate: '39%' });   // T-885: no personal trades-per-day limit
    expect(dayRows(DAY).map(r => r[0])).toEqual(['Day P&L', 'Realised', 'Open P&L', 'Trades', 'Win rate', 'Entries']);
  });

  it('Session control (Kite section) and the standalone summary print the same figures', () => {
    const view = kiteTodayView({ items: [], day: DAY }, { items: [] });
    const session = text(renderToStaticMarkup(<KiteTodayBody view={view} />));
    for (const part of [fig.total, fig.realised, fig.unrealised, fig.counts, fig.entries]) expect(session).toContain(part);
    const alone = text(renderToStaticMarkup(<DaySummary day={DAY} />));
    for (const part of [fig.total, fig.realised, fig.unrealised, fig.counts, fig.entries]) expect(alone).toContain(part);
    for (const prevClose of ['1.11', '2.22', '3.33']) { expect(session).not.toContain(prevClose); expect(alone).not.toContain(prevClose); }
  });

  it('unknown stays a dash, never 0, on every surface', () => {
    const unknown = { ...DAY, day_net: { closed_gross: null, open_gross: null, gross: null }, trades: null, entries_limit: null };
    const f = dayFigures(unknown);
    expect([f.total, f.realised, f.unrealised, f.closed]).toEqual([DASH, DASH, DASH, DASH]);
    expect(f.entries).toBe('17 entries today');
    expect(text(renderToStaticMarkup(<DaySummary day={null} />))).toContain(`Day P&L ${DASH}`);
    expect(dayFigures(null).counts).toBe(DASH);
  });

  it('shows the Kite totals from the server even when fewer rows are listed (never re-added)', () => {
    const view = kiteTodayView({ items: [], day: DAY }, { items: [{ id: 't1', tradingsymbol: 'NIFTY26O0622400CE', gross_pnl: 100, net_pnl: 90, quantity: 75 }] });
    expect(view.totals).toMatchObject({ closed: 18, open: 2, pnl: -2098.25 });
  });

  it('reads GET /api/tracker/personal/day', async () => {
    const fetcher = vi.fn(async () => json({ as_of: '2026-10-05T10:00:00Z', source: 'KITE', ...DAY }));
    const { asOf, day } = await getPersonalDay(fetcher);
    expect(String(fetcher.mock.calls[0][0])).toMatch(/\/api\/tracker\/personal\/day$/);
    expect(asOf).toBe('2026-10-05T10:00:00Z');
    expect(day).toMatchObject({ total: -3.33, trades: 18, day_net: { gross: -2098.25 } });
    expect(day.source).toBeUndefined();
    await expect(getPersonalDay(async () => json({ detail: 'Kite not logged in on this machine' }, 503))).rejects.toThrow('Kite not logged in on this machine');
  });
});

describe('open vs closed (T-256, FT-03)', () => {
  const OPEN = { id: 'p1', status: 'OPEN', tradingsymbol: 'NIFTY26O0622400CE', exchange: 'NFO', quantity: 75, avg_price: 100, ltp: 110, pnl: 750 };
  const CLOSED = { id: 't1', tradingsymbol: 'BANKNIFTY26OCT52000PE', exchange: 'NFO', quantity: 30, entry_price: 200, exit_price: 180,
    gross_pnl: -600, net_pnl: -680, exit_at: '2026-10-05T06:30:00Z' };

  it('lists open positions in the table and closed legs only inside a collapsed "Closed today" fold, with per-leg P&L and no verdict', () => {
    const html = renderToStaticMarkup(<KiteTodayBody view={kiteTodayView({ items: [OPEN], day: DAY }, { items: [CLOSED] })} />);
    const [beforeFold, fold] = html.split('<details');
    expect(beforeFold).toContain('NIFTY 6th w OCT 22400 CE');
    expect(beforeFold).not.toContain('BANKNIFTY');
    expect(fold).toContain('Closed today (18)');
    expect(fold).toContain('BANKNIFTY OCT 52000 PE');
    expect(fold).toContain('−₹600.00');
    expect(fold).not.toMatch(/ open=/); // collapsed by default
    expect(html).not.toMatch(/BOOK|TIGHTEN|EXIT —|Hold —/); // no verdicts anywhere in this panel
  });

  it('says "no open positions" when only closed legs exist', () => {
    const html = text(renderToStaticMarkup(<KiteTodayBody view={kiteTodayView({ items: [], day: DAY }, { items: [CLOSED] })} />));
    expect(html).toContain('No open positions in the Kite account');
  });
});

// Moved from personal-blotter.test.jsx (T-1198: the v1 Trades blotter it covered is retired; DaySummary stays).
describe('DaySummary slim day line', () => {
  it('prints the day on one slim line with the same figures and wording', () => {
    const html = renderToStaticMarkup(<DaySummary day={DAY} compact title="Today" />);
    const t = text(html);
    for (const part of ['Open 2', 'Closed 18', 'Realised −₹2,410.50', 'Open P&L +₹312.25', 'Day P&L −₹2,098.25', '17 entries today']) expect(t).toContain(part);
    expect(t).not.toContain('(limit 2)');
    expect(html).toContain('aria-label="Today"');
    const unknown = text(renderToStaticMarkup(<DaySummary day={null} compact />));
    expect(unknown).toContain('Open —');
    expect(unknown).toContain('Day P&L —');
  });
});
