// T-3939 (17 Nov 2026 click audit, Trades, Account B): the same contract under two names on one screen: the list row
// "NIFTY 17 Nov 25200 Call", its file and the alerts card "NIFTY 17th w NOV 25200 CE", History "NIFTY 17th w NOV 25200
// PE"; the manual journal's day "2026-11-17". Root cause: only the list rows used the page's short contract name
// (trades-words shortContract); every other card printed Kite's display name as served, and the journal its ISO day.
// Now every card of the page says the contract with the one formatter (Kite's name stays in the tooltip) and the day in
// words. Fixed SIMULATED rows, fixed clock; behaviour, not layout. Fails on the old code: the long names are printed.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {renderWithQuery} from './support/render-query.jsx';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {OpenFile, ClosedFileView} = await import('../components/trades/TradeFile.jsx');
const {OpenRow, ClosedRow} = await import('../components/trades/TradesList.jsx');
const {TradeAlertsView} = await import('../components/trades/history/DayAndAlerts.jsx');
const {default: KiteCheck} = await import('../components/trades/KiteCheck.jsx');
const {dayWords} = await import('../lib/ist-format');

const NOW = Date.parse('2026-11-17T11:20:00+05:30');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
const KITE = 'NIFTY 17th w NOV 25200 CE', SHORT = 'NIFTY 17 Nov 25200 Call';
const ROW = {id: 'o1', name: KITE, symbol: 'NIFTY26N1725200CE', underlying: 'NIFTY', side: 'BUY', qty: 130, lots: 2, entry: 100,
  now: {price: 110, at: '2026-11-17T11:19:00+05:30', word: 'live'}, pnl: 1300, pnl_pct: 10, stop: 92, target: 120,
  opened_at: '2026-11-17T09:40:00+05:30', word: 'hold', keep: null, alert: null, gift: null, file: {targets: []}};
const CLOSED = {id: 'c1', rev: 'r1', name: 'NIFTY 17th w NOV 25200 PE', symbol: 'NIFTY26N1725200PE', side: 'BUY', qty: 130, entry: 80,
  exit: 70, net: -1400, pct: -12.5, r: -0.5, exit_at: '2026-11-17T10:30:00+05:30', day: '2026-11-17', word: 'lost'};

describe('T-3939 one contract name across Trades', () => {
  it('the open list row and its file say the same name; Kite\'s name is the tooltip', () => {
    const list = renderToStaticMarkup(<OpenRow row={ROW} now={NOW} selected={false} onSelect={() => {}} />);
    const file = renderWithQuery(<OpenFile row={ROW} now={NOW} />);
    expect(text(list)).toContain(SHORT);
    expect(text(file)).toContain(SHORT);
    expect(text(file)).not.toContain(KITE);                          // old: "NIFTY 17th w NOV 25200 CE" in the file
    expect(file).toContain(`title="${KITE}"`);
  });
  it('History says a closed trade as its list row does', () => {
    const list = renderToStaticMarkup(<ClosedRow row={CLOSED} now={NOW} selected={false} onSelect={() => {}} />);
    const file = renderWithQuery(<ClosedFileView row={CLOSED} item={{fills: [], events: [], review: {checks: []}}} error="" now={NOW} />);
    expect(text(list)).toContain('NIFTY 17 Nov 25200 Put');
    expect(text(file)).toContain('NIFTY 17 Nov 25200 Put');
    expect(text(file)).not.toContain('17th w NOV');
  });
  it('the alerts on your trades name the contract the same way', () => {
    const feed = {data: {alerts: [{event_id: 'e1', event_type: 'TARGET_1_HIT', event_at: '2026-11-17T04:48:00+00:00', display_name: KITE,
      source: 'PERSONAL', position_id: 'o1', tradingsymbol: 'NIFTY26N1725200CE', tier: 'action'}]}};
    const html = renderToStaticMarkup(<TradeAlertsView feed={feed} now={NOW} />);
    expect(html).toContain('data-testid="pt-alert"');
    expect(text(html)).toContain(SHORT);
    expect(text(html)).not.toContain(KITE);
  });
  it('and say what happened in plain words, never the service\'s code word (T-4170)', () => {
    const feed = {data: {alerts: [{event_id: 'e2', event_type: 'PERSONAL_OPENED', event_at: '2026-11-17T04:48:00+00:00', display_name: KITE,
      source: 'PERSONAL', position_id: 'o1', tradingsymbol: 'NIFTY26N1725200CE', tier: 'info'}]}};
    const words = text(renderToStaticMarkup(<TradeAlertsView feed={feed} now={NOW} />));
    expect(words).toContain('Position opened');
    expect(words).not.toContain('Personal opened');
  });
  it('the check against Kite names its rows the same way', () => {
    const part = {state: 'match', word: 'match', reason: 'Kite and your record agree.', kite_total: 1300, mm_total: 1300, difference: 0,
      rows: [{symbol: 'NIFTY26N1725200CE', name: KITE, kite_pnl: 1300, kite_qty: 130, kite_avg: 100, mm_pnl: 1300, difference: 0, legs: [], word: 'match'}]};
    const html = renderWithQuery(<KiteCheck part={part} />);
    expect(text(html)).toContain(SHORT);
    expect(text(html)).not.toContain(KITE);
  });
  it('a day is said in words, never as an ISO date', () => {
    expect(dayWords('2026-11-17')).toBe('Tue 17 Nov');              // the manual journal's head line
  });
});
