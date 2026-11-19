// T-3400 (Account B live check 12 Nov 2026 20:03): (1) Kite's holdings auction list said as what it is (the Kite Connect
// v3 portfolio docs: auctions being held now, shown only for stocks you hold), information, not an alert that your
// holding is auctioned; (2) an expired leg shows no 'Expires today' / 'Plan exit in 0 min' chip; (3) 'Net today' says
// what it counts (Kite positions P&L after today's charges, open positions from their entry), and with no trade closed
// but positions open its line says so instead of '0 trades'. Fixed fixture rows; fails on the old code.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {AuctionWarning} from '../components/portfolio/PortfolioPage.jsx';
import {TRADES_KPI_HELP, TODAY_LABEL, dayWords, totalsKpis} from '../lib/trade-totals';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {planChips} = await import('../components/trades/OpenFacts.jsx');

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();

describe('T-3400 auction line', () => {
  it('names an auction running in stocks you hold, as information, never "your holdings are in an auction"', () => {
    const html = renderToStaticMarkup(<AuctionWarning rows={[{symbol: 'SIMA', inAuction: true}, {symbol: 'SIMB', inAuction: false}, {symbol: 'SIMC', inAuction: true}]} />);
    expect(text(html)).toBe("Exchange auction running now in stocks you hold (Kite's auction list): SIMA, SIMC");
    expect(html).toContain('role="status"');
    expect(html).toContain('data-tone="info"');
    expect(html).not.toMatch(/these holdings in an exchange auction/);
    expect(renderToStaticMarkup(<AuctionWarning rows={[{symbol: 'SIMB', inAuction: false}]} />)).toBe('');
    // T-4274 (live review 20 Nov 2026, 04:09): with the market closed it is the last session's list, never "running now"
    const closed = text(renderToStaticMarkup(<AuctionWarning closed rows={[{symbol: 'SIMA', inAuction: true}]} />));
    expect(closed).toBe("In the last session’s exchange auction list in stocks you hold (Kite's auction list): SIMA");
    expect(closed).not.toMatch(/running now/);
  });
});

describe('T-3400 expired leg chips', () => {
  const LEG = {id: 'b1', symbol: 'SENSEX26N1282600CE', file: {time: {expires_today: true, minutes_to_plan_exit: -280, plan_exit_at: '2026-11-12T15:15+05:30'}, gtt: null}};
  it('an open leg on its expiry day keeps its chips; once expired they are gone', () => {
    expect(planChips(LEG).map(c => c.key)).toEqual(expect.arrayContaining(['expiry', 'plan-exit']));
    const gone = planChips({...LEG, expired: {expiry: '2026-11-12', settle_price: 0.05, text: 'Expired 12 Nov: settled at 0.05'}});
    expect(gone.map(c => c.text)).not.toContain('Expires today');
    expect(gone.find(c => c.key === 'plan-exit')).toBeUndefined();
  });
});

describe("T-3400 'Net today' says what it counts", () => {
  it('the help names Kite positions P&L, open positions from their entry, after charges', () => {
    expect(TRADES_KPI_HELP.today).toMatch(/positions P&L/);
    expect(TRADES_KPI_HELP.today).toMatch(/open position from its own entry/);
    expect(TRADES_KPI_HELP.today).toMatch(/charges/);
  });
  it('no trade closed with positions open: the line says the figure is the open positions, not "0 trades"', () => {
    expect(dayWords({trades: 0, won: 0, lost: 0, open: -80621})).toBe('No trade closed · open positions from entry');
    // T-3811: with positions open the day figure is more than its closed trades: the line says so
    expect(dayWords({trades: 2, won: 1, lost: 1, open: -100})).toBe('2 closed + open positions');
    expect(dayWords({trades: 2, won: 1, lost: 1, open: 0})).toBe('2 trades · 1 won · 1 lost');
    expect(dayWords({trades: 0, won: 0, lost: 0, open: 0})).toBe('0 trades · 0 won · 0 lost');
    const [today] = totalsKpis({state: 'ok', today: {net: -80707, open: -80621, trades: 0, won: 0, lost: 0, is_today: true}, week: {net: 0, trades: 0}});
    expect(today).toMatchObject({label: TODAY_LABEL, change: 'No trade closed · open positions from entry'});
  });
});
