// T-3068 (owner 6 Nov 2026: "our system is doing paper trading in real time, why am I not seeing them anywhere?"): the
// words of Backtest > Paper's "Paper trades today" card. Pure. Input: GET /api/ideas/paper-today, where every figure is
// the server's (the prices, the costs from the one cost owner, the sums); nothing is computed here. minN is the paper
// scores' minimum sample (paper-ledger min_n), the one bar an average is judged by. PAPER: every row says so and never
// reads like the owner's real position.
import {exactMoney, sentenceMoney} from '../../lib/ui-core/money.js';
import {istClock, istDate} from '../../lib/ist-format.js';
import rFormat from '../../lib/r-format.js';
import {familyName} from '../backtesting/model.js';

export const PAPER_NOTE = 'Paper: no order placed';
export const TODAY_TITLE = 'Paper trades today';
const isNum = v => typeof v === 'number' && Number.isFinite(v);
const toneOf = v => (!isNum(v) || v === 0 ? 'none' : v > 0 ? 'gain' : 'loss');
const price = v => (isNum(v) ? exactMoney(v) : 'Not available');
const plusMoney = v => sentenceMoney(v, {sign: true});
const SIDE = {BUY: 'Buy', SELL: 'Sell'};
const PRICE_WORD = {BID: 'bid', ASK: 'ask', LAST_TRADE: 'last trade', LAST_BAR: 'last bar'};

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

function nowText(p, inSession) {
  if (!p) return inSession ? 'No price yet' : 'No last price';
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
  const why = res.cost_basis === 'COSTS_UNAVAILABLE' ? 'costs unavailable' : 'costs not modelled';
  const gross = isNum(res.gross_rupees) ? plusMoney(res.gross_rupees) : isNum(res.gross_r) ? rFormat.rText(res.gross_r) : null;
  return {text: gross ? `${gross} before costs` : 'Not available', tone: toneOf(res.gross_rupees ?? res.gross_r), costs: why};
}

function rowView(row, inSession) {
  const base = {key: row.idea_id, id: row.idea_id, state: row.state, paper: PAPER_NOTE, name: row.label || row.symbol || 'Contract not recorded',
    type: familyName(row.family), side: SIDE[row.side] || 'Side not recorded', carried: row.carried ? `Opened ${istDate(row.opened_session)}` : null,
    lot: isNum(row.lot_size) ? `1 lot of ${row.lot_size}` : null,
    entry: `${price(row.entry)} at ${whenOf(row.entry_at, row.carried)}`};
  if (row.state === 'closed') {
    const res = resultText(row.result);
    return {...base, stop: price(row.initial_stop ?? row.stop),
      exit: row.exit ? `${price(row.exit.price)} at ${clockOf(row.exit.at)}` : 'Not available',
      reason: row.exit ? exitReason(row.exit.type) : 'Closed', result: res.text, tone: res.tone, costs: res.costs, status: 'Closed'};
  }
  const open = resultText(row.open);
  const next = isNum(row.next_target) ? price(row.next_target) : row.targets?.length ? 'All reached' : 'No target';
  return {...base, stop: price(row.stop), next, now: nowText(row.price, inSession), stale: Boolean(row.price?.stale), noPrice: !row.price,
    priceBasis: row.price ? PRICE_WORD[row.price.basis] || 'last price' : null,
    result: row.price ? open.text : 'Not available', tone: row.price ? open.tone : 'none', costs: row.price ? open.costs : null,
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
  if (open?.count) out.push(open.priced ? ['Open now, not booked', sumText(open), toneOf(open.net_rupees)] : ['Open now', 'Not available', 'none']);
  const average = averageText(closed, minN);
  if (average) out.push(['Average per closed trade', average, 'none']);
  const prices = [open?.stale_prices ? `${open.stale_prices} old` : '', open?.no_price ? `${open.no_price} missing` : ''].filter(Boolean).join(', ');
  if (prices) out.push(['Prices', prices, 'none']);
  return out;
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
  const inTrade = rows.filter(r => r.state === 'in_trade').map(r => rowView(r, inSession));
  const closed = rows.filter(r => r.state === 'closed').map(r => rowView(r, inSession));
  const waiting = counts.waiting || 0, notTraded = counts.not_traded || 0;
  const date = body?.session ? istDate(body.session) : '';
  return {state: rows.length ? 'rows' : 'empty', live, paper: PAPER_NOTE,
    title: live || !date ? TODAY_TITLE : `Paper trades: last session, ${date}`,
    heading: live ? null : date ? `Last session: ${date}` : null,
    counts: `In a trade ${counts.in_trade || 0} · Closed ${counts.closed || 0}`,
    facts: summaryFacts(body?.closed, body?.open, minN),
    waiting: waiting || notTraded ? `Waiting ${waiting} · Not traded ${notTraded}` : null,
    empty: date ? `No paper trades on ${date}` : 'No paper ideas stored yet',
    basis: `One lot each, at the card's entry and the recorded exit. Costs come from the same charges as the evening's scores, which may differ a little because they use recorded quotes.${left > 0 ? ` ${left} closed without costs ${left === 1 ? 'is' : 'are'} left out of the day result.` : ''} These are not your trades and never appear on Trades.`,
    inTrade, closed, asOf: body?.as_of || null};
}
