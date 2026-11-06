// T-3068 (owner 6 Nov 2026: "our system is doing paper trading in real time, why am I not seeing them anywhere?"): Backtest >
// Paper's top card. Before it the page had only the scores built after the close: no paper-today model, card or Desk
// link existed. Fixture bodies of GET /api/ideas/paper-today (SIMULATED figures), no clock, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('@/hooks/usePaperLedger', () => ({
  usePaperLedger: () => ({data: {status: 'OK', min_n: 30}}),
  usePaperToday: () => globalThis.__today,
}));
vi.mock('@/components/ui', () => ({
  Chip: ({children, tone}) => <b data-chip={tone}>{children}</b>,
  useDrawer: () => ({open: vi.fn(), close: vi.fn(), openId: null}),
}));

import {averageText, exitReason, paperTodayView, PAPER_NOTE} from '../components/paper-ledger/paper-today';
import {usePaperTodayCard} from '../components/paper-ledger/PaperToday';

const inTrade = (over = {}) => ({idea_id: 'a1', basis: 'PAPER', state: 'in_trade', status: 'ACTIVE', symbol: 'SUPREMEIND', label: 'SUPREMEIND NOV 3050 PE',
  family: 'INTRADAY_BREAKDOWN', kind: 'OPTION', side: 'BUY', lot_size: 175, opened_session: '2026-11-06', carried: false, entry: 69, entry_at: '2026-11-06T10:40:00+05:30',
  stop: 18.95, initial_stop: 18.95, stop_trailed: false, targets: [119.05, 144.05], targets_hit: 0, next_target: 119.05,
  price: {value: 74.35, at: '2026-11-06T10:52:00+05:30', basis: 'BID', stale: false},
  open: {gross_rupees: 936.25, gross_r: 0.11, costs_rupees: 180.5, net_rupees: 755.75, net_r: 0.09, cost_basis: 'AFTER_COSTS'}, ...over});
const closed = (over = {}) => ({idea_id: 'c1', basis: 'PAPER', state: 'closed', status: 'CLOSED', symbol: 'MOTILALOFS', label: 'MOTILALOFS NOV 1100 CE',
  family: 'STAGED_BREAKOUT', kind: 'OPTION', side: 'BUY', lot_size: 775, opened_session: '2026-11-06', carried: false, entry: 36.75, entry_at: '2026-11-06T10:10:00+05:30',
  stop: 27.3, initial_stop: 27.3, stop_trailed: false, targets: [50.9], targets_hit: 0, next_target: 50.9,
  exit: {price: 27.3, at: '2026-11-06T10:43:00+05:30', type: 'STOP_HIT'},
  result: {gross_rupees: -7323.75, gross_r: -1, costs_rupees: 475.43, net_rupees: -7799.18, net_r: -1.06, cost_basis: 'AFTER_COSTS'}, ...over});
const body = (rows, over = {}) => ({status: 'OK', basis: 'PAPER', session: '2026-11-06', is_today: true, in_session: true, as_of: '2026-11-06T10:53:00+05:30',
  counts: {in_trade: rows.filter(r => r.state === 'in_trade').length, closed: rows.filter(r => r.state === 'closed').length, waiting: 29, not_traded: 24},
  open: {count: 1, priced: 1, net_rupees: 755.75, net_r: 0.09, stale_prices: 0, no_price: 0},
  closed: {count: 1, priced: 1, net_rupees: -7799.18, net_r: -1.06, average_r: -1.06, with_r: 1}, rows, ...over});

const CODES = /STOP_HIT|INTRADAY_BREAKDOWN|STAGED_BREAKOUT|AFTER_COSTS|ACTIVE|LAST_BAR|in_trade|T-\d/;

describe('paperTodayView', () => {
  it('an in-trade row: plain contract and type, entry, stop, next target, price with time, open result in rupees and R', () => {
    const [row] = paperTodayView(body([inTrade()]), {minN: 30}).inTrade;
    expect(row.name).toBe('SUPREMEIND NOV 3050 PE');
    expect(row.type).toBe('Intraday breakdown');
    expect(row.side).toBe('Buy');
    expect(row.entry).toMatch(/^₹69\.00 at 10:40/);
    expect(row.stop).toBe('₹18.95');
    expect(row.next).toBe('₹119.05');
    expect(row.now).toMatch(/^₹74\.35 at 10:52/);
    expect(row.now).not.toMatch(/old/);
    expect(row.result).toBe('+₹756 · +0.09 R');
    expect(row.tone).toBe('gain');
    expect(row.costs).toBe('costs ₹181');
    expect(row.status).toBe('In a trade');
  });

  it('a closed row: exit, reason in plain words, result after costs', () => {
    const [row] = paperTodayView(body([closed()])).closed;
    expect(row.exit).toMatch(/^₹27\.30 at 10:43/);
    expect(row.reason).toBe('Stop hit');
    expect(row.result).toBe('−₹7,799 · −1.06 R');
    expect(row.tone).toBe('loss');
    expect(row.status).toBe('Closed');
  });

  it('says so when a price is old or missing, and never shows a result without a price', () => {
    const view = paperTodayView(body([inTrade({price: {value: 70, at: '2026-11-06T10:31:00+05:30', basis: 'LAST_BAR', stale: true}}),
      inTrade({idea_id: 'a2', price: null, open: null})], {open: {count: 2, priced: 1, net_rupees: 10, net_r: 0.1, stale_prices: 1, no_price: 1}}));
    expect(view.inTrade[0].now).toMatch(/^₹70\.00 at 10:31.*old price$/);
    expect(view.inTrade[0].stale).toBe(true);
    expect(view.inTrade[1].now).toBe('No price yet');
    expect(view.inTrade[1].result).toBe('Not available');
    expect(view.inTrade[1].tone).toBe('none');
    expect(view.facts).toContainEqual(['Prices', '1 old, 1 missing', 'none']);
  });

  it('a figure without costs is called before costs, never after costs', () => {
    const [row] = paperTodayView(body([inTrade({open: {gross_rupees: 500, gross_r: 0.5, costs_rupees: null, net_rupees: null, net_r: null, cost_basis: 'NOT_MODELLED'}})])).inTrade;
    expect(row.result).toBe('+₹500 before costs');
    expect(row.costs).toBe('costs not modelled');
    const [broken] = paperTodayView(body([closed({result: {gross_rupees: -50, gross_r: -0.5, costs_rupees: null, net_rupees: null, net_r: null, cost_basis: 'COSTS_UNAVAILABLE'}})])).closed;
    expect(broken.costs).toBe('costs unavailable');
  });

  it('the summary: counts, the day after costs, open labelled as open, the average too few to judge', () => {
    const v = paperTodayView(body([inTrade(), closed()]), {minN: 30});
    expect(v.counts).toBe('In a trade 1 · Closed 1');
    expect(v.facts).toEqual([['Day result, after costs', '−₹7,799 · −1.06 R', 'loss'], ['Open now, not booked', '+₹756 · +0.09 R', 'gain'],
      ['Average per closed trade', 'Too few to judge (1/30)', 'none']]);
    expect(v.waiting).toBe('Waiting 29 · Not traded 24');
    expect(averageText({with_r: 30, average_r: 0.25}, 30)).toBe('+0.25 R');
    expect(averageText({with_r: 3, average_r: 2}, null)).toMatch(/Not judged/);
  });

  it('no rows: says none, and nothing closed is not a zero result', () => {
    const v = paperTodayView(body([], {counts: {in_trade: 0, closed: 0, waiting: 2, not_traded: 0}, open: {count: 0}, closed: {count: 0, priced: 0, with_r: 0}}));
    expect(v.state).toBe('empty');
    expect(v.empty).toMatch(/No paper trades on /);
    expect(v.waiting).toBe('Waiting 2 · Not traded 0');
    expect(v.facts).toEqual([['Day result', 'Nothing closed yet', 'none']]);
    expect(paperTodayView(undefined).state).toBe('empty');
  });

  it('off-market the last session is labelled with its date', () => {
    const v = paperTodayView(body([closed()], {session: '2026-11-05', is_today: false, in_session: false}));
    expect(v.live).toBe(false);
    expect(v.title).toMatch(/last session, 0?5 Nov/);
    expect(v.heading).toMatch(/Last session: 0?5 Nov/);
    expect(paperTodayView(body([closed()])).title).toBe('Paper trades today');
  });

  it('every exit type reads in plain words', () => {
    expect(['STOP_HIT', 'TRAILING_STOP_HIT', 'TARGET_HIT', 'TARGET_2_HIT', 'TIME_EXIT', 'EXPIRY_EXIT', 'ANYTHING'].map(exitReason))
      .toEqual(['Stop hit', 'Trailing stop hit', 'Target hit', 'Target hit', 'Time exit', 'Expiry exit', 'Closed']);
  });
});

describe('the card', () => {
  const html = rows => {
    globalThis.__today = {data: body(rows)};
    function Probe() { const c = usePaperTodayCard(); return <div data-title={c.title}>{c.body}{c.full}{c.detail}</div>; }
    return renderToStaticMarkup(<Probe />);
  };

  it('labels the card and every row PAPER, with no internal code on screen', () => {
    const out = html([inTrade(), closed()]);
    const rows = out.match(/data-testid="paper-today-row"/g).length;
    expect(rows).toBe(4);   // the card's two rows and the drawer's two
    expect(out.match(/data-paper="yes"/g).length).toBe(rows);
    expect(out.split(PAPER_NOTE).length - 1).toBeGreaterThan(rows);
    expect(PAPER_NOTE).toBe('Paper: no order placed');
    expect(out.replace(/data-[a-z]+="[^"]*"/g, '')).not.toMatch(CODES);
    expect(out).not.toMatch(/data-testid="personal|position/i);
  });

  it('in a trade comes before closed; waiting ideas are one count, not rows', () => {
    const out = html([inTrade(), closed()]);
    expect(out.indexOf('paper-today-open')).toBeLessThan(out.indexOf('paper-today-closed'));
    expect(out).toContain('Waiting 29');
  });

  it('T-2532 card rule: no face element says more than a few words', () => {
    globalThis.__today = {data: body([inTrade(), closed()])};
    function Face() { const c = usePaperTodayCard(); return <div>{c.body}</div>; }
    const texts = renderToStaticMarkup(<Face />).split(/<[^>]+>/).map(t => t.trim()).filter(Boolean);
    const long = texts.filter(t => t.split(/\s+/).filter(w => w !== '·').length > 6);
    expect(long).toEqual([]);
  });

  it('a failed read says so; the card never draws old rows as if live', () => {
    globalThis.__today = {error: new Error('503')};
    function Probe() { const c = usePaperTodayCard(); return <i>{c.state}:{c.reason}</i>; }
    expect(renderToStaticMarkup(<Probe />)).toContain('na:Paper trades unavailable: 503');
  });
});

describe('the Desk', () => {
  it('the Being tested on paper tile links to the card', () => {
    const src = readFileSync(new URL('../components/desk/DeskApp.jsx', import.meta.url), 'utf8');
    expect(src).toMatch(/k\.id === 'watch'[^\n]*href="\/paper-ledger"[^\n]*Paper trades today/);
  });
});
