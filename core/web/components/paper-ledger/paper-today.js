// T-3068 (owner 6 Nov 2026: "our system is doing paper trading in real time, why am I not seeing them anywhere?"): the
// words of Backtest > Paper's "Paper trades today" card. Pure. Input: GET /api/ideas/paper-today, where every figure is
// the server's (the prices, the costs from the one cost owner, the sums); nothing is computed here. minN is the paper
// scores' minimum sample (paper-ledger min_n), the one bar an average is judged by. PAPER: every row says so and never
// reads like the owner's real position.
import {exactMoney, sentenceMoney} from '../../lib/ui-core/money.js';
import {istClock, istDate, istDateWeekday} from '../../lib/ist-format.js';
import rFormat from '../../lib/r-format.js';
import {familyName} from '../../lib/plain-words';
import {shortContract} from '../trades/trades-words.js';

export const PAPER_NOTE = 'Paper: no order placed';
export const TODAY_TITLE = 'Paper trades today';
const isNum = v => typeof v === 'number' && Number.isFinite(v);
const toneOf = v => (!isNum(v) || v === 0 ? 'none' : v > 0 ? 'gain' : 'loss');
const price = v => (isNum(v) ? exactMoney(v) : 'Not available');
const plusMoney = v => sentenceMoney(v, {sign: true});
const SIDE = {BUY: 'Buy', SELL: 'Sell'};
const PRICE_WORD = {BID: 'bid', ASK: 'ask', LAST_TRADE: 'last trade', LAST_BAR: 'last bar'};
const ENTRY_BASIS_WORD = {TAPE: 'Recorded quote tape', LANE_ASK: 'Live ask at the alert', ALERT_QUOTE: 'Alert quote', CARD: 'Signal/card price', FALLBACK: 'Fallback card price',
  CANDLE: 'Candle price', OVERNIGHT_GAP_OPEN: 'Next day’s opening price'};   // every entry basis paper_ledger.entry_fill can answer

/** Why a closed paper trade ended, in plain words. */
export function exitReason(type) {
  const t = String(type || '');
  if (t === 'STOP_HIT') return 'Stop hit';
  if (t === 'TRAILING_STOP_HIT') return 'Trailing stop hit';
  if (t === 'TIME_EXIT') return 'Time exit';
  if (t === 'EXPIRY_EXIT') return 'Expiry exit';
  if (/^TARGET(_\d+)?_HIT$/.test(t)) return 'Target hit';
  return 'Closed';
}

const clockOf = at => istClock(at) || 'time unknown';
const whenOf = (at, carried) => (carried && at ? `${istDate(at)}, ${istClock(at)}` : clockOf(at));

// T-3270 (owner 8 Nov: an open paper idea off-market read "Now: No last price" and a bare "Not available"): off-market
// the price is the last session's close, said with its date and time; a row with no price at all says why (the server
// sends null only when neither a quote nor a bar close of the engine is stored), never a bare "Not available".
export const NO_PRICE_WHY = 'price could not be read: no quote or bar close stored for it';
const NO_RESULT = 'No result: price could not be read';

// T-3390: the server says why a row has no price (price_reason) or no net (the result's reason); shown as sent.
const noPriceText = (inSession, why) => (why ? `price could not be read: ${why}` : inSession ? 'No price yet' : NO_PRICE_WHY);

/** An open row's one price label, by the session: in session "Now ₹x"; closed "Last close ₹x · Fri 13 Nov" (the price's
 *  own day, else the session's); no price: the reason. The table cell and the detail popup both read it. */
export function priceTag(p, inSession, why, session) {
  if (!p) return {label: inSession ? 'Now' : 'Last close', value: null, text: noPriceText(inSession, why)};
  const label = inSession ? 'Now' : 'Last close';
  const day = inSession ? '' : istDateWeekday(p.at || session);
  return {label, value: price(p.value), day, text: `${label} ${price(p.value)}${day ? ` · ${day}` : ''}`};
}

function nowText(p, inSession, why) {
  if (!p) return noPriceText(inSession, why);
  if (!inSession) return p.at ? `${price(p.value)} · close ${istDate(p.at)} ${istClock(p.at)}` : `${price(p.value)} · last close`;
  const base = `${price(p.value)} at ${clockOf(p.at)}`;
  return p.stale ? `${base}, old price` : base;
}

/** Rupees and R after costs, or why not: a figure before costs is always called that. */
function resultText(res) {
  if (!res) return {text: 'Not available', tone: 'none', costs: null};
  if (isNum(res.net_rupees)) {
    return {text: `${plusMoney(res.net_rupees)}${isNum(res.net_r) ? ` · ${rFormat.rText(res.net_r)}` : ''}`, tone: toneOf(res.net_rupees),
      costs: isNum(res.costs_rupees) ? `costs ${sentenceMoney(res.costs_rupees)}` : null};
  }
  const why = res.reason || (res.cost_basis === 'COSTS_UNAVAILABLE' ? 'costs unavailable' : 'costs not modelled');
  const gross = isNum(res.gross_rupees) ? plusMoney(res.gross_rupees) : isNum(res.gross_r) ? rFormat.rText(res.gross_r) : null;
  return {text: gross ? `${gross} before costs` : 'Not available', tone: toneOf(res.gross_rupees ?? res.gross_r), costs: why};
}

/** Rupees and R of a row's result in short table cells (after costs, else marked before costs). */
function cells(res) {
  if (!res) return {rupees: '—', r: '—', net: null};
  const after = isNum(res.net_rupees);
  const rupees = after ? res.net_rupees : res.gross_rupees;
  const r = after ? res.net_r : res.gross_r;
  return {rupees: isNum(rupees) ? `${plusMoney(rupees)}${after ? '' : ' before costs'}` : '—', r: isNum(r) ? rFormat.rText(r) : '—',
    net: after ? res.net_rupees : null};
}

function rowView(row, inSession, names = {}, session = null) {
  const base = {key: row.idea_id, id: row.idea_id, state: row.state, paper: PAPER_NOTE, name: row.label || row.symbol || 'Contract not recorded',
    family: String(row.family || ''), entryPrice: price(row.entry),
    type: names[row.family] || familyName(row.family), side: SIDE[row.side] || 'Side not recorded', carried: row.carried ? `Opened ${istDate(row.opened_session)}` : null,
    lot: isNum(row.lot_size) ? `1 lot of ${row.lot_size}` : isNum((row.result || row.open)?.quantity) ? `${(row.result || row.open).quantity} shares` : null,
    entry: `${price(row.entry)} at ${whenOf(row.entry_at, row.carried)}`};
  if (row.state === 'closed') {
    const res = resultText(row.result);
    // T-3893: a fill away from the level it hit shows the price filled, the level, and the server's reason
    const note = row.exit && row.result?.exit_note ? row.result.exit_note : null;
    const filled = note ? row.result.exit_price : row.exit?.price;
    return {...base, ...cells(row.result), exitPrice: row.exit ? price(filled) : '—', stop: price(row.initial_stop ?? row.stop),
      pnlEntrySource: ENTRY_BASIS_WORD[String(row.result?.fill_basis || '').toUpperCase()] || 'Not recorded',
      exitNote: note ? `Level ${price(row.exit.price)}: ${note}` : null,
      exit: row.exit ? `${price(filled)} at ${clockOf(row.exit.at)}` : 'Not available',
      reason: row.exit ? exitReason(row.exit.type) : 'Closed', result: res.text, tone: res.tone, costs: res.costs, status: 'Closed'};
  }
  const open = resultText(row.open);
  const next = isNum(row.next_target) ? price(row.next_target) : row.targets?.length ? 'All reached' : 'No target';
  const tag = priceTag(row.price, inSession, row.price_reason, session);
  // T-3959 ('Open now, not booked' -₹26,464 over nine family rows each '—'): the open row kept `net: null`, so its group
  // summed nothing; an open row now carries its running net after costs (not booked), summed per family
  return {...base, ...(row.price ? cells(row.open) : cells(null)), exitPrice: tag.text, priceLabel: tag.label, priceValue: tag.value || tag.text, priceDay: tag.day || null,
    stop: price(row.stop), next, now: nowText(row.price, inSession, row.price_reason), stale: Boolean(row.price?.stale), noPrice: !row.price,
    priceBasis: row.price ? PRICE_WORD[row.price.basis] || 'last price' : null,
    result: row.price ? open.text : NO_RESULT, tone: row.price ? open.tone : 'none', costs: row.price ? open.costs : null,
    status: `In a trade${row.targets_hit ? ` · ${row.targets_hit} target${row.targets_hit === 1 ? '' : 's'} hit` : ''}${row.stop_trailed ? ' · stop moved' : ''}`};
}

const sumText = block => `${plusMoney(block.net_rupees)}${isNum(block.net_r) ? ` · ${rFormat.rText(block.net_r)}` : ''}`;

/** The average: plainly too few until the closed trades reach the paper scores' minimum. */
export function averageText(closed, minN) {
  const n = closed?.with_r || 0;
  if (!n) return null;
  if (!isNum(minN)) return `Not judged: ${n} closed`;
  if (n < minN) return `Too few to judge (${n}/${minN})`;
  return rFormat.rText(closed.average_r);
}

/** The summary's few facts, card rule: a label and a few words each ([label, value, tone]). */
function summaryFacts(closed, open, minN) {
  const out = [];
  if (!closed?.count) out.push(['Day result', 'Nothing closed yet', 'none']);
  else if (!closed.priced) out.push(['Day result', 'Costs unavailable', 'none']);
  else out.push(['Day result, after costs', sumText(closed), toneOf(closed.net_rupees)]);
  // UI spec RP8 (16 Nov: "Open now, not booked —" on both rows): the open result only when it is priced
  if (open?.count && open.priced && isNum(open.net_rupees)) out.push(['Open now, not booked', sumText(open), toneOf(open.net_rupees)]);
  const average = averageText(closed, minN);
  if (average) out.push(['Average per closed trade', average, 'none']);
  const prices = [open?.stale_prices ? `${open.stale_prices} old` : '', open?.no_price ? `${open.no_price} missing` : ''].filter(Boolean).join(', ');
  if (prices) out.push(['Prices', prices, 'none']);
  return out;
}

/** Owner 12 Nov 2026 ("the profit section at the bottom ... a better design?"): the result first, as KPI tiles: the
 *  day net after costs (the server's sum), won / lost and the share won among the closed trades priced after costs, the
 *  best and the worst closed trade. Counting only; every rupee is the server's. */
export function resultTiles(body, closedRows) {
  const sum = body?.closed;
  const priced = closedRows.filter(r => isNum(r.net));
  const won = priced.filter(r => r.net > 0).length, lost = priced.filter(r => r.net < 0).length;
  const best = priced.reduce((a, r) => (!a || r.net > a.net ? r : a), null);
  const worst = priced.reduce((a, r) => (!a || r.net < a.net ? r : a), null);
  const foot = 'Paper · after costs';
  const tiles = [
    {key: 'net', label: 'Day net', value: sum?.count && sum.priced ? plusMoney(sum.net_rupees) : sum?.count ? 'Costs unavailable' : 'Nothing closed',
      unit: sum?.count && sum.priced && isNum(sum.net_r) ? rFormat.rText(sum.net_r) : undefined, foot, tone: toneOf(sum?.net_rupees)},
    {key: 'won', label: 'Won / lost', value: priced.length ? `${won} / ${lost}` : '—', foot: `${priced.length} closed, priced`},
    {key: 'share', label: 'Win %', value: won + lost ? `${Math.round(won / (won + lost) * 100)} %` : '—', foot: 'of closed trades'},
    {key: 'best', label: 'Best', value: best && best.net > 0 ? best.rupees : '—', foot: best && best.net > 0 ? shortContract(best.name) : 'no winner', tone: best && best.net > 0 ? 'gain' : 'none'},
    {key: 'worst', label: 'Worst', value: worst && worst.net < 0 ? worst.rupees : '—', foot: worst && worst.net < 0 ? shortContract(worst.name) : 'no loser', tone: worst && worst.net < 0 ? 'loss' : 'none'},
  ];
  return tiles;   // T-3636: what is open now has its own Watch card (openSummary), not a tile here
}

/** The trades grouped by idea type (family), each group's rows in a trade first, then closed; groups by their day net. */
export function familyGroups(rows, {open = false} = {}) {
  const by = new Map();
  for (const r of rows) {
    if (!by.has(r.family)) by.set(r.family, {key: r.family || 'none', title: r.type, rows: [], net: 0});
    const g = by.get(r.family);
    g.rows.push(r);
    if (isNum(r.net)) g.net += r.net;
  }
  // T-3636: each group's head says its trades, net and win % (closed, priced), so a folded group still reads at a glance
  return [...by.values()].map(g => {
    const priced = g.rows.filter(r => isNum(r.net));
    const won = priced.filter(r => r.net > 0).length;
    return {...g, netText: priced.length ? plusMoney(g.net) : '—', tone: toneOf(g.net),
      // an open trade has not won or lost yet: no win share on an open group
      win: priced.length && !open ? `${Math.round(won / priced.length * 100)} % won` : null,
      count: `${g.rows.length} trade${g.rows.length === 1 ? '' : 's'}`};
  }).sort((a, b) => b.net - a.net || a.title.localeCompare(b.title));
}

/** T-3636: the Open card's head: how many are open and their net, not booked (the server's sum), or null with none open. */
export function openSummary(body) {
  const open = body?.open;
  if (!open?.count) return null;
  return {count: open.count, text: open.priced ? sumText(open) : 'Not available', tone: toneOf(open.net_rupees)};
}

/**
 * The card's view. state: 'empty' (no paper trade to show) or 'rows'. Off-market or before the first idea of a new day
 * the rows are the last session's, and `heading` says which day they are.
 */
export function paperTodayView(body, {minN = null} = {}) {
  const left = (body?.closed?.count || 0) - (body?.closed?.priced || 0);
  const rows = Array.isArray(body?.rows) ? body.rows : [];
  const inSession = Boolean(body?.in_session);
  const live = inSession && Boolean(body?.is_today);
  const counts = body?.counts || {};
  // T-3406: a My strategy setup by its own name (the server's family_names), never its register id
  const names = body?.family_names && typeof body.family_names === 'object' ? body.family_names : {};
  const inTrade = rows.filter(r => r.state === 'in_trade').map(r => rowView(r, inSession, names, body?.session));
  const closed = rows.filter(r => r.state === 'closed').map(r => rowView(r, inSession, names, body?.session));
  const waiting = counts.waiting || 0, notTraded = counts.not_traded || 0;
  const date = body?.session ? istDate(body.session) : '';
  return {state: rows.length ? 'rows' : 'empty', live, paper: PAPER_NOTE,
    title: live || !date ? TODAY_TITLE : `Paper trades: last session, ${date}`,
    heading: live ? null : date ? `Last session: ${date}` : null,
    counts: `In a trade ${counts.in_trade || 0} · Closed ${counts.closed || 0}`,
    facts: summaryFacts(body?.closed, body?.open, minN),
    waiting: waiting || notTraded ? `Waiting ${waiting} · Not traded ${notTraded}` : null,
    empty: date ? `No paper trades on ${date}` : 'No paper ideas stored yet',
    basis: `1 lot each, card entry to recorded exit · costs as in the evening scores.${left > 0 ? ` ${left} closed without costs left out.` : ''} Not your trades.`,
    tiles: resultTiles(body, closed), groups: familyGroups(closed), openGroups: familyGroups(inTrade, {open: true}), open: openSummary(body),
    inTrade, closed, asOf: body?.as_of || null};
}
