// T-1594 (owner 24 Oct 2026): Research › Day review, the pure view model (unit-tested in tests/t1594-day-review.test.js).
// Input: the GET /api/ideas/day-review body. Every figure, state and outcome comes from the decisions service;
// this only orders, groups and words them. Unknown stays unknown (never 0); PAPER figures keep their label.
import {kpiMoney, sentenceMoney, NO_VALUE} from '../../lib/ui-core/money.js';
import {istClock, istDateWeekday, istDateTime} from '../../lib/ist-format.js';
import {plainText} from '../../lib/plain-words';
import rFormat from '../../lib/r-format.js';
import {familyName} from './model';
import {nearbyText} from '../../lib/idea-match-words';

const list = v => (Array.isArray(v) ? v : []);
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const at = v => { const t = Date.parse(v || ''); return Number.isFinite(t) ? t : null; };

/**
 * Where the session stands at `now` (epoch ms): 'open' from the close until the next session's 09:00, then 'history';
 * 'not_yet' before the close; 'unknown' without a period. The service sends the period; the page's own clock decides,
 * so a page left open overnight moves to history at 09:00 without a reload.
 */
export function periodState(body, now) {
  const opens = at(body?.period?.opens_at), closes = at(body?.period?.closes_at);
  if (opens === null || !Number.isFinite(now)) return body?.period_state ? String(body.period_state).toLowerCase() : 'unknown';
  if (now < opens) return 'not_yet';
  return closes === null || now < closes ? 'open' : 'history';
}

export function periodLine(body, state) {
  const day = istDateWeekday(`${body?.session}T12:00:00+05:30`);
  const closes = body?.period?.closes_at;
  if (state === 'open') return {chip: 'OPEN FOR REVIEW', tone: 'act', text: `${day} · open for review until ${istClock(closes)} on ${istDateWeekday(closes)}`};
  if (state === 'history') return {chip: 'HISTORY', tone: 'info', text: `${day} · in history since ${istDateTime(closes)}; your marks can still be changed`};
  if (state === 'not_yet') return {chip: 'IN SESSION', tone: 'info', text: `${day} · the session has not closed yet`};
  return {chip: 'REVIEW', tone: 'info', text: day};
}

const GROUP_ORDER = ['target', 'stop', 'other_exit', 'open', 'not_triggered'];

/**
 * The cards grouped by outcome. Urgency: groups that still have cards you have not reviewed come first (in outcome
 * order), and inside a group the ones you have not reviewed come first, then by time.
 */
export function groupCards(body) {
  const names = body?.groups || {};
  const groups = GROUP_ORDER.map(id => {
    const cards = list(body?.cards).filter(c => c?.outcome?.group === id)
      .sort((a, b) => (Boolean(a.feedback) - Boolean(b.feedback)) || String(a.time || '').localeCompare(String(b.time || '')) || String(a.idea_id).localeCompare(String(b.idea_id)));
    return {id, title: names[id] || id, cards, open: cards.filter(c => !c.feedback).length};
  }).filter(g => g.cards.length);
  return groups.sort((a, b) => (Boolean(b.open) - Boolean(a.open)) || GROUP_ORDER.indexOf(a.id) - GROUP_ORDER.indexOf(b.id));
}

const STATE_TONE = {approved: 'ok', skipped: 'info', pending: 'act', expired: 'act', held: 'crit', take_with_care: 'act', watch_only: 'info'};
const BASIS = {ALERT_QUOTE: 'live ask when shown', TAPE: 'recorded quote', FALLBACK: "card's entry + slippage", CANDLE: 'candle price', CARD: "card's entry", LANE_ASK: "live ask of the lane alert"};
const BAR_SOURCE = {
  KITE: 'Kite exchange history',
  KITE_RESAMPLED_1M: 'Kite 1-minute archive, resampled',
  KITE_EVENING_CACHE: 'Kite evening 15-minute cache',
  RECORDED_LIVE: "MarketMind's own recording from a live session · not Kite exchange history",
  MISSING: 'No bars are available for this session',
};

/** One card's row: what it was, what happened, in words. */
export function cardRow(c) {
  const o = c?.outcome || {};
  const net = num(o.net_rupees_1_lot);
  const result = o.group === 'not_triggered' ? 'no trade to price'
    : net === null ? (o.group === 'open' ? 'still open: no result yet' : 'no rupee result (not priced)')
      : `${sentenceMoney(net, {sign: true})} per lot after costs`;
  const when = istClock(c?.time);
  return {
    id: c.idea_id, title: c.contract || c.symbol || c.idea_id, direction: c.direction, family: familyName(c.family),
    when: when || 'time not stored', state: c.state_words, stateTone: STATE_TONE[c.state] || 'info',
    outcome: o.words || '', result, netTone: net === null ? '' : net < 0 ? 'crit' : net > 0 ? 'ok' : '',
    reviewed: Boolean(c.feedback), verdict: c.feedback?.verdict || null, tags: list(c.feedback?.tags), note: c.feedback?.note || '',
  };
}

const price = v => (num(v) === null ? NO_VALUE : Number(v).toFixed(2));
const r = v => (num(v) === null ? 'not measured' : rFormat.rText(v));   // T-2155: the one R text

/** The drawer's facts, in words. */
export function cardDetail(c, barSources = null) {
  const o = c?.outcome || {};
  const pts = v => (num(v) === null ? '' : ` (${v > 0 ? '+' : ''}${Number(v).toFixed(2)} pts)`);
  const source = BAR_SOURCE[c?.bar_source || barSources?.symbols?.[c?.symbol]?.source];
  return {
    facts: [
      ['Contract', `${c.contract || c.symbol} · ${c.direction}`],
      ['Idea type', familyName(c.family)],
      ['Time (IST)', istDateTime(c.time) || 'not stored'],
      ['In Ideas', c.state_words],
      // owner 19 Nov 2026: a paper only family's card says its measured record and what promotion takes (served words)
      ...(c.paper_only ? [['Paper only record', c.paper_only.record], ['To be promoted', c.paper_only.promote]] : []),
      ['Card levels', `entry ${price(c.levels?.entry)} · stop ${price(c.levels?.stop)} · targets ${list(c.levels?.targets).map(price).join(' / ') || NO_VALUE}`],
      ...(source ? [['Session price data', source]] : []),
    ],
    outcome: [
      ['What happened', o.words || NO_VALUE],
      ['Target 1 reached', o.target_reached ? 'yes' : 'no'],
      ['Stop reached', o.stop_reached ? 'yes' : 'no'],
      ['Paper entry', o.entry === null || o.entry === undefined ? NO_VALUE : `${price(o.entry)} (${BASIS[o.entry_basis] || plainText(o.entry_basis || '') || 'basis not stored'})`],
      ['Paper exit', o.exit === null || o.exit === undefined ? NO_VALUE : `${price(o.exit)} (${BASIS[o.exit_basis] || plainText(o.exit_basis || '') || 'basis not stored'})`],
      ['Best move for you', `${r(o.max_favourable_r)}${pts(o.max_favourable_points)}`],
      ['Worst move against you', `${r(o.max_adverse_r)}${pts(o.max_adverse_points)}`],
      ['Net per lot after costs', num(o.net_rupees_1_lot) === null ? 'not priced' : sentenceMoney(o.net_rupees_1_lot, {sign: true})],
      ['Costs per lot', num(o.costs_rupees_1_lot) === null ? 'not priced' : sentenceMoney(o.costs_rupees_1_lot)],
      ['Figures from', o.basis_words || NO_VALUE],
    ],
    gates: list(c.gates).map(g => {
      const words = String(g.words || '');
      const head = g.verdict && !words.startsWith(String(g.verdict)) ? `${g.verdict}: ` : '';
      return [g.name, plainText(`${head}${words}`), g.code || ''];
    }),
    own: !c.own_trade ? 'no trade of yours is linked to this idea'
      : nearbyText(c.own_trade.match) || c.own_trade.words,   // T-3460: a nearby strike says so, never "this trade"
  };
}

const STALE_AFTER_S = 36 * 3600;

/** The KPI strip: to review, worked, did not work, right to skip, paper net, window. Counts from the cards shown. */
export function reviewKpis(body, state, {loading = false, error = ''} = {}) {
  const help = 'Your marks on this session\'s cards; PAPER outcomes from the decisions service.';
  if (!body || body.status !== 'OK') {
    const reason = error || body?.reason || (loading ? undefined : 'the day review did not answer');
    return ['review', 'worked', 'failed', 'skip', 'net'].map(id => ({id, label: {review: 'To review', worked: 'Worked', failed: 'Did not work', skip: 'Right to skip', net: 'Paper net'}[id],
      value: null, loading: loading && !error, reason, help, source: 'day-review'}));
  }
  const cards = list(body.cards);
  const count = v => cards.filter(c => c.feedback?.verdict === v).length;
  const open = cards.filter(c => !c.feedback).length;
  const net = num(body.counts?.paper_net_rupees_1_lot);   // the service sums the priced cards
  const priced = num(body.counts?.paper_priced) ?? 0;
  const base = {asOf: body.as_of, staleAfterS: STALE_AFTER_S};
  return [
    {id: 'review', label: 'To review', value: String(open), unit: `of ${cards.length}`, change: state === 'history' ? 'in history' : state === 'open' ? 'open until 09:00' : '',
      state: open && state === 'open' ? 'act' : 'info', ...base, help: 'Cards you have not marked yet.', source: 'day-review cards[].feedback'},
    {id: 'worked', label: 'Worked', value: String(count('worked')), state: 'info', ...base, help, source: 'feedback.verdict = worked'},
    {id: 'failed', label: 'Did not work', value: String(count('did_not_work')), state: 'info', ...base, help, source: 'feedback.verdict = did_not_work'},
    {id: 'skip', label: 'Right to skip', value: String(count('right_to_skip')), state: 'info', ...base, help, source: 'feedback.verdict = right_to_skip'},
    {id: 'net', label: 'Paper net', value: net === null ? null : kpiMoney(net, {sign: true}), reason: net === null ? 'no priced paper outcome yet' : undefined,
      change: `${priced} priced · 1 lot each`, changeValue: net ?? undefined, changeKind: 'money', state: 'info', ...base,
      help: `PAPER / SIMULATED: the sum of 1 lot per card, net after costs. ${body.outcome_basis || ''}`.trim(), source: 'cards[].outcome.net_rupees_1_lot'},
  ];
}

/** Per family: how you marked this session's cards (counts only). */
export function familyMarks(body) {
  const out = new Map();
  for (const c of list(body?.cards)) {
    const name = familyName(c.family);
    const row = out.get(name) || {name, cards: 0, worked: 0, did_not_work: 0, right_to_skip: 0};
    row.cards += 1;
    if (c.feedback?.verdict in row) row[c.feedback.verdict] += 1;
    out.set(name, row);
  }
  return [...out.values()].sort((a, b) => b.cards - a.cards || a.name.localeCompare(b.name));
}

/**
 * T-2447 / T-2491 (owner 30 Oct: numbers first, nothing twice): the day at a glance: the cards by outcome in the
 * service's own group words and order (a stacked bar), and the best and the worst card by net per lot. The paper net and
 * the cards you have not marked are the KPI strip's (never repeated here). PAPER / SIMULATED, every figure from the
 * service; no new rule.
 */
export function dayStory(body) {
  if (!body || body.status !== 'OK') return null;
  const cards = list(body.cards);
  if (!cards.length) return {headline: 'No cards were shown on this session.', total: 0, segments: [], best: null, worst: null};
  const word = id => String(body.groups?.[id] || id.replace(/_/g, ' '));
  const segments = GROUP_ORDER.map(id => ({id, label: word(id), count: cards.filter(c => c?.outcome?.group === id).length})).filter(s => s.count);
  const lower = w => w[0].toLowerCase() + w.slice(1);
  const headline = `${cards.length} ${cards.length === 1 ? 'card' : 'cards'}: ${segments.map(s => `${s.count} ${lower(s.label)}`).join(', ') || 'no outcome yet'}.`;
  const priced = cards.filter(c => num(c?.outcome?.net_rupees_1_lot) !== null)
    .sort((a, b) => b.outcome.net_rupees_1_lot - a.outcome.net_rupees_1_lot);
  const pick = c => {
    const v = c.outcome.net_rupees_1_lot;
    return {id: c.idea_id, name: c.contract || c.symbol || c.idea_id, family: familyName(c.family), text: sentenceMoney(v, {sign: true}),
      tone: v > 0 ? 'gain' : v < 0 ? 'loss' : 'none'};
  };
  return {headline, total: cards.length, segments, best: priced.length ? pick(priced[0]) : null,
    worst: priced.length > 1 ? pick(priced.at(-1)) : null};
}
