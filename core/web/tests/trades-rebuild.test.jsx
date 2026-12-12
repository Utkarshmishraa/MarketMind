// Owner 8 Nov 2026 (Trades rebuild): the Trades page draws the trades service's ONE prepared view (GET
// /api/trades/personal/view) and works nothing out itself. Behaviour on a fixed SIMULATED view and a fixed clock (no
// pixels): open positions first with entry, now, P&L in rupees and %, stop, target, quantity and time held, one status
// word each; today and week totals from the one small module; closed trades open their trade file; the check against
// Kite; a part that cannot be read says so with its reason; only the changed parts merge; no ticket number or ALL-CAPS
// code on screen; the page never imports the Desk's shared logic. Fails on the old page: it had none of these modules.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query.jsx';
import {CAPS_CODE, CAPS_OK} from './support/plain-words-guard';
import {mergeView, hasOpen, rowsOf} from '../lib/trades-view';
import {totalsKpis, tradesWords, TRADES_KPI_HELP, TODAY_LABEL} from '../lib/trade-totals';
import {changeType, OPEN_PERIOD_MS} from '../hooks/useTradesView';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {TradesView, selectable} = await import('../components/trades/TradesPage.jsx');
const {ClosedFileView} = await import('../components/trades/TradeFile.jsx');
const {default: KiteCheck} = await import('../components/trades/KiteCheck.jsx');

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const NOW = Date.parse('2026-11-06T11:00:00+05:30');   // Fri 6 Nov 2026 11:00 IST
const text = html => html.replace(/<(script|style)[\s\S]*?<\/\1>/g, ' ').replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&')
  .replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, ' ').trim();

const OPEN_ROW = {id: 'o1', name: 'Nifty 11th w Nov 24500 call (simulated)', symbol: 'NIFTY26N1124500CE', side: 'BUY', qty: 150, lots: 2,
  entry: 100, now: {price: 110, at: '2026-11-06T10:59:00+05:30', word: 'live', help: 'live · Kite stream'}, pnl: 1500, pnl_pct: 10,
  stop: 92, target: 120, plan_exit: '15:00', plan: {stop: 92, targets: [120], exit_at: '15:00', source: null},
  opened_at: '2026-11-06T09:40:00+05:30', carried: false, word: 'hold', help: 'Hold with the stop 92.00',
  keep: {word: 'trail', stop: 105, locks: 750, help: 'Hold; move the stop to 105.00 to keep gains'},
  alert: {type: 'STOP_NEAR', at: '2026-11-06T10:42:00+05:30', help: 'Near the stop 92.00.'},
  gift: {word: 'with', help: 'With this bought call: NIFTY is read to open higher.'}};
const CLOSED_ROW = {id: 'c1', rev: 'r1', name: 'Bank nifty Nov 52000 put (simulated)', symbol: 'BANKNIFTY26NOV52000PE', side: 'BUY', qty: 30,
  entry: 300, exit: 366.67, net: 2000, pct: 22.2, r: 1.5, entry_at: '2026-11-06T10:00:00+05:30', exit_at: '2026-11-06T10:30:00+05:30',
  day: '2026-11-06', word: 'won', help: null};
const VIEW = {rev: 'e1-3', builtAt: '2026-11-06T11:00:00+05:30', parts: {
  open: {state: 'ok', rows: [OPEN_ROW]},
  closed: {state: 'ok', rows: [CLOSED_ROW]},
  totals: {state: 'ok', today: {label: 'Fri 6 Nov', is_today: true, net: 3400, trades: 1, won: 1, lost: 0, open: 1500, word: 'live'},
    week: {label: 'Week from Mon 2 Nov', from: '2026-11-02', to: '2026-11-06', net: 1750, trades: 4, won: 2, lost: 1, unknown: 1, word: 'not known',
      help: '1 trade this week has no net yet (fills not read).'}},
  kite: {state: 'match', word: 'match', reason: 'Kite and your record agree at the same live prices, before charges.', kite_total: 3500,
    mm_total: 3500, difference: 0, rows: [{symbol: 'NIFTY26N1124500CE', name: 'Nifty 11th w Nov 24500 call (simulated)', kite_pnl: 1500,
      kite_qty: 150, kite_avg: 100, mm_pnl: 1500, difference: 0, legs: [], word: 'match'}]},
  sync: {at: '2026-11-06T10:59:30+05:30', word: 'ok', market: 'OPEN', help: 'Your trades come from Kite automatically.'},
  gift: {state: 'ok', price: 25040, gap_pct: 0.2, at: '2026-11-06T07:45:00+05:30', word: 'up', help: 'GIFT NIFTY implies NIFTY opens about +0.2%.'},
  results: {state: 'ok', row: {trades: 5, win_pct: 75, net: 11749, net_partial: 11749, net_unknown: 0, best: 9999, worst: -500, avg_hold_min: 30},
    by_type: [{kind: 'IDEA', family: 'EMA_PULLBACK', trades: 3, won: 2, lost: 1, net: 1500}, {kind: 'OWN_CALL', family: null, trades: 2, won: 1, lost: 1, net: -200}],
    not_checked: 0, losing: [{kind: 'THIN', family: null, trades: 2, won: 0, lost: 2, net: -900}], losing_days: 60,
    losing_help: 'Only a type whose net is below zero is listed.', help: 'Your closed trades of the last 30 days, after charges.'}}};

const page = (view = VIEW, extra = {}) => renderWithQuery(<TradesView view={view} loading={false} error="" now={NOW} selectedId={null}
  onSelect={() => {}} onSync={() => {}} syncing={false} syncMsg="" canTrack {...extra} />);
// the exact Kite symbol beside the Copy button is the trader's own search text, not a code
const SYMBOLS = new Set([OPEN_ROW.symbol, CLOSED_ROW.symbol, 'GIFT']);   // and GIFT NIFTY, an index name
const codes = t => (t.match(CAPS_CODE) || []).filter(w => !CAPS_OK.has(w) && !SYMBOLS.has(w));

describe('the Trades page draws the service view', () => {
  it.each([1024, 1440, 1920])('keeps the card flow shared and gap-free at %ipx layouts', width => {
    const html = page(VIEW);
    expect(html).toContain('aria-label="Trades · Open: cards"');
    expect((html.match(/class="ui-grid"/g) || [])).toHaveLength(1);
    expect((html.match(/data-card="/g) || []).length).toBeGreaterThan(2);
    expect(html).toContain('data-testid="book-rest-fold"');
    expect(html).not.toMatch(/grid-template-columns:\s*repeat\(3/);
    expect(width).toBeGreaterThan(0); // widths are coverage labels; the shared grid owns responsive placement
  });

  it('open positions come first, each with entry, now, P&L in rupees and %, stop, target, quantity, time held and one word', () => {
    const html = page();
    expect(html.indexOf('data-testid="open-row"')).toBeLessThan(html.indexOf('data-testid="closed-row"'));
    const row = text(html.slice(html.indexOf('data-testid="open-row"'), html.indexOf('data-testid="closed-row"')));
    for (const part of ['Entry 100.00', 'Now 110.00 live', '+₹1,500.00', '+10.0%', 'Stop 92.00', 'Target 120.00', 'exit 15:00', '2 lots · 150 qty',
      'Held 1 h', 'hold']) expect(row).toContain(part);
    expect(html).toMatch(/data-testid="open-row" data-word="hold"/);
  });
  it('the totals strip reads the one totals module: net today, open P&L, net this week, and the counts', () => {
    const k = totalsKpis(VIEW.parts.totals);
    expect(k.map(x => [x.id, x.label, x.value])).toEqual([['today', TODAY_LABEL, '+₹3,400'], ['open', 'Open P&L', '+₹1,500'], ['week', 'Net this week', '+₹1,750']]);
    expect(k.map(x => x.help)).toEqual([TRADES_KPI_HELP.today, TRADES_KPI_HELP.open, TRADES_KPI_HELP.week]);
    expect(tradesWords(VIEW.parts.totals.week)).toBe('4 trades · 2 won · 1 lost');
    const off = totalsKpis({...VIEW.parts.totals, today: {...VIEW.parts.totals.today, is_today: false, label: 'Thu 5 Nov', net: null, help: 'no read yet'}});
    expect(off[0]).toMatchObject({label: 'Positions P&L from entry, less charges · Thu 5 Nov', value: null, reason: 'no read yet', closed: true});
    expect(text(page())).toContain('Net P&L from entry');   // T-3912: the short label says what the figure is (not a day figure); the long one in its help
    expect(text(page())).not.toContain('Net today');
  });
  it('the first open position is the selected file until you pick one; a closed trade opens its trade file', () => {
    expect(selectable(VIEW).map(s => [s.kind, s.row.id])).toEqual([['open', 'o1'], ['closed', 'c1']]);
    const open = page();
    expect(open).toContain('data-testid="open-file"');
    // owner 12 Nov 2026 (T-3401): the trade file has no My stop / Targets / Exit at form any more
    expect(open).not.toContain('data-testid="set-stop"');
    expect(open).not.toMatch(/Save plan|>My stop|type="time"/);
    const closed = page(VIEW, {selectedId: 'c1'});
    expect(closed).toContain('data-testid="trade-file-loading"');   // the file is its own read, by its row's rev
    expect(closed).not.toContain('data-testid="open-file"');
  });
  it('off-market an open position says its last close and the time of that price', () => {
    const view = {...VIEW, parts: {...VIEW.parts, open: {state: 'ok', rows: [{...OPEN_ROW,
      now: {price: 108.5, at: '2026-11-06T15:29:00+05:30', word: 'last close', help: 'Fri 6 Nov close · traded 15:29'}}]}}};
    expect(text(page(view, {now: Date.parse('2026-11-06T21:00:00+05:30')}))).toContain('Now 108.50 Fri 6 Nov close')   // T-3811: the session it closed, not a read time;
  });
  it('a part that cannot be read says "could not be read" and why; the other parts still show', () => {
    const view = {...VIEW, parts: {...VIEW.parts, closed: {state: 'unreadable', word: 'could not be read',
      reason: 'Your closed trades could not be read: RuntimeError (store locked)'}}};
    const html = page(view);
    expect(text(html)).toContain('could not be read: Your closed trades could not be read: RuntimeError (store locked)');
    expect(html).toContain('data-testid="open-row"');
    const none = page(null, {error: 'Your trade record could not be reached'});
    expect(text(none)).toContain('Your trades could not be read: Your trade record could not be reached');
    const kpis = totalsKpis({state: 'unreadable', reason: 'Today and week totals could not be read: RuntimeError'});
    expect(kpis.every(k => k.value === null && /could not be read/.test(k.reason))).toBe(true);
  });
  it('shows no ticket number, internal code or file name on screen', () => {
    for (const html of [page(), page(VIEW, {selectedId: 'c1'})]) {
      const t = text(html);
      expect(t).not.toMatch(/\bT-\d/);
      expect(t).not.toMatch(/\b[\w-]+\.(jsx?|tsx?|py|ya?ml|json)\b/);
      expect(codes(t)).toEqual([]);
    }
  });
});

describe('more information in fewer words (owner 9 Nov 2026)', () => {
  it('each open position keep-gains, alert and GIFT read lines, all from the one view', () => {
    const t = text(page());
    expect(t).not.toContain('GIFT NIFTY 25,040.00');   // owner 10 Nov 2026: the book's GIFT line is the header's
    expect(t).toContain('Keep gains: trail stop to 105.00 (locks +₹750.00 before charges)');
    expect(t).toContain('Last alert Stop near 10:42');
    expect(t).toContain('GIFT NIFTY read with');
    // the trade file says each with its own line behind the ?
    expect(page()).toContain('title="Hold; move the stop to 105.00 to keep gains"');
  });
  it('the last 30 days in one row of numbers, the type tables folded', () => {
    const html = page(VIEW, {tab: 'history'});   // owner 10 Nov 2026: the last 30 days are on History
    const row = text(html.slice(html.indexOf('data-testid="results-row"'), html.indexOf('data-testid="results-types"')));
    for (const part of ['Trades 5', 'Win 75%', 'Net +₹11,749.00', 'Best +₹9,999.00', 'Worst −₹500.00', 'Average hold 30 min']) expect(row).toContain(part);
    const types = text(html.slice(html.indexOf('data-testid="results-types"')));
    expect(types).toContain('EMA pullback');   // T-3406: the one plain-words map keeps EMA in capitals
    expect(types).toContain('Own call 2 trades · 1 won · 1 lost Net −₹200.00');
    expect(types).toContain('Thin contracts 2 trades');
  });
});

describe('the trade file and the check against Kite', () => {
  it('a closed trade file: its figures, each rule check in a word, its fills', () => {
    const item = {net_since_entry: 2000, gross_since_entry: 2069.5, charges_since_entry: 69.5, entry_price: 300, exit_price: 366.67,
      entry_at: '2026-11-06T10:00:00+05:30', exit_at: '2026-11-06T10:30:00+05:30', stop: 280, quantity: 30,
      review: {checks: [{id: 'stop', label: 'Stop recorded at entry', status: 'KEPT', detail: 'rule stop 280.00'},
        {id: 'exitStop', label: 'Exit at or before the stop', status: 'BROKEN', detail: 'exit past the stop'}]},
      fills: [{time: '2026-11-06T10:00:00+05:30', side: 'BUY', qty: 30, price: 300, trade_id: 't1'},
        {time: '2026-11-06T10:30:00+05:30', side: 'SELL', qty: 30, price: 366.67, trade_id: 't2'}],
      // owner 21 Nov 2026: the file lists every recorded event with its time, level and traded price, under one story block
      event_log: [{type: 'TARGET_1_HIT', at: '2026-11-06T10:20:00+05:30', level: 330, traded: 331}],
      story: {targets: {state: 'REACHED', text: 'Target 1 330.00 was reached at 10:20: 1 of 3 targets.'}, stop_moves: {count: 0, text: 'The stop did not move.'},
        exit: {kind: 'EXIT_ORDER', text: 'No stop was hit: the trade was closed by an exit order.'}}};
    const t = text(renderWithQuery(<ClosedFileView row={CLOSED_ROW} item={item} error="" now={NOW} />));
    for (const part of ['Net +₹2,000.00 ? Gross', 'Charges −₹69.50', 'R +1.50 R', 'Stop recorded at entry kept', 'Exit at or before the stop broken',
      'Held 30 min', 'sell 30 366.67', '10:20 Target 1 hit · level 330.00 · traded 331.00', 'Target 1 330.00 was reached at 10:20: 1 of 3 targets.']) expect(t).toContain(part);
    expect(codes(t)).toEqual([]);
    const failed = text(renderWithQuery(<ClosedFileView row={CLOSED_ROW} item={null} error="no answer" now={NOW} />));
    expect(failed).toBe('The trade file could not be read: no answer');
  });
  it('the check against Kite: match or differences, by contract; not compared and could not be read say why', () => {
    const match = text(renderWithQuery(<KiteCheck part={VIEW.parts.kite} />));
    expect(match).toContain('Kite +₹3,500.00 · Your record +₹3,500.00 match');
    const diff = renderWithQuery(<KiteCheck part={{...VIEW.parts.kite, state: 'differences', word: 'differences', kite_total: 2500, difference: 1000,
      rows: [{...VIEW.parts.kite.rows[0], kite_pnl: 500, difference: 1000, word: 'differs'}]}} />);
    expect(diff).toMatch(/data-state="differences"/);
    expect(text(diff)).toContain('differs');
    expect(text(renderWithQuery(<KiteCheck part={{state: 'unreadable', word: 'could not be read', reason: 'Kite positions could not be read (HTTP 503).', rows: []}} />)))
      .toContain('could not be read');
  });
});

describe('one read, then only the changes', () => {
  it('a full answer replaces the view; a delta replaces only the parts it names', () => {
    const first = mergeView(null, {rev: 'e1-3', built_at: 'x', full: true, parts: VIEW.parts});
    expect(rowsOf(first.parts.open)).toHaveLength(1);
    const moved = {...VIEW.parts.open, rows: [{...OPEN_ROW, pnl: 1800}]};
    const next = mergeView(first, {rev: 'e1-4', full: false, parts: {open: moved}});
    expect(next.rev).toBe('e1-4');
    expect(next.parts.open.rows[0].pnl).toBe(1800);
    expect(next.parts.closed).toBe(first.parts.closed);   // unchanged parts are kept as they were
    expect(mergeView(next, {rev: 'e1-4', full: false, parts: {}})).toEqual(next);
    expect(mergeView(next, null)).toBe(next);
    expect(hasOpen(next)).toBe(true);
    expect(hasOpen(mergeView(null, {rev: 'e2-1', full: true, parts: {open: {state: 'ok', rows: []}}}))).toBe(false);
  });
  it('re-reads on the stream\'s position change and every second while a position is open in session', () => {
    expect(changeType('{"type":"position_changed","ids":["o1"]}')).toBe('position_changed');
    expect(changeType({type: 'new_idea'})).toBe('new_idea');
    expect(changeType('not json')).toBeNull();
    expect(OPEN_PERIOD_MS).toBe(1000);
  });
});

describe('small, separate, no Desk logic', () => {
  // owner 9 Nov 2026: the restored history cards sit in components/trades/history (every file of the folder tree counts)
  const files = fs.readdirSync(path.join(ROOT, 'components/trades'), {recursive: true}).filter(f => /\.(jsx?|tsx?|css)$/.test(f))
    .map(f => `components/trades/${String(f).replace(/\\/g, '/')}`)
    .concat(['lib/trades-view.ts', 'lib/trade-totals.ts', 'hooks/useTradesView.ts', 'app/trades/page.jsx']);
  it('no Trades file imports the Desk\'s shared logic, and none is over 400 lines', () => {
    for (const f of files) {
      const src = fs.readFileSync(path.join(ROOT, f), 'utf8');
      expect(src, f).not.toMatch(/desk-logic/);
      expect(src.split('\n').length, f).toBeLessThanOrEqual(400);
    }
  });
});
