// Owner 11 Nov 2026 ("Trades used to show more information; much went missing after edits"): what the old Trades page
// (before the 8 Nov rebuild) showed and the rebuilt page lost, back on the one prepared view: the money at each open
// position's stop, its expiry / square-off / carried chips and booked lots; the trade file's targets reached, stop moves,
// profit steps, plan and GTT, events and how the money is counted; the closed rows' Rule broken / No stop marks and the
// two red chips that filter them; ?sort=risk; the KPI tiles Won / lost, Given back, Rules broken, Room today; the day's
// advisory lines and the after-exit card; the closed file's rule tally. Fixed SIMULATED view, fixed clock; no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query.jsx';
import {afterExitWords, byRisk, chipCounts, extraKpis, filterRows} from '../components/trades/trades-extras.js';
import {alertName} from '../components/trades/trades-words.js';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {TradesView} = await import('../components/trades/TradesPage.jsx');
const {ClosedFileView, ruleTally} = await import('../components/trades/TradeFile.jsx');

const NOW = Date.parse('2026-11-06T11:00:00+05:30');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();
const FILE = {targets: [{n: 1, price: 105, hit_at: '2026-11-06T10:05:00+05:30'}, {n: 2, price: 120, hit_at: null}],
  stop_moves: [{from: 90, to: 92, at: '2026-11-06T10:10:00+05:30', who: 'you'}],
  // T-3933: the service sends a step for every target of the ladder (T1 and T2 here)
  profit_steps: {steps: [{label: 'T1', premium: 105, net_per_lot: 310}, {label: 'T2', premium: 120, net_per_lot: 1435}], underlying_label: 'approx.'},
  time: {expires_today: false, dte_trading: 2, mis_applies: true, mis_square_off_at: '2026-11-06T15:20:00+05:30'},
  gtt: {status: 'ACTIVE', triggers: [92, 135]}, state_line: 'Holding above the stop; T1 reached',
  events: [{type: 'OPENED', at: '2026-11-06T09:40:00+05:30', price: 100, summary: null}]};
const OPEN = {id: 'o1', name: 'Nifty Nov 24500 call (simulated)', symbol: 'NIFTY26N1124500CE', side: 'BUY', product: 'NRML', qty: 150, lots: 2, entry: 100,
  now: {price: 110, at: '2026-11-06T10:59:00+05:30', word: 'live'}, pnl: 1500, pnl_pct: 10, stop: 92, target: 120,
  opened_at: '2026-11-06T09:40:00+05:30', word: 'hold', broken_count: 1, file: FILE,
  risk: {state: 'at_risk', value: 4200, text: '₹4,200 to stop', r_now: 0.8}, booked: 'booked +₹1,200 today',
  chips: [{key: 'expiry', text: 'Expires in 2 sessions', tone: 'info'}, {key: 'carried', text: 'Carried', tone: 'info'}]};
const NOSTOP = {...OPEN, id: 'o2', name: 'Infy (simulated)', stop: null, broken_count: 0, file: {}, chips: [], booked: null,
  risk: {state: 'no_stop', value: null, text: 'No stop', r_now: null}};
const CLOSED = [{id: 'c1', name: 'Bank nifty put (simulated)', entry: 300, exit: 280, net: -600, pct: -6.7, exit_at: '2026-11-06T10:30:00+05:30',
  day: '2026-11-06', word: 'lost', broken: ['Chased the entry'], no_stop: true},
{id: 'c2', name: 'Tcs (simulated)', entry: 10, exit: 11, net: 100, pct: 10, exit_at: '2026-11-05T10:30:00+05:30', day: '2026-11-05', word: 'won', broken: [], no_stop: false}];
const NOTES = {state: 'ok', advisories: ['Advisory: today\'s P&L has given back 40% of its best.'], entries: '10th entry today — your advisory limit is 10.',
  given_back: 2200, best: 5600, after_exit: {underlying: 'NIFTY', show_until: '2026-11-06T11:10:00+05:30', reentries: 7, won: 1, net: -3400,
    window_minutes: 15, lookback_days: 30}};
const VIEW = {rev: 'e1-3', builtAt: '2026-11-06T11:00:00+05:30', parts: {open: {state: 'ok', rows: [OPEN, NOSTOP]}, closed: {state: 'ok', rows: CLOSED},
  totals: {state: 'ok', today: {label: 'Fri 6 Nov', is_today: true, net: 3400, trades: 2, won: 1, lost: 1, open: 1500},
    week: {from: '2026-11-02', to: '2026-11-06', net: 1750, trades: 4, won: 2, lost: 2}}, notes: NOTES, sync: {word: 'ok'}, kite: {state: 'match', word: 'match', rows: []}}};
const page = (extra = {}) => renderWithQuery(<TradesView view={VIEW} loading={false} error="" now={NOW} selectedId="o1"
  onSelect={() => {}} onSync={() => {}} syncing={false} syncMsg="" canTrack {...extra} />);

describe('Trades: the old page\'s information is back (owner 11 Nov 2026)', () => {
  it('each open position says the money at its stop, its chips and its booked lots', () => {
    const t = text(page());
    for (const part of ['₹4,200 to stop', 'booked +₹1,200 today', 'Expires in 2 sessions', 'Carried', 'No stop', '150 qty NRML']) expect(t).toContain(part);
  });
  it('the trade file has the targets reached, stop moves, steps, plan and GTT, events and how the money is counted', () => {
    const html = page();
    // owner 12 Nov 2026: the targets, steps and stop moves are the Targets & stop ladder; plan and GTT are chips
    for (const id of ['file-targets', 'price-ladder', 'file-risk', 'file-plan', 'file-events', 'file-basis']) expect(html).toContain(`data-testid="${id}"`);
    const t = text(html);
    for (const part of ['Target 1 reached 10:05 105.00', 'Target 2 120.00', 'Stop 90.00 → 92.00 · 10:10 · you',
      '+0.80 R now', '+₹310', 'MIS 15:20', 'Kite GTT set', 'Holding above the stop; T1 reached',
      'P&L: your own Kite fills']) expect(t).toContain(part);
    expect(html).toContain('title="GTT exit set on Kite · triggers 92.00, 135.00"');
  });
  it('T-4302: the red chips count only the rows the list shows (an older broken close is not counted on the list of the session)', () => {
    const older = {...CLOSED[0], id: 'c9', day: '2026-11-05'};
    const view = {...VIEW, parts: {...VIEW.parts, open: {state: 'ok', rows: []}, closed: {state: 'ok', rows: [older]}}};
    const t = text(page({view}));
    expect(t).toContain('Rule broken 0');
    expect(t).toContain('No stop 0');
  });
  it('T-4270: a target alert names the level it was hit at, so it is not read as the next target of the card', () => {
    expect(alertName({type: 'TARGET_1_HIT', level: 225}, 'Target 1 hit')).toBe('Target 1 hit at 225.00');
    expect(alertName({type: 'STOP_NEAR'}, 'Stop near')).toBe('Stop near');
  });
  it('the red chips count and filter: Rule broken and No stop; ?sort=risk puts no stop first, then the most at risk', () => {
    const counts = chipCounts([OPEN, NOSTOP], CLOSED);
    expect(counts).toEqual({broken: 2, nostop: 2});
    expect(filterRows('closed', CLOSED, 'broken').map(r => r.id)).toEqual(['c1']);
    expect(filterRows('open', [OPEN, NOSTOP], 'nostop').map(r => r.id)).toEqual(['o2']);
    expect(filterRows('open', [OPEN, NOSTOP], 'all')).toHaveLength(2);
    expect(byRisk([OPEN, NOSTOP]).map(r => r.id)).toEqual(['o2', 'o1']);
    const t = text(page());
    expect(t).toContain('Rule broken 2');
    expect(t).toContain('No stop 2');
    expect(text(page({filter: 'broken'}))).not.toContain('Tcs (simulated)');
    expect(text(page({sortByRisk: true}))).toContain('Open · most at risk first');
  });
  it('the strip adds Won / lost, Given back, Rules broken and Room today', () => {
    const k = extraKpis({totals: VIEW.parts.totals, notes: NOTES, open: [OPEN, NOSTOP], closed: CLOSED,
      riskDay: {room_today: {state: 'OK', limit: 10000, used: 2500, left: 7500, losses_in_a_row: 1}}});
    expect(k.map(x => [x.id, x.label])).toEqual([['wonlost', 'Won / lost · this week'], ['givenback', 'Given back'], ['broken', 'Rules broken'], ['room', 'Room today']]);
    expect(k[0].value).toBe('2 / 2');   // UI spec TO2: the week's count (net after charges), the window in the label
    expect(k[1].value).toBe('₹2,200');
    expect(k[2].value).toBe('2');   // the open position with a broken rule and the trade closed today with one
    expect(k[3].value).toMatch(/left$/);
    expect(text(page())).toContain('Won / lost');
    // T-2604: the four tiles are there while the view is read, so the strip never grows as it lands
    expect(extraKpis({loading: true}).map(x => [x.id, x.loading])).toEqual([['wonlost', true], ['givenback', true], ['broken', true], ['room', true]]);
  });
  it('the day\'s advisory lines and the after-exit card show while it lasts', () => {
    const t = text(page());
    expect(t).toContain('given back 40% of its best');
    expect(t).toContain('10th entry today');
    expect(t).toContain('After your exit on NIFTY');
    expect(afterExitWords(NOTES.after_exit, NOW).record).toBe('Re-entries (within 15 min, last 30 days): 1 of 7 won, net −₹3,400');
    expect(afterExitWords(NOTES.after_exit, Date.parse('2026-11-06T11:30:00+05:30'))).toBeNull();
  });
  it('a closed trade file says its rule tally, the stop slip and what to learn', () => {
    const checks = [{id: 'a', label: 'Entry window', status: 'KEPT'}, {id: 'b', label: 'Chase', status: 'BROKEN'}, {id: 'c', label: 'Plan', status: 'N/A'}];
    expect(ruleTally(checks)).toBe('1 kept · 1 broken · 1 not judged');
    const t = text(renderWithQuery(<ClosedFileView row={CLOSED[0]} now={NOW} error="" item={{review: {checks, learn: 'Wait for the candle close.'},
      exit_slip: {text: '3.2 pts past the stop'}, fills: [], events: []}} />));
    expect(t).toContain('1 kept · 1 broken · 1 not judged');
    expect(t).toContain('Stop slip: 3.2 pts past the stop');
    expect(t).toContain('To learn: Wait for the candle close.');
  });
});
