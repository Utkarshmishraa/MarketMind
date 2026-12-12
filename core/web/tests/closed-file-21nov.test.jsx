// Owner 21 Nov 2026, the closed trade file of BANKNIFTY NOV 63200 CE (Account B, 20 Nov), from the real leg's numbers:
// bought 60 at 318.90 at 10:23, sold 30 at 650 at 11:56, 30 at 1438.55 at 15:13, the stop at entry 263.05 trailed to 1442.85.
// Behaviour, not pixels: the entry time and the hold of the first fill, which stop is meant, one "what happened" block
// on every closed trade (a trade with no recorded levels says so in a plain sentence), the execution volume said once,
// and the page order: the selected trade's own cards first, every card about your whole book after, under its own name.
// A fixed clock and fixed data.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {renderWithQuery} from './support/render-query.jsx';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {ClosedFileView} = await import('../components/trades/TradeFile.jsx');
const {tradesCards} = await import('../components/trades/TradesPage.jsx');
const {WhatChangedBody, splitByTrade} = await import('../components/changes/WhatChanged.jsx');
const {executionOf} = await import('../components/trades/execution.js');

const NOW = Date.parse('2026-11-20T16:00:00+05:30');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();
const CODE = /\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/;   // no ticket numbers and no internal codes on screen

const ROW = {id: '9cb6f9ae62be', name: 'BANKNIFTY NOV 63200 CE', symbol: 'BANKNIFTY26NOV63200CE', underlying: 'BANKNIFTY', word: 'won', pct: 233.8, r: 12.93};
const FILLS = [
  {time: '2026-11-20T04:53:50+00:00', side: 'BUY', qty: 60, price: 318.9, effect: 'OPEN'},
  {time: '2026-11-20T06:26:08+00:00', side: 'SELL', qty: 30, price: 650, effect: 'CLOSE'},
  {time: '2026-11-20T09:43:29+00:00', side: 'SELL', qty: 30, price: 1438.55, effect: 'CLOSE'}];
const STORY = {
  targets: {state: 'REACHED', hit: 21, known: 21, first: {n: 1, level: 374.75, at: '2026-11-20T05:11:00+00:00'}, last: {n: 21, level: 1174.75, at: '2026-11-20T05:31:00+00:00'},
    text: '21 of 21 targets reached: target 1 374.75 at 10:41, then up to target 21 1,174.75 at 11:01.'},
  stop_moves: {count: 4, first: {level: 318.9}, last: {level: 1442.85, at: '2026-11-20T09:30:00+00:00'},
    text: 'The stop moved 4 times, from 263.05 at entry to 318.90 at 10:40, last to 1,442.85 at 15:00.'},
  exit: {kind: 'TRAILING_STOP', text: 'Trailing stop 1,442.85 was hit at 15:13. The closing fill was past it by 4.30 points.'}};
const LOG = [
  {type: 'TARGET_1_HIT', at: '2026-11-20T05:11:00+00:00', level: 374.75, traded: 376.0},
  {type: 'TRAIL_MOVED', at: '2026-11-20T09:30:00+00:00', level: 1442.85, traded: 1500},
  {type: 'TRAILING_STOP_HIT', at: '2026-11-20T09:43:25+00:00', level: 1442.85, traded: 1438.55},
  {type: 'TRAILING_STOP_HIT', at: '2026-11-20T09:43:31+00:00', level: 1442.85, traded: 1438.55}];
const ITEM = {
  entry_at: '2026-11-20T04:53:50+00:00', entry_at_basis: 'FIRST_FILL', tracked_from: '2026-11-20T09:23:37+00:00', entry_price: 318.9,
  exit_at: '2026-11-20T09:43:29+00:00', exit_price: 1044.275, stop: 263.05, quantity: 60, net_since_entry: 43_000, gross_since_entry: 43_200,
  charges_since_entry: 199.74, fills: FILLS, event_log: LOG, story: STORY,
  exit_slip: {points: 4.3, rupees: 129, stop: 1442.85, exit: 1438.55, quantity: 30, stop_kind: 'TRAILED', stop_at_entry: 263.05,
    text: 'The closing fill (30 qty, average 1,438.55) was 4.30 beyond the trailed stop 1,442.85 (the stop at entry was 263.05): ₹129.00 slip (0.04 of the trade\'s risk)'},
  review: {checks: [{id: 'stop', label: 'Stop recorded at entry', status: 'KEPT', detail: 'rule stop 263.05'},
    {id: 'exitStop', label: 'Exit at or before the stop', status: 'BROKEN', detail: 'closing fill 1,438.55 was 4.30 pts past the trailed stop 1,442.85'}],
  learn: 'Exit past the stop cost ₹129.00 (0.04 trade R): exit with a limit order when the stop is reached.'},
  execution: {status: 'AVAILABLE', volume: 'The contract traded 9,494,970 units (316,499 lots of 30) all day.',
    lesson: 'Your sell waited 0 s from placement to fill; the best bid / ask at placement was not recorded.',
    entry_lesson: 'Your buy waited 0 s from placement to fill; the best bid / ask at placement was not recorded.', basis: 'Kite order history',
    entries: [], exits: []}};

describe('the closed trade file of the real BANKNIFTY leg', () => {
  const t = text(renderWithQuery(<ClosedFileView row={ROW} item={ITEM} now={NOW} error="" />));

  it('says the entry time of the first fill and the hold from it, with when it was first tracked kept as a note', () => {
    expect(t).toMatch(/In ₹?318\.90 · 10:23/);
    expect(t).not.toMatch(/In [^A-Z]*14:53/);
    expect(t).toMatch(/Held 4\s*h/);   // about 4 h 50 min, not the 19 minutes of the old file
    expect(t).not.toMatch(/Held 19/);
    expect(renderWithQuery(<ClosedFileView row={ROW} item={ITEM} now={NOW} error="" />)).toContain('MarketMind first saw this trade at 14:53');
  });

  it('puts the price move with the exit price, not beside the net rupees', () => {
    expect(t).not.toMatch(/Net [^A-Z]*233\.8/);
    expect(renderWithQuery(<ClosedFileView row={ROW} item={ITEM} now={NOW} error="" />)).toContain('Price move from your entry: ');
  });

  it('says which stop is meant: the stop at entry for R, the trailed stop in force at the exit for the slip', () => {
    expect(t).toMatch(/Stop at entry ₹?263\.05/);
    expect(t).toMatch(/Stop at exit ₹?1,442\.85/);
    expect(t).toContain('Stop slip: The closing fill (30 qty, average 1,438.55) was 4.30 beyond the trailed stop 1,442.85');
    expect(t).not.toContain('1044.28');
  });

  it('shows one what-happened block: targets, stop moves and the exit once, then every event with its time and prices folded', () => {
    expect(t).toContain('21 of 21 targets reached: target 1 374.75 at 10:41');
    expect(t).toContain('The stop moved 4 times, from 263.05 at entry');
    expect(t.match(/was hit at 15:13/g)).toHaveLength(1);                  // recorded twice, said once
    expect(t).toContain('All 4 recorded events');
    expect(t).toMatch(/15:13 Trailing stop hit · level ₹?1,442\.85 · traded ₹?1,438\.55/);
    expect(t).toMatch(/10:41 Target 1 hit · level ₹?374\.75 · traded ₹?376\.00/);
  });

  it('a trade with no recorded levels says so in a plain sentence, never a ladder, and an old record says the time is not recorded', () => {
    const none = {...ITEM, stop: null, tracked_from: null, exit_slip: null, event_log: [{type: 'PERSONAL_OPENED', at: null, level: null, traded: null}],
      story: {targets: {state: 'NOT_TRACKED', hit: 0, known: 0, first: null, last: null,
        text: 'No targets were tracked for this trade: no rule levels were recorded (opened and closed between two Tracker reads: no levels were requested).'},
      stop_moves: {count: 0, first: null, last: null, text: 'No stop was recorded, so none moved.'},
      exit: {kind: 'EXIT_ORDER', text: 'No stop was hit: the trade was closed by an exit order.'}}};
    const n = text(renderWithQuery(<ClosedFileView row={ROW} item={none} now={NOW} error="" />));
    expect(n).toContain('No targets were tracked for this trade: no rule levels were recorded (');
    expect(n).toContain('No stop was recorded, so none moved.');
    expect(n).toContain('time not recorded Position opened');
    expect(n).not.toMatch(/Target \d+ hit/);
    expect(n).not.toContain('Stop at exit');
  });

  it('says the contract volume once; the entry and exit lines no longer repeat it', () => {
    expect(t.match(/The contract traded 9,494,970 units \(316,499 lots of 30\) all day\./g)).toHaveLength(1);
    expect(executionOf(ITEM).volume).toContain('316,499 lots of 30');
    expect(t).not.toMatch(/traded 316499 lots/);
    expect(renderWithQuery(<ClosedFileView row={ROW} item={ITEM} now={NOW} error="" />)).toContain('The average of your 2 sales');
  });

  it('puts no ticket number and no internal code on screen', () => {
    expect(t).not.toMatch(CODE);
  });
});

describe('the Trades page order with a closed trade selected', () => {
  const view = {parts: {open: {rows: []}, closed: {rows: [ROW]}, notes: null}};
  const cards = tradesCards({view, selected: {kind: 'closed', row: ROW}, now: NOW, canTrack: true});

  it('leads with the selected trade; whole-book facts stay under one closed fold', () => {
    expect(cards[0]).toMatchObject({id: 'trade', title: 'Trade file', lead: true});
    expect(cards.map(c => c.id)).toEqual(['trade', 'alerts', 'book-rest']);
    expect(cards[1].title).toBe('Alerts for this position');
    const fold = cards[2].body;
    expect(fold.type).toBe('details');
    expect(fold.props.open).toBeUndefined();
    expect(fold.props.children[1].map(c => c.props['data-testid'])).toEqual([
      'book-rest-book-alerts', 'book-rest-what-changed', 'book-rest-portfolio-risk', 'book-rest-scenario', 'book-rest-your-day',
    ]);
  });

  it('with no trade selected the page keeps its old order and card names', () => {
    const none = tradesCards({view: {parts: {}}, selected: null, now: NOW});
    expect(none[0].id).toBe('trade');
  });
});

describe('What changed beside a trade file', () => {
  const line = (id, name, pid) => ({id, at: '2026-11-20T15:07:00+05:30', tier: 'position', headline: `${name} changed from hold to exit`,
    record: {n: 0, label: 'Not enough history yet'}, subject: {name, position_id: pid}});
  const data = {session: '2026-11-20', last_session: true, note: 'What moved for your positions.', count: 2,
    pinned: [line('n', 'NIFTY NOV 25400 CE', 'e49072641381'), line('b', 'BANKNIFTY NOV 63200 CE', '9cb6f9ae62be')], folded: []};

  it("the selected trade's own change comes first under its name, the others under a heading of your book", () => {
    const words = text(render(<WhatChangedBody data={data} now={NOW} tier="position" focus={{positionId: '9cb6f9ae62be', name: 'BANKNIFTY Nov 63200 Call'}} />));
    expect(words.indexOf('This trade: BANKNIFTY Nov 63200 Call')).toBeLessThan(words.indexOf('BANKNIFTY NOV 63200 CE changed'));
    expect(words.indexOf('BANKNIFTY NOV 63200 CE changed')).toBeLessThan(words.indexOf('Other positions in your book'));
    expect(words.indexOf('Other positions in your book')).toBeLessThan(words.indexOf('NIFTY NOV 25400 CE changed'));
  });

  it('a trade with no change of its own says so and lists the others as other positions', () => {
    const words = text(render(<WhatChangedBody data={data} now={NOW} tier="position" focus={{positionId: 'zzz', name: 'TECHM Nov 1760 Call'}} />));
    expect(words).toContain('Nothing changed on TECHM Nov 1760 Call itself.');
    expect(words).toContain('Other positions in your book');
    expect(splitByTrade([], {positionId: 'x'})).toEqual({own: [], others: []});
  });
});
