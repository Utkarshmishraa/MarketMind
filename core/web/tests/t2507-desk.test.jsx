// T-2507 wave 2 B (owner 31 Oct 2026, docs/designs/T-2507-one-job-per-page.md 8.1, 8.2 Desk, 8.4, 8.6): the Desk answers
// "which idea do I take, watch or reject, and how big?". Behaviour on SIMULATED data with a fixed clock; each block fails
// on the old code (day net / open trades / losses KPIs, "Watch only", no Size, Room today, Against the plan, Past results
// chip, expiry words, new-since count or ?review= target; the Review Today day summary; the phone's full case).
import {createRequire} from 'node:module';
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {roomToday} from '../lib/room-today.js';
import {deskKpis} from '../components/desk/desk-kpis.js';
import {PHONE_CARDS, caseCards} from '../components/desk/deskCards.jsx';
import {OpenTradesLink} from '../components/desk/DeskList.jsx';
import {readSizeMargin, sizeSubject} from '../components/desk/SizeCard.jsx';
import {newSince} from '../lib/alert-view.js';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');
const V = require('../lib/desk-logic/desk-view.js');
const REVIEW = require('../lib/desk-logic/desk-review.js');
const AI = require('../lib/desk-logic/desk-ai.js');
const {sizeView, marginRequest} = require('../lib/desk-logic/size-view.js');
const {againstPlan} = require('../lib/desk-logic/against-plan.js');

const NOW = Date.parse('2026-10-28T05:00:00Z');   // Wed 28 Oct 10:30 IST
const at = min => new Date(NOW - min * 60000).toISOString();
const card = (id, min, over = {}) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: at(min),
  payload: {symbol: 'NIFTY', event_type: 'ACTIVATED', side: 'BUY', price: 120, idea_id: id,
    contract: {tradingsymbol: `NIFTY26N03${id}CE`, option_type: 'CE', lot_size: 75, underlying: 'NIFTY', strike: 24400, expiry: '2026-11-03'},
    detail: {stop: 100, targets: [150, 170]}},
  risk_gate: {verdict: 'PASS', checks: []}, ...over});
const TAKE = card('T1', 4, {desk_action: 'TAKE', why_take: 'Risk checks pass', ready_since: at(2)});
const W1 = card('W1', 3, {desk_action: 'WATCH', watch_reason: 'Price ran: 14% above the entry'});
const W2 = card('W2', 50, {desk_action: 'WATCH', watch_reason: 'Price ran: 11% above the entry'});
const W3 = card('W3', 60, {desk_action: 'WATCH', watch_reason: 'No live price: no quote'});
// the verified session calendar from 28 Oct: Wed 28 .. Tue 3 Nov (no holiday)
const days = ['2026-10-28', '2026-10-29', '2026-10-30', '2026-11-02', '2026-11-03'];
const sessionDays = {days: Object.fromEntries([...days.map(d => [d, 'OPEN']), ['2026-10-31', 'WEEKEND'], ['2026-11-01', 'WEEKEND']]),
  from: '2026-10-28', to: '2026-11-03', verified: true};
const SILENCED = {by_segment: {FNO: {shown: 5, silenced: 0, by_reason: {}}, STOCK: {shown: 1, silenced: 0, by_reason: {}}}};
const src = {session: {mode: 'LIVE', calendar_verified: true}, limits: {}, sessionDays,
  // T-2847: today's alert record (ideas compute_stats): 6 alerts that need you, the bell's tiers
  monitor: {config: {}, active: [], waiting: [], alerts: [], silenced: SILENCED,
    alert_stats: {day: '2026-10-28', total: 9, by_tier: {critical: 1, action: 5, info: 3}, groups_by_tier: {critical: 1, action: 5, info: 3}, count_tiers: ['action', 'critical']},
    queue: {items: [TAKE, W1, W2, W3], blocked: [], hard_to_exit: [], held: [], notices: [], watch: []}}};
const desk = M.buildDesk(M.srcBundle(src), {now: NOW});
// T-2509: the server's room_today (core/ideas/room_today.py room), SIMULATED
const room = (over = {}) => ({limit: null, used: 2350.4, left: null, losses_in_a_row: 1, warn_at: null, state: 'NO_LIMIT', source: 'owner setting',
  set_at: null, enforcement: 'ADVISORY', blocking: false, reason: null, ...over});
const RISK_DAY = {realised_net: -2350.4, pattern: {facts: {losses_in_a_row: 1}}, account: {live_cash: 50000}, room_today: room()};

describe('the KPI strip: Ready, Not takeable now, Alerts today, Favoured side, Room today', () => {
  const k = deskKpis(desk, {monitor: src.monitor, riskDay: RISK_DAY, sessionDays, at: {monitor: NOW, riskDay: NOW}, err: {}}, NOW);
  it('has these five tiles and no day net, open trades or losses in a row', () => {
    expect(k.map(x => x.label)).toEqual(['Ready - verified', 'Being tested on paper', 'Alerts today', 'Favoured side', 'Room today']);
    expect(k.map(x => x.id)).not.toEqual(expect.arrayContaining(['daynet', 'open', 'losses']));
  });
  it('Not takeable now names its most common reason; Alerts today counts what reached you', () => {
    const watch = k.find(x => x.id === 'watch'), alerts = k.find(x => x.id === 'alerts');
    expect([watch.value, watch.change]).toEqual(['3', 'price ran']);
    expect(alerts.value).toBe('6');
  });
  it('Room today: no limit set, with the loss and the streak; advisory', () => {
    const tile = k.find(x => x.id === 'room');
    expect([tile.value, tile.change, tile.state]).toEqual(['No limit set', '₹2,350 lost today · 1 loss in a row', 'info']);
    expect(tile.help).toMatch(/never blocks/);
  });
});

// T-2509 W: Room today words the server's room_today with every state; nothing is computed on the web (old code: it
// computed the loss from realised_net and its own amber share, and had no OVER, NO_LIMIT or UNKNOWN state).
describe('Room today reads the served room_today, every state (T-2509)', () => {
  it('OK, NEAR (amber), OVER (red): what is left of your limit', () => {
    expect(roomToday({room_today: room({state: 'OK', limit: 10000, used: 4000, left: 6000})}))
      .toMatchObject({value: '₹6,000 left', change: 'of ₹10,000 · 1 loss in a row', tone: 'ok'});
    expect(roomToday({room_today: room({state: 'NEAR', limit: 10000, used: 8000, left: 2000})})).toMatchObject({value: '₹2,000 left', tone: 'act'});
    expect(roomToday({room_today: room({state: 'OVER', limit: 10000, used: 12500, left: -2500})})).toMatchObject({value: 'Over by ₹2,500', tone: 'crit'});
  });
  it('NO_LIMIT says "No limit set"; UNKNOWN is never shown as room left', () => {
    expect(roomToday({room_today: room()})).toMatchObject({value: 'No limit set', left: null, tone: 'info'});
    const unknown = roomToday({room_today: room({state: 'UNKNOWN', limit: 10000, used: null, left: 6000, reason: 'realised P&L unknown on A'})});
    expect(unknown).toMatchObject({value: null, left: null, reason: 'Not known: realised P&L unknown on A', tone: 'act'});
  });
  it('a body without room_today (an older server) or no body: not known, never a figure of its own', () => {
    expect(roomToday({realised_net: -4000, daily_budget: 18000})).toMatchObject({state: 'NOT_SERVED', value: null, left: null});
    expect(roomToday(null).reason).toBe('the trades service did not answer with today’s loss');
  });
});

describe('Size: money needed per lot states limits only and never suggests a size', () => {
  const BUY = {cash_per_lot: 9150.5, loss_per_lot_all_in: 1612.4, loss_per_lot_at_stop: 1500, lots_that_fit_by_cash: 5,
    at_most: {lots: 3, by: 'cash'}, kelly_full: 0.2, kelly_fractional: 0.05, alternatives: ['a smaller strike'], text: 'Lots that fit: 5', unavailable: {}};
  const LIST_SELL = {cash_per_lot: null, loss_per_lot_at_stop: 4000, unavailable: {margin: 'the margin one lot needs comes from Kite\'s margin calculation for the selected idea (the Desk Size card); it is not read for every card'}};
  it('option buying: cash per lot, risk to the stop, what the cash covers; no limit set', () => {
    const v = sizeView(BUY, {budget: {live_cash: 47000}, room: roomToday(RISK_DAY)});
    expect(v.rows.map(r => [r.label, r.value])).toEqual([['1 lot needs (cash)', '₹9,151'], ['Risks to the stop', '₹1,612 per lot with charges'],
      ['Round-trip charges', 'Not available: the server sent no charges'], ['Cash covers', '5 lots (Kite cash ₹47,000)'], ["Today's room allows", 'No limit set']]);
    expect(JSON.stringify(v)).not.toMatch(/at most|kelly|smaller strike|Lots that fit/i);
    expect(v.note).toBe('You pick the size; the app never suggests one.');
  });
  it('option selling, futures, shorts: the selected idea\'s Kite margin per lot with its time, and the lots it covers', () => {
    const data = {margin_per_lot: 120000, margin_as_of: '2026-10-28T05:01:00+00:00', margin_source: 'Kite order margins', lots_that_fit_by_margin: 2, unavailable: {}};
    const v = sizeView(LIST_SELL, {budget: {live_cash: 250000}, margin: {data, loading: false, error: ''}});
    expect(v.margin).toBe(true);
    expect(v.rows.map(r => [r.label, r.value])).toEqual([['1 lot needs (margin)', '₹1,20,000 (Kite, 10:31)'], ['Risks to the stop', '₹4,000 per lot before charges'],
      ['Round-trip charges', 'Not available: the server sent no charges'], ['Margin covers', '2 lots (Kite cash ₹2,50,000)'], ["Today's room allows", 'Not known']]);
    const none = sizeView(LIST_SELL, {margin: {data: {margin_per_lot: null, lots_that_fit_by_margin: null, unavailable: {margin: 'Kite session not valid on this machine today'}}}});
    expect(none.rows[0].value).toBe('Not available: Kite session not valid on this machine today');
    expect(sizeView(LIST_SELL, {margin: {data: null, loading: true}}).rows[0].value).toBe("Not available: reading Kite's margin for this idea…");
  });
  it('a list row is never read: it says the margin is read for the selected idea', () => {
    const v = sizeView(LIST_SELL, {});
    expect(v.rows[0]).toMatchObject({label: '1 lot needs (margin)', value: 'Not available: margin read for the selected idea'});
    expect(v.rows.find(r => r.key === 'covers').value).toBe('Not available: margin read for the selected idea');
  });
  it('the margin read is asked for sells, futures and shorts only, with the contract and the segment', () => {
    expect(marginRequest({option: true, side: 'BUY', exchange: 'NFO', tradingsymbol: 'NIFTY26N0324400CE', lotSize: 75})).toBeNull();
    expect(marginRequest({option: true, side: 'SELL', exchange: 'NFO', tradingsymbol: 'nifty26n0324400pe', lotSize: 75, entry: 120, stop: 160}))
      .toEqual({exchange: 'NFO', tradingsymbol: 'NIFTY26N0324400PE', kind: 'OPTION', side: 'SELL', lot_size: 75, entry: 120, stop: 160});
    expect(marginRequest({option: false, side: 'BUY', exchange: 'NFO', tradingsymbol: 'NIFTY26NOVFUT', lotSize: 75})).toMatchObject({kind: 'FUTURE', side: 'BUY'});
    expect(marginRequest({option: false, side: 'SELL', exchange: 'NSE', tradingsymbol: 'INFY'})).toMatchObject({kind: 'EQUITY', side: 'SELL', lot_size: 1});
  });
  it('the Size card reads the idea\'s segment and posts one margin read for the selected idea only', async () => {
    const row = desk.byKey.get('q:E-T1');   // a bought NIFTY call: cash, no margin read
    expect(sizeSubject(row)).toMatchObject({option: true, side: 'BUY', tradingsymbol: 'NIFTY26N03T1CE', lotSize: 75, entry: 120, stop: 100});
    expect(marginRequest(sizeSubject(row))).toBeNull();
    const post = vi.fn(async () => new Response(JSON.stringify({margin_per_lot: 1}), {status: 200}));
    const body = marginRequest({option: true, side: 'SELL', exchange: 'NFO', tradingsymbol: 'NIFTY26N0324400PE', lotSize: 75, entry: 120, stop: 160});
    await readSizeMargin(body, post);
    expect(String(post.mock.calls[0][0])).toMatch(/\/api\/ideas\/risk-budget\/size$/);
    expect(JSON.parse(post.mock.calls[0][1].body)).toEqual(body);
    const refused = vi.fn(async () => new Response(JSON.stringify({detail: 'service token missing'}), {status: 403}));
    await expect(readSizeMargin(body, refused)).rejects.toThrow('service token missing');
  });
  it("today's room allows whole lots once a limit exists; never when the room is not known", () => {
    const roomOf = v => v.rows.find(r => r.key === 'room').value;
    expect(roomOf(sizeView(BUY, {room: roomToday({room_today: room({state: 'OK', limit: 10000, used: 5000, left: 5000})})}))).toBe('3 lots');
    expect(roomOf(sizeView(BUY, {room: roomToday({room_today: room({state: 'UNKNOWN', limit: 10000, reason: 'x'})})}))).toBe('Not known: x');
  });
  // T-2905 (T-373 acceptance; live 5 Nov: 'Risks to the stop ₹4,095 per lot with charges' and no charges figure, no
  // break-even). Old code: the card dropped the served costs_per_lot and break_even_premium.
  it('the card shows the served round-trip charges and an option\'s break-even premium', () => {
    const v = sizeView({...BUY, costs_per_lot: 112.4, break_even_premium: 122.35}, {});
    const by = Object.fromEntries(v.rows.map(r => [r.key, r.value]));
    expect(by.charges).toBe('₹112 per lot, in and out');
    expect(by.breakeven).toBe('122.35 (no gain or loss after charges)');
    expect(v.rows.map(r => r.key)).toEqual(['need', 'risk', 'charges', 'breakeven', 'covers', 'room']);
    const fut = sizeView({...LIST_SELL, costs_per_lot: null, unavailable: {...LIST_SELL.unavailable, costs: 'charges and slippage are modelled for option buying only'}}, {});
    expect(fut.rows.find(r => r.key === 'charges').value).toBe('Not available: charges are worked out for option buying only');
    expect(fut.rows.some(r => r.key === 'breakeven')).toBe(false);   // not served for this kind: no row
    const noRates = sizeView({...BUY, costs_per_lot: null, break_even_premium: null, unavailable: {costs: 'charges unknown (costs.yaml unreadable)'}}, {});
    expect(noRates.rows.find(r => r.key === 'breakeven').value).toBe('Not available: the charge rates could not be read');
    expect(JSON.stringify(noRates.rows)).not.toMatch(/\.yaml/);
  });
});

describe('Against the plan: one line placing the idea against the day\'s NIFTY plan', () => {
  const plan = {today: {levels: {bullish_above: 24350, bearish_below: 24180}}};
  it('a bought call above the calls level agrees; a bought put above the puts level is not yet', () => {
    expect(againstPlan({underlying: 'NIFTY', optionType: 'CE', side: 'BUY'}, plan, 24410).text).toBe('Plan: calls above 24,350 · now 24,410 · agrees');
    expect(againstPlan({underlying: 'NIFTY', optionType: 'PE', side: 'BUY'}, plan, 24410)).toMatchObject({state: 'not-yet', text: 'Plan: puts below 24,180 · now 24,410 · not yet'});
  });
  it('segment-generic: a sold put leans up; another underlying and a missing plan say so', () => {
    expect(againstPlan({underlying: 'NIFTY', optionType: 'PE', side: 'SELL'}, plan, 24410).state).toBe('agrees');
    expect(againstPlan({underlying: 'BANKNIFTY', optionType: 'CE', side: 'BUY'}, plan, 1).state).toBe('other');
    expect(againstPlan({underlying: 'NIFTY', optionType: 'CE', side: 'BUY'}, null, 1).state).toBe('no-plan');
  });
});

describe('lanes and rows', () => {
  it('rows carry days to expiry in the calendar\'s words', () => {
    expect(M.rowView(desk.byKey.get('q:E-T1'), null, false).dte).toEqual({text: 'Expires in 4 sessions', today: false});
  });
  it('"new since HH:MM" counts the rows that arrived after your last look', () => {
    expect(newSince(desk.lanes.find(l => l.id === 'watch').rows.map(r => r.sortAt), NOW - 10 * 60000).text).toBe('1 new since 10:20');
    expect(newSince([], NOW).text).toBe('');
    expect(newSince(desk.lanes.find(l => l.id === 'watch').rows.map(r => r.sortAt), null).text).toBe('');
  });
});

describe('the case: header, Past results, cards in urgency order, phone', () => {
  const row = desk.byKey.get('q:E-T1');
  const steps = M.caseSteps(row, M.srcBundle(src), {now: NOW});
  const T = V.ticketOf(row, steps, M.srcBundle(src), NOW);
  const withBt = {...M.srcBundle(src), dayPolicy: {backtest_results: {state: 'STALE', stale: true, covered_through: '2026-10-26'}}};
  it('the header keeps the stop and how far the price is from it', () => {
    const head = V.caseHead(row, steps, T, M.srcBundle(src), {now: NOW});
    expect(head.cells.map(c => c.field)).toEqual(['stop', 'dist']);
    expect(head.cells[1].label).toBe('To stop');
  });
  it('Past results: net per lot, trades and the date, "not current" when the night run did not finish', () => {
    const item = {payload: {backtest_gate: {expectancy: -186, n: 1240, as_of: '2026-10-27'}}};
    expect(M.pastResults(item).text).toBe('Past results −₹186/lot after costs · 1,240 trades · to Tue 27 Oct');
    const head = V.caseHead({...row, src: {...row.src, ...item}}, steps, T, withBt, {now: NOW});
    expect(head.past).toMatchObject({stale: true, tone: 'act'});
    expect(head.past.text).toMatch(/· not current$/);
    expect(head.measured).toBeUndefined();
  });
  const ctx = {T, steps, head: V.caseHead(row, steps, T, M.srcBundle(src), {now: NOW}), isAcked: () => false, actions: {}, aiCore: null, test: true,
    readOnly: true, learn: false, budget: {live_cash: 47000}, riskDay: RISK_DAY, plan: null, indices: null, now: NOW};
  it('cards: act now, watch, information; no Four questions, Money or Market context card', () => {
    const ids = caseCards(row, ctx).map(c => c.id);
    expect(ids.slice(0, 5)).toEqual(['decision', 'size', 'levels', 'plan', 'past']);
    expect(ids).not.toEqual(expect.arrayContaining(['plain', 'money', 'context', 'risk', 'score']));
    const titles = caseCards(row, ctx).map(c => c.title);
    expect(titles.slice(0, 3)).toEqual(['Decision', 'Money needed per lot', 'Trade levels']);
  });
  it('the phone shows Decision, Size and Trade levels only', () => {
    expect(caseCards(row, {...ctx, phone: true}).map(c => c.id)).toEqual(PHONE_CARDS);
  });
  it("T-3216: the Decision card says plainly when the idea's name is on tonight's list, and nothing otherwise", () => {
    const decision = r => renderToStaticMarkup(caseCards(r, ctx).find(c => c.id === 'decision').body);
    const listed = {...row, idea: {...(row.idea || {}), on_list: {label: "On tonight's list (#3 of 12)"}}};
    expect(decision(listed)).toContain('data-testid="on-tonights-list"');
    expect(decision(listed)).toContain('On tonight&#x27;s list (#3 of 12)');
    expect(decision(row)).not.toContain('on-tonights-list');
  });
  it('the Size card never renders a suggested size', () => {
    const size = caseCards({...row, src: {...row.src, sizing: {cash_per_lot: 9000, lots_that_fit_by_cash: 5, at_most: {lots: 3, by: 'cash'}, text: 'Lots that fit: 5', unavailable: {}}}}, ctx)
      .find(c => c.id === 'size');
    const html = renderToStaticMarkup(size.body);
    expect(html).toContain('5 lots');
    expect(html).not.toMatch(/at most|Lots that fit/i);
  });
});

describe('Review and the AI note', () => {
  it('?review=alerts|today opens that section; anything else nothing', () => {
    expect(REVIEW.sectionFromSearch('?review=alerts')).toBe('alerts');
    expect(REVIEW.sectionFromSearch('?x=1&review=today')).toBe('today');
    expect(REVIEW.sectionFromSearch('?review=summary')).toBeNull();
  });
  it('Today is the ideas\' outcomes only (no alert counts, paper tiers or your trades)', () => {
    expect(REVIEW.summaryView).toBeUndefined();
    expect(REVIEW.SECTIONS.find(s => s.id === 'today').blurb).not.toMatch(/paper|your trades/i);
  });
  it('the AI note\'s face is its first sentence', () => {
    expect(AI.briefText('**Calls lead.** The spread is thin; T1 is 25 points away.')).toBe('Calls lead.');
  });
});

// T-2507 B2 (lead, 31 Oct 2026): the Desk decides on ideas only. Open trades have one home, Trades; an alert on one opens
// it there; the Desk keeps one link line built on the header's own open-risk reader. Fails on the old code: a My trades
// lane (rows, keys, phone tab), a Desk copy of the trade's case, and no open-trades link.
describe('B2: no My trades lane on the Desk', () => {
  const POS = {key: 'P9', position_id: 'P9', tradingsymbol: 'NIFTY26N0324400CE', name: 'SIM NIFTY 24400 CE', exchange: 'NFO', side: 'BUY',
    option_type: 'CE', quantity: 75, lots: 1, lot_size: 75, avg_price: 120, ltp: 118, opened_at: at(30), quote_age_seconds: 2};
  const STOP = {event_id: 'stop-P9', event_at: at(1), event_type: 'STOP_HIT', tier: 'critical', category: 'PERSONAL_TRADE', position_id: 'P9', tradingsymbol: POS.tradingsymbol};
  const withTrade = M.buildDesk(M.srcBundle({...src, monitor: {...src.monitor, active: [POS], alerts: [STOP]}}), {now: NOW});
  it('the lanes are Ready, Not takeable now and Done today; no trade row to select or walk to', () => {
    expect(withTrade.lanes.map(l => l.id)).toEqual(['decide', 'watch', 'done']);
    expect(withTrade.byKey.has('pos:P9')).toBe(false);
    expect(M.viewRows(withTrade, M.laneOrder()).some(r => r.kind === 'position')).toBe(false);
    expect(M.defaultSelection(withTrade)).toBe('q:E-T1');
  });
  it('g then 1-3 jump to the three lanes; g then 4 is no lane', () => {
    expect(V.deskKeyOf('3', true)).toEqual({id: 'lane', n: 3});
    expect(V.deskKeyOf('4', true)).not.toMatchObject({id: 'lane'});
    expect([1, 2, 3].map(n => V.laneOfKey(withTrade, n).id)).toEqual(['decide', 'watch', 'done']);
    expect(V.KEY_HELP.find(([k]) => k.startsWith('g then'))).toEqual(['g then 1-3', 'jump to a section: 1 Ready - verified, 2 Being tested on paper, 3 Done today']);
  });
  // T-2578: an idea's alert, idea and evidence steps are in its Decision card's drawer, so the old "1 … 7 that step's
  // card" named cards an idea's case does not draw. Old code: {id: 'step'} for 1-7, nothing for 8 and 9, help "1 … 7".
  it('1-9 flash the case file\'s cards in the order shown; the help says so', () => {
    expect(V.deskKeyOf('1', false)).toEqual({id: 'card', n: 1});
    expect(V.deskKeyOf('9', false)).toEqual({id: 'card', n: 9});
    expect(V.deskKeyOf('0', false)).toBeNull();
    expect(V.KEY_HELP.find(([k]) => /^1 … \d$/.test(k))).toEqual(['1 … 9', "bring the case file's card in that place into view (flash): 1 is the first card shown"]);
    expect(V.KEY_HELP.some(([, v]) => /\bstep\b/.test(v))).toBe(false);
  });
  // T-2852 (live 5 Nov: the sheet listed only a generic "1 … 9"): the help names the open case's cards, one key each, in
  // the order shown; with no case open it says to select a row. Old code: no keyHelpLines, the sheet read KEY_HELP.
  it('the help sheet names the open case file\'s cards by key', () => {
    const lines = V.keyHelpLines(['Decision', 'Money needed per lot', 'Levels']);
    expect(lines.filter(([k]) => /^\d$/.test(k))).toEqual([['1', 'bring the Decision card into view (flash)'],
      ['2', 'bring the Money needed per lot card into view (flash)'], ['3', 'bring the Levels card into view (flash)']]);
    expect(lines.some(([k]) => k.startsWith('1 …'))).toBe(false);
    expect(lines.map(([k]) => k)).toContain('g then 1-3');
    expect(V.keyHelpLines(Array.from({length: 12}, (_, i) => `C${i}`)).filter(([k]) => /^\d$/.test(k))).toHaveLength(9);
    const none = V.keyHelpLines([]);
    expect(none.find(([k]) => k === '1 … 9')[1]).toMatch(/select a row first/);
  });
  it('an alert on your trade stays CRITICAL and opens that trade on Trades, never a Desk copy', () => {
    expect(withTrade.critical.map(c => c.group.latest.event_id)).toEqual(['stop-P9']);
    const hit = M.focusTarget(withTrade, 'stop-P9', () => false);
    expect(M.tradeFocusHref(hit)).toBe('/personal-trades?trade=P9');
    expect(M.tradeFocusHref(M.focusTarget(withTrade, 'E-T1', () => false))).toBeNull();
    expect(M.tradeFocusHref({row: null, group: {latest: {category: 'PERSONAL_TRADE'}}})).toBe('/personal-trades?sort=risk');
  });
  it('one link line, "n open trades ›", from the header\'s open-risk reader; nothing when none are open', () => {
    const riskDay = {open_risk: 900, legs: [{name: 'A', current_stop: 100}, {name: 'B', current_stop: 90}]};
    const html = renderToStaticMarkup(<OpenTradesLink riskDay={riskDay} />);
    expect(html).toContain('href="/personal-trades?sort=risk"');
    expect(html).toContain('2 open trades ›');
    expect(renderToStaticMarkup(<OpenTradesLink riskDay={{...riskDay, legs: [riskDay.legs[0]]}} />)).toContain('1 open trade ›');
    expect(renderToStaticMarkup(<OpenTradesLink riskDay={{open_risk: 0, legs: []}} />)).toBe('');
    expect(renderToStaticMarkup(<OpenTradesLink riskDay={null} />)).toBe('');
  });
});
