// T-3068 (owner 6 Nov 2026: "our system is doing paper trading in real time, why am I not seeing them anywhere?"): Backtest >
// Paper's top card. Before it the page had only the scores built after the close: no paper-today model, card or Desk
// link existed. Fixture bodies of GET /api/ideas/paper-today (SIMULATED figures), no clock, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('@/hooks/usePaperLedger', () => ({
  usePaperLedger: () => ({data: {status: 'OK', min_n: 30}}),
  usePaperToday: () => globalThis.__today,
}));
vi.mock('@/components/ui', () => ({
  Chip: ({children, tone, ...rest}) => <b data-chip={tone} {...rest}>{children}</b>,
  useDrawer: () => ({open: vi.fn(), close: vi.fn(), openId: null}),
  FactTiles: ({tiles, testId}) => <div data-testid={testId}>{tiles.map(t => <i key={t.key} data-tile={t.key}>{`${t.label}: ${t.value}`}</i>)}</div>,
  DetailPanel: ({tiles = [], why, rows = [], testId}) => <div data-testid={testId || 'detail'}>{tiles.map(t => <i key={t.key} data-tile={t.key}>{`${t.label}: ${t.value}`}</i>)}
    {why ? <p data-why="">{why}</p> : null}{rows.filter(r => r.value).map(r => <s key={String(r.label)}>{`${r.label}: ${r.value}`}</s>)}</div>,
}));

import {averageText, exitReason, familyGroups, paperTodayView, resultTiles, PAPER_NOTE} from '../components/paper-ledger/paper-today';
import {RowDetail, usePaperTodayCards} from '../components/paper-ledger/PaperToday';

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

const CODES = /STOP_HIT|INTRADAY_BREAKDOWN|STAGED_BREAKOUT|AFTER_COSTS|ALERT_QUOTE|FALLBACK|TAPE|ACTIVE|LAST_BAR|in_trade|T-\d/;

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

  it('distinguishes the signal entry from the entry source used for the paper P&L', () => {
    // Observed GET /api/ideas/paper-today TATAELXSI row: entry is the signal price; result.fill_basis is TAPE.
    const [row] = paperTodayView(body([closed({entry: 128.3, result: {...closed().result, fill_basis: 'TAPE'}})])).closed;
    expect(row.entryPrice).toBe('₹128.30');
    expect(row.pnlEntrySource).toBe('Recorded quote tape');
    const detail = renderToStaticMarkup(<RowDetail row={row} />);
    expect(detail).toContain('Signal entry: ₹128.30');
    expect(detail).toContain('P&amp;L entry source: Recorded quote tape');
  });

  it('names the live ask a lane alert was priced from', () => {
    const [row] = paperTodayView(body([closed({result: {...closed().result, fill_basis: 'LANE_ASK'}})])).closed;
    expect(row.pnlEntrySource).toBe('Live ask at the alert');
  });

  it.each([['CANDLE', 'Candle price'], ['OVERNIGHT_GAP_OPEN', 'Next day’s opening price']])('names the %s entry the server can answer', (basis, words) => {
    const [row] = paperTodayView(body([closed({result: {...closed().result, fill_basis: basis}})])).closed;
    expect(row.pnlEntrySource).toBe(words);
  });

  it('does not expose an unknown fill-basis code', () => {
    const [row] = paperTodayView(body([closed({result: {...closed().result, fill_basis: 'UNEXPECTED'}})])).closed;
    expect(row.pnlEntrySource).toBe('Not recorded');
  });

  it('says so when a price is old or missing, and never shows a result without a price', () => {
    const view = paperTodayView(body([inTrade({price: {value: 70, at: '2026-11-06T10:31:00+05:30', basis: 'LAST_BAR', stale: true}}),
      inTrade({idea_id: 'a2', price: null, open: null})], {open: {count: 2, priced: 1, net_rupees: 10, net_r: 0.1, stale_prices: 1, no_price: 1}}));
    expect(view.inTrade[0].now).toMatch(/^₹70\.00 at 10:31.*old price$/);
    expect(view.inTrade[0].stale).toBe(true);
    expect(view.inTrade[1].now).toBe('No price yet');
    expect(view.inTrade[1].result).toBe('No result: price could not be read');
    expect(view.inTrade[1].tone).toBe('none');
    expect(view.facts).toContainEqual(['Prices', '1 old, 1 missing', 'none']);
  });

  it('T-3270: off-market an open trade shows the last close with its date and time; no price says why, never bare', () => {
    const off = {session: '2026-11-06', is_today: false, in_session: false};
    const view = paperTodayView(body([inTrade({price: {value: 1190.4, at: '2026-11-06T15:30:00+05:30', basis: 'LAST_TRADE', stale: false}}),
      inTrade({idea_id: 'a2', price: null, open: null})], off));
    expect(view.inTrade[0].now).toMatch(/^₹1,190\.40 · close 0?6 Nov 15:30$/);
    expect(view.inTrade[1].now).toBe('price could not be read: no quote or bar close stored for it');
    expect(view.inTrade[1].result).toBe('No result: price could not be read');
    const words = view.inTrade.flatMap(r => [r.now, r.result]);
    expect(words.filter(w => /No last price|^Not available$/.test(w))).toEqual([]);
  });

  it('an open row\'s price cell and popup say the session: "Now" in session, "Last close · day" after it, the reason with no price', () => {
    const [live] = paperTodayView(body([inTrade()])).inTrade;
    expect(live.exitPrice).toBe('Now ₹74.35');
    const off = {session: '2026-11-13', is_today: false, in_session: false};
    const [shut, none] = paperTodayView(body([inTrade({price: {value: 1190.4, at: '2026-11-13T15:30:00+05:30', basis: 'LAST_TRADE', stale: false}}),
      inTrade({idea_id: 'a2', price: null, open: null, price_reason: 'the stock price is still being fetched'})], off)).inTrade;
    expect(shut.exitPrice).toBe('Last close ₹1,190.40 · Fri 13 Nov');
    expect(none.exitPrice).toBe('price could not be read: the stock price is still being fetched');
    for (const r of [live, shut, none]) expect(r.exitPrice).not.toMatch(/^now /);
    const tile = row => renderToStaticMarkup(<RowDetail row={row} />).match(/data-tile="exit">([^<]*)</)[1];
    expect(tile(live)).toBe('Now: ₹74.35');
    expect(tile(shut)).toBe('Last close: ₹1,190.40');
    expect(tile(none)).toBe('Last close: price could not be read: the stock price is still being fetched');
  });

  it('T-3390: a stock row shows its shares, and a row without a price or a net shows the server reason', () => {
    const [stock] = paperTodayView(body([closed({lot_size: null, result: {...closed().result, quantity: 102}})])).closed;
    expect(stock.lot).toBe('102 shares');
    const [missing] = paperTodayView(body([inTrade({idea_id: 'a2', price: null, open: null, price_reason: 'the stock price is still being fetched'})])).inTrade;
    expect(missing.now).toBe('price could not be read: the stock price is still being fetched');
    const [unsized] = paperTodayView(body([closed({result: {gross_rupees: null, gross_r: 1.2, costs_rupees: null, net_rupees: null, net_r: null,
      cost_basis: 'NOT_MODELLED', reason: 'no stock trade size configured'}})])).closed;
    expect(unsized.costs).toBe('no stock trade size configured');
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
    function Probe() { return <>{usePaperTodayCards().map(c => <div key={c.id} data-title={c.title}>{c.body}{c.full}{c.detail}</div>)}</>; }
    return renderToStaticMarkup(<Probe />);
  };

  it('labels every row paper, says "no order placed" once (the page bar), not on every row; no internal code on screen', () => {
    const out = html([inTrade(), closed()]);
    const rows = out.match(/data-testid="paper-today-row"/g).length;
    expect(rows).toBe(2);   // one table row per trade (the card's popup is the basis, not the rows again)
    expect(out.match(/data-paper="yes"/g).length).toBe(rows);
    expect(out.split(PAPER_NOTE).length - 1).toBe(0);   // T-3636: the page bar says it (PaperBoard)
    expect(PAPER_NOTE).toBe('Paper: no order placed');
    expect(out.replace(/data-[a-z]+="[^"]*"/g, '')).not.toMatch(CODES);
    expect(out).not.toMatch(/data-testid="personal|position/i);
  });

  it('in a trade comes before closed; waiting ideas are one count, not rows', () => {
    const out = html([inTrade(), closed()]);
    expect(out.indexOf('data-state="in_trade"')).toBeLessThan(out.indexOf('data-state="closed"'));
    expect(out).toContain('Waiting 29');
  });

  it('T-2532 card rule: no face element says more than a few words', () => {
    globalThis.__today = {data: body([inTrade(), closed()])};
    function Face() { return <div>{usePaperTodayCards().map(c => <i key={c.id}>{c.body}</i>)}</div>; }
    const texts = renderToStaticMarkup(<Face />).split(/<[^>]+>/).map(t => t.trim()).filter(Boolean);
    const long = texts.filter(t => t.split(/\s+/).filter(w => w !== '·').length > 6);
    expect(long).toEqual([]);
  });

  it('a failed read says so; the card never draws old rows as if live', () => {
    globalThis.__today = {error: new Error('503')};
    function Probe() { const [c] = usePaperTodayCards(); return <i>{c.state}:{c.reason}</i>; }
    expect(renderToStaticMarkup(<Probe />)).toContain('na:Paper trades unavailable: 503');
  });

  // Owner 12 Nov 2026: "these cards show a bunch of lists with the profit section at the bottom"
  it('puts the result first: tiles for day net, won / lost, win %, best and worst, then the trades table', () => {
    const out = html([inTrade(), closed(), closed({idea_id: 'c2', label: 'TCS NOV 4100 CE', family: 'STAGED_BREAKOUT',
      exit: {price: 60, at: '2026-11-06T11:00:00+05:30', type: 'TARGET_1_HIT'},
      result: {net_rupees: 2400, net_r: 0.8, costs_rupees: 200, cost_basis: 'AFTER_COSTS'}})]);
    const card = out.slice(0, out.indexOf('data-testid="detail"'));
    const at = s => card.indexOf(s);
    expect(at('data-testid="paper-today-tiles"')).toBeGreaterThan(-1);
    expect(at('data-testid="paper-today-tiles"')).toBeLessThan(at('data-testid="paper-today-trades"'));
    for (const key of ['net', 'won', 'share', 'best', 'worst']) expect(card).toContain(`data-tile="${key}"`);
    expect(card).toContain('Won / lost: 1 / 1');
    expect(card).toContain('Win %: 50 %');
    expect(card).toContain('Best: +₹2,400');
    expect(card).toContain('Worst: −₹7,799');
  });

  it('groups the trades by idea type, foldable, each row: name, side, entry, exit, R, rupees and the exit reason chip', () => {
    const out = html([inTrade(), closed()]);
    expect(out.match(/<details[^>]*data-testid="paper-today-group"/g)).toHaveLength(2);
    expect(out).toContain('<th scope="col">Name</th><th scope="col">Side</th><th scope="col">Signal entry</th><th scope="col">Exit</th><th scope="col">R</th><th scope="col">₹</th><th scope="col">Why out</th>');
    const closedRow = out.slice(out.indexOf('data-state="closed"'));
    expect(closedRow).toMatch(/MOTILALOFS NOV 1100 CE[\s\S]*Buy[\s\S]*₹36\.75[\s\S]*₹27\.30[\s\S]*−1\.06 R[\s\S]*−₹7,799[\s\S]*data-testid="paper-today-reason">Stop hit/);
    const groups = familyGroups(paperTodayView(body([inTrade(), closed()])).closed);
    expect(groups.map(g => [g.title, g.count, g.netText])).toEqual([['Staged breakout', '1 trade', '−₹7,799']]);
  });

  it('a trade\'s popup is KPI tiles, a why line, then a compact table', () => {
    const [row] = paperTodayView(body([closed()])).closed;
    const out = renderToStaticMarkup(<RowDetail row={row} />);
    expect(out.indexOf('data-tile="rupees"')).toBeLessThan(out.indexOf('data-why'));
    expect(out.indexOf('data-why')).toBeLessThan(out.indexOf('Exit reason: Stop hit'));
    expect(out).toContain('Result: −₹7,799');
  });

  it('T-4313: the best and worst tiles name the contract in words, not by its code', () => {
    const rows = [{net: 15358, rupees: '+₹15,358', name: 'BANKNIFTY DEC 62400 CE'}, {net: -900, rupees: '−₹900', name: 'NIFTY 24th w NOV 25000 PE'}];
    const tiles = resultTiles(body([], {closed: {count: 2, priced: 2, net_rupees: 14458}}), rows);
    expect(tiles.find(t => t.key === 'best').foot).toBe('Bank NIFTY Dec 62400 Call');
    expect(tiles.find(t => t.key === 'worst').foot).toBe('NIFTY 24 Nov 25000 Put');
  });

  it('nothing closed is not a zero: the tiles say so', () => {
    const tiles = resultTiles(body([inTrade()], {closed: {count: 0, priced: 0}}), []);
    expect(tiles.find(t => t.key === 'net').value).toBe('Nothing closed');
    expect(tiles.find(t => t.key === 'share').value).toBe('—');
    expect(tiles.find(t => t.key === 'open')).toBeUndefined();   // T-3636: open now is its own Watch card (openSummary)
  });
});

describe('a fill away from its level (T-3893)', () => {
  const closed = note => ({session: '2026-11-06', counts: {closed: 1}, rows: [{idea_id: 'x', state: 'closed', side: 'BUY', entry: 150,
    exit: {price: 192.65, at: '2026-11-06T11:00:00+05:30', type: 'TARGET_1_HIT'},
    result: {exit_price: note ? 181.95 : 192.65, exit_note: note, net_rupees: 100, net_r: 1}}]});

  it('shows the price filled, the level and why', () => {
    const [row] = paperTodayView(closed('no recorded bid reached the target in its bar: the first bid after it (11:00:07)')).closed;
    expect(row.exitPrice).toBe('₹181.95');
    expect(row.exitNote).toBe('Level ₹192.65: no recorded bid reached the target in its bar: the first bid after it (11:00:07)');
  });

  it('a fill at the level carries no note', () => {
    const [row] = paperTodayView(closed(null)).closed;
    expect([row.exitPrice, row.exitNote]).toEqual(['₹192.65', null]);
  });
});
