// Owner 10 Nov 2026 ("fix the existing UI ... see how it was organised before"): the side-menu row is one card with its
// status chip inside it (Trades and Desk; owner 10 Nov: no ? per row); Trades History shows one view at a time and its list only the closed
// trades; Today's list ends with the alerts on your trades and the folded check against Kite; the Kite read and GIFT
// NIFTY lines are the header's only; the pullback read is a verdict, a timeline and folded reasoning; the Dashboard's
// "Ideas on the Desk" card shows the next session's setups. Fixed SIMULATED bodies and clock, static render; no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query.jsx';

vi.mock('next/navigation', () => ({usePathname: () => '/personal-trades', useRouter: () => ({push() {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {OpenRow, ClosedRow, default: TradesList} = await import('../components/trades/TradesList.jsx');
const {DeskRow} = await import('../components/desk/DeskRows.jsx');
const {OpenFile, ClosedFileView} = await import('../components/trades/TradeFile.jsx');
const {TradesView} = await import('../components/trades/TradesPage.jsx');
const {PullbackView} = await import('../components/trades/PullbackRead.jsx');
const {nextSetups} = await import('../lib/tomorrow-watchlist.js');

const NOW = Date.parse('2026-11-10T09:10:00+05:30');
const OPEN = {id: 'p1', name: 'BANKNIFTY JAN 60000 PE (SIMULATED)', pnl: -8725.5, pnl_pct: -17.7, entry: 1638.15, stop: 1441.55,
  now: {price: 1347.3, word: 'last close'}, word: 'stop hit', help: 'The price is through your stop.', opened_at: '2026-11-08T09:49:00Z'};
const CLOSED = {id: 'c1', name: 'NIFTY NOV 25000 CE (SIMULATED)', net: 1200, pct: 12, entry: 100, exit: 112, qty: 75, word: 'won', help: 'Closed above entry.'};
const VIEW = {parts: {open: {state: 'ok', rows: [OPEN]}, closed: {state: 'ok', rows: [CLOSED]}, sync: {state: 'ok', at: '2026-11-10T03:36:00Z', word: 'ok', help: 'Kite read fine'},
  gift: {state: 'ok', price: 25161, gap_pct: 0.5, word: 'up'}, kite: {state: 'match', word: 'match', rows: []},
  results: {state: 'ok', row: {trades: 3}, by_type: [], losing: []}, totals: null}};

/** The markup inside the first element carrying data-row-card (its own closing tag found by depth). */
function cardOf(html) {
  const start = html.search(/<(\w+)[^>]*data-row-card/);
  expect(start).toBeGreaterThanOrEqual(0);
  const tag = html.slice(start + 1).match(/^\w+/)[0];
  const re = new RegExp(`<${tag}[\\s>]|</${tag}>`, 'g');
  re.lastIndex = start + 1;
  let depth = 1, m;
  while ((m = re.exec(html))) { depth += m[0].startsWith('</') ? -1 : 1; if (!depth) return html.slice(start, m.index); }
  return html.slice(start);
}

describe('a side-menu row is one card with its chip inside (owner 10 Nov: no ? per row)', () => {
  it('Trades: the status word sits inside the row card, beside its pick button; the row has no ?', () => {
    for (const html of [renderWithQuery(<OpenRow row={OPEN} now={NOW} selected={false} onSelect={() => {}} />),
      renderWithQuery(<ClosedRow row={CLOSED} now={NOW} selected={false} onSelect={() => {}} />)]) {
      const card = cardOf(html);
      expect(card).toContain('data-testid="status-word"');
      expect(card).not.toMatch(/>\?<\/button>/);   // the row's line is in its trade file (next test)
      expect(card).toContain('ui-side-item');   // the pick button is inside the card, not the card itself
    }
  });
  it("Trades: the line that sat behind a row's ? is in its trade file, open and closed", () => {
    expect(renderWithQuery(<OpenFile row={OPEN} now={NOW} />)).toContain(`data-testid="file-note">${OPEN.help}<`);
    expect(renderWithQuery(<ClosedFileView row={CLOSED} item={{net_since_entry: 1200}} now={NOW} />)).toContain(`data-testid="file-note">${CLOSED.help}<`);
  });
  it('Desk: the status chip sits inside the row card; the reason is in the case, not behind a ?', () => {
    const row = {key: 'pick:PNB', band: 'watch', group: 'pick', label: 'PNB', status: 'Waits for Wed 11 Nov open',
      numbers: [{name: 'CE above', value: '132.48'}], why: 'CE, bullish', at: null, kind: 'pick'};
    const card = cardOf(renderWithQuery(<DeskRow row={row} now={NOW} selected={false} onSelect={() => {}} />));
    expect(card).toContain('data-testid="desk-row-status"');
    expect(card).not.toContain('aria-label="Why: PNB"');
  });
});

describe('Trades in its old organisation', () => {
  const page = extra => renderWithQuery(<TradesView view={VIEW} loading={false} error="" now={NOW} selectedId={null} onSelect={() => {}}
    onSync={() => {}} syncing={false} syncMsg="" {...extra} />);
  it('Today: open, closed, the alerts on your trades, the History link and the check against Kite folded last', () => {
    const html = page({tab: 'today'});
    const at = id => html.indexOf(`data-testid="${id}"`);
    expect(at('trades-open')).toBeGreaterThan(-1);
    expect(at('trades-open')).toBeLessThan(at('trades-closed'));
    expect(at('trades-closed')).toBeLessThan(at('list-alerts'));
    expect(at('list-alerts')).toBeLessThan(at('history-link'));
    expect(at('history-link')).toBeLessThan(at('list-kite-check'));
    expect(html).toMatch(/<details[^>]*data-testid="list-kite-check"/);
    expect(html).not.toContain('data-testid="history-views"');
  });
  it('the Kite read and GIFT NIFTY are the header\'s: no repeat on the page when they are fine', () => {
    const html = page({tab: 'today'});
    expect(html).not.toContain('data-testid="gift-line"');
    expect(html).not.toContain('Kite read');
    const failed = renderWithQuery(<TradesList view={{parts: {...VIEW.parts, sync: {state: 'ok', word: 'stale', help: 'Kite not read for 5 min'}}}}
      now={NOW} selectedId={null} onSelect={() => {}} onSync={() => {}} />);
    expect(failed).toContain('stale');   // a Kite read that is not ok still says so
  });
  it('History: the closed trades only, and one view at a time (Performance first, the journal on its button)', () => {
    const perf = page({tab: 'history'});
    expect(perf).not.toContain('data-testid="trades-open"');
    expect(perf).toContain('data-testid="trades-closed"');
    expect(perf).not.toContain('data-testid="list-alerts"');
    expect(perf).toMatch(/data-view="performance"[^>]*>Performance</);
    expect(perf).toContain('data-view="performance"');
    expect(perf).not.toContain('Import tradebook');
    const journal = page({tab: 'history', historyView: 'journal'});
    expect(journal).toContain('Import tradebook');
    expect(journal).not.toContain('Last 30 days');
  });
});

describe('the pullback read', () => {
  it('the verdict first, labelled AI, then a timeline of time and event, the reasoning folded', () => {
    const body = {limit_seconds: 120, tested_record: 'Tested record: no better than random.', note: 'You decide.',
      reads: [{read_id: 'r2', at: '2026-11-09T05:00:00Z', timeframe: '15m', state: 'READY', read: 'HOLDING', confidence: 'medium',
        provider: 'local', why: [{text: 'The candle closed back over the line.'}], record_line: 'AI record: 2 of 20 right', facts: {proves_it_wrong: {words: 'A 15m close below 3,213.00'}}},
      {read_id: 'r1', at: '2026-11-09T04:30:00Z', timeframe: '5m', state: 'FAILED', reason: 'AI read not available'}]};
    const html = renderWithQuery(<PullbackView body={body} />);
    const at = s => html.indexOf(s);
    expect(at('>AI<')).toBeLessThan(at('HOLDING, medium confidence'));
    expect(at('HOLDING, medium confidence')).toBeLessThan(at('data-testid="pullback-timeline"'));
    const timeline = html.slice(at('data-testid="pullback-timeline"'), at('data-testid="pullback-reasoning"'));
    expect(timeline.match(/<li/g)).toHaveLength(2);
    expect(timeline).toContain('10:30');
    expect(timeline).toContain('5m: AI read not available');
    expect(html).toMatch(/<details[^>]*data-testid="pullback-reasoning"[\s\S]*The candle closed back over the line/);
  });
});

describe('the Dashboard\'s Ideas on the Desk card', () => {
  it('shows the next session\'s list: its count and the first setups with CE or PE and the level', () => {
    const block = {desk_visible: true, heading: "For Wed 11 Nov, from Mon 9 Nov's close: 3 picks", picks: [
      {symbol: 'PNB', plain: {direction: 'CE, bullish'}, live: {triggers: [{level: 132.48, side: 'CE'}]}},
      {symbol: 'JUBLFOOD', plain: {direction: 'PE, bearish'}, live: {triggers: [{level: 427.2}]}},
      {symbol: 'INFY', plain: {direction: 'CE, bullish'}, live: {triggers: [{level: 1500}]}}]};
    const next = nextSetups(block, 2);
    expect(next).toMatchObject({heading: block.heading, count: 3, more: 1, provisional: false, overnight: '', changes: ''});
    expect(next.first.map(p => [p.symbol, p.levels])).toEqual([['PNB', 'CE above 132.48'], ['JUBLFOOD', 'PE below 427.20']]);
    expect(nextSetups({...block, desk_visible: false})).toBeNull();
  });
});
