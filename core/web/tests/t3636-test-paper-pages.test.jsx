// T-3636 (owner 15 Nov 2026 live check): Research › Paper and Research › Test. Paper: closed and open apart (open = its own
// Watch card with its count and net, not booked), each idea type folded to its head (trades, net, win %) with the first
// rows and 'Show all N'. Test: the setup form in collapsible sections with the help as tooltips, the extras as one chip
// list, the cards in two areas (pick and run, then the editor). Fails on the old code: one card with every row open,
// no openSummary / win % / Groups / testCards, a help sentence under every field. SIMULATED rows, no clock, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {LAYOUT} from '../lib/ui-layout.js';

vi.mock('next/navigation', () => ({usePathname: () => '/research', useRouter: () => ({push: () => {}}), useSearchParams: () => new URLSearchParams('')}));
vi.mock('@/hooks/usePaperLedger', () => ({usePaperLedger: () => ({data: {status: 'OK', min_n: 30}}), usePaperToday: () => globalThis.__today}));
vi.mock('@/components/ui', () => ({
  Chip: ({children, tone, ...rest}) => <b {...rest}>{children}</b>,
  useDrawer: () => ({open: vi.fn(), close: vi.fn(), openId: null}),
  FactTiles: ({tiles}) => <div>{tiles.map(t => <i key={t.key} data-tile={t.key}>{`${t.label}: ${t.value}`}</i>)}</div>,
  DetailPanel: () => <div data-testid="detail" />,
  PageLayout: () => null,
}));
const {usePaperTodayCards, Group} = await import('../components/paper-ledger/PaperToday.jsx');
const {familyGroups, openSummary, paperTodayView} = await import('../components/paper-ledger/paper-today.js');
const {Groups} = await import('../components/backtesting/SetupTest.jsx');
const {testCards} = await import('../components/backtesting/TestTab.jsx');

const trade = (i, state, net) => ({idea_id: `x${i}`, basis: 'PAPER', state, symbol: `S${i}`, label: `S${i} NOV 100 CE`, family: 'BREAKOUT', kind: 'OPTION',
  side: 'BUY', lot_size: 50, opened_session: '2026-11-13', entry: 10, entry_at: '2026-11-13T10:00:00+05:30', stop: 8, targets: [14], targets_hit: 0,
  ...(state === 'closed' ? {exit: {price: 12, at: '2026-11-13T11:00:00+05:30', type: net > 0 ? 'TARGET_1_HIT' : 'STOP_HIT'},
    result: {net_rupees: net, net_r: net / 1000, cost_basis: 'AFTER_COSTS'}}
    : {price: {value: 9, at: '2026-11-13T15:29:00+05:30', basis: 'LAST_CLOSE'}, open: {net_rupees: net, net_r: net / 1000, cost_basis: 'AFTER_COSTS'}})});
const closedRows = [1, 2, 3, 4, 5, 6, 7].map(i => trade(i, 'closed', i % 2 ? 500 : -300));
const openRows = [8, 9].map(i => trade(i, 'in_trade', -1000));
const BODY = {status: 'OK', session: '2026-11-13', is_today: false, in_session: false, rows: [...closedRows, ...openRows],
  counts: {in_trade: 2, closed: 7, waiting: 0, not_traded: 0}, closed: {count: 7, priced: 7, net_rupees: 800, net_r: 0.8, with_r: 7},
  open: {count: 2, priced: 2, net_rupees: -94946, net_r: -19.78}};
const html = node => renderToStaticMarkup(node);
const text = s => s.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();

describe('T-3636 Research › Paper', () => {
  it('open now is its own Watch card with its count and net, not booked; the closed trades are the other card', () => {
    globalThis.__today = {data: BODY};
    let cards;
    function Probe() { cards = usePaperTodayCards(); return null; }
    html(<Probe />);
    expect(cards.map(c => [c.id, c.urgency])).toEqual([['paper-open', 'watch'], ['paper-today', 'info']]);
    expect(cards[0]).toMatchObject({title: 'Open now, not booked', count: 2});
    expect(text(html(cards[0].chip))).toBe('−₹94,946 · −19.78 R');
    expect((html(cards[1].body).match(/data-testid="paper-today-row"/g) || []).length).toBe(LAYOUT.lists.groupRows);   // closed only, first rows
    expect(html(cards[0].body)).not.toContain('data-state="closed"');
    expect(openSummary({open: {count: 0}})).toBeNull();
  });

  it('a group is folded to its head (trades, net, win %), lists the first rows and offers "Show all N"', () => {
    const [g] = familyGroups(paperTodayView(BODY).closed);
    expect(g).toMatchObject({count: '7 trades', win: '57 % won'});
    const out = html(<Group group={g} />);
    expect(out).not.toMatch(/<details[^>]* open/);
    expect(text(out)).toContain('Show all 7');
    expect((out.match(/data-testid="paper-today-row"/g) || []).length).toBe(LAYOUT.lists.groupRows);
  });
});

describe('T-3636 Research › Test', () => {
  const GROUPS = [
    {title: 'When and which candle', fields: [{path: 'evaluate_at', label: 'Check at', kind: 'number', help: 'When the check runs.'}]},
    {title: 'Volume', fields: [{path: 'volume.min_ratio', label: 'Least ratio', kind: 'number', help: 'Volume against its average.'}]},
    {title: 'Extra: VWAP', fields: [{path: 'extras.vwap.enabled', label: 'Use VWAP', kind: 'switch', help: 'Price above VWAP.'}]},
    {title: 'Extra: NIFTY day', fields: [{path: 'extras.nifty_day.enabled', label: 'Use NIFTY day', kind: 'switch', help: 'NIFTY up on the day.'}]},
  ];
  const config = {evaluate_at: 10, volume: {min_ratio: 1.5}, extras: {vwap: {enabled: true}, nifty_day: {enabled: false}}};

  it('sections fold (the first open), help is a tooltip, the extras are one chip list with the on ones open', () => {
    const out = html(<Groups groups={GROUPS} config={config} problems={[]} onChange={() => {}} />);
    expect((out.match(/data-testid="setup-section"/g) || []).length).toBe(2);
    expect(out).toMatch(/data-testid="setup-section" open=""><summary>When and which candle/);
    expect(out).toMatch(/data-testid="setup-section"><summary>Volume/);
    expect(text(out.replace(/title="[^"]*"/g, ''))).not.toContain('Volume against its average');
    expect(out).toContain('title="Volume against its average."');
    expect(text(out)).toContain('Extras · 1 on');
    const chips = [...out.matchAll(/data-on="(yes|no)">([^<]+)</g)].map(m => [m[2], m[1]]);
    expect(chips).toEqual([['VWAP', 'yes'], ['NIFTY day', 'no']]);
  });

  it('a field with a problem shows it and opens its section', () => {
    const out = html(<Groups groups={GROUPS} config={config} problems={[{path: 'volume.min_ratio', label: 'Least ratio', text: 'must be at least 1'}]} onChange={() => {}} />);
    expect(out).toMatch(/data-testid="setup-section" open=""><summary>Volume/);
    expect(text(out)).toContain('must be at least 1');
  });

  it('two areas: pick and run first (day, setup editor, days, run, named), the rest after in their order', () => {
    const c = id => ({id});
    const order = testCards([c('test-day'), c('test-day-runs'), c('option-lane'), c('test-day-packages')],
      [c('setup'), c('setup-run'), c('answer'), c('setup-runs'), c('named')]).map(x => x.id);
    expect(order).toEqual(['test-day', 'setup', 'test-day-runs', 'setup-run', 'named', 'option-lane', 'test-day-packages', 'answer', 'setup-runs']);
  });
});
