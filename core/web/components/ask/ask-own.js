// T-3808 (owner 17 Nov 2026: "tell me about target and sl" showed an SBIN card): the Ask panel's facts for a question
// about your own trades, one block per open position and live idea. Every figure is the trades service's (the Trades
// page's open row, core/trades/view_parts.py open_row, read by the ideas service's Ask facts) or the idea store's, said
// with the Trades page's own formatters (components/trades/trades-words.js); nothing is computed here. Pure: no DOM,
// no fetch. Decision support only: nothing here places, changes or approves an order.
import {exactMoney} from '@/lib/ui-core/money.js';
import {amount, changePct, DASH, keepText, price, shortContract, whenText} from '@/components/trades/trades-words';

const isNum = (v) => typeof v === 'number' && Number.isFinite(v);
const line = (label, value, detail = null) => ({label, value: value || DASH, detail});

/** The ladder in the Trades page's words: "T1 145.30 reached 09:31 · T2 168.60 · T3 191.90". */
export function ladderText(targets, now) {
  return (Array.isArray(targets) ? targets : []).filter((t) => t && isNum(t.price))
    .map((t, k) => `T${t.n || k + 1} ${price(t.price)}${t.hit_at ? ` reached ${whenText(t.hit_at, now)}` : ''}${t.planned ? ' (planned)' : ''}`)
    .join(' · ');
}

/** How far a level is from the price now: "25.00 (16.6%) away", or "passed by 5.00" when it is behind the price already
 *  (T-4254: the stop and the next target; the figures are the trades service's, served with the row). */
export function gapText(d) {
  if (!d || !isNum(d.rupees) || !isNum(d.pct)) return null;
  return d.rupees >= 0 ? `${price(d.rupees)} (${d.pct.toFixed(1)}%) away` : `passed by ${price(Math.abs(d.rupees))}`;
}

/** A protective hedge's lines (T-4256): what it protects, what it cost, what it is worth now, days to expiry; the pair's stop is
 *  a level of the protected future, said apart and never as a premium stop; no premium stop or targets. */
export function hedgeLines(h) {
  return [
    line('Protects', h.protects || 'the position it hedges', isNum(h.covered_at) ? `covers ${h.covered_side || ''} ${price(h.covered_at)}`.replace(/\s+/g, ' ') : null),
    // T-4314 (2): what was paid and what it is worth are amounts, never signed (a cost is not a plus); the change since is said apart
    ...(isNum(h.cost) ? [line('Paid', exactMoney(Math.abs(h.cost)))] : []),
    ...(isNum(h.worth_now) ? [line('Worth now', exactMoney(Math.abs(h.worth_now)),
      isNum(h.cost) ? `${amount(Math.abs(h.worth_now) - Math.abs(h.cost))} since you paid` : null)] : []),
    ...(isNum(h.days_to_expiry) ? [line('Expiry', `${h.days_to_expiry} trading days`, h.expiry || null)] : []),
    ...(isNum(h.future_stop_level) ? [line('Pair stop', price(h.future_stop_level), "a level of the future it protects, not this option's price")] : []),
  ];
}

/** One block per open position: contract, entry, now with its time, stop (and where it started when moved) with its
 *  distance from now, next target with its distance, the ladder, what the stop keeps or risks and the state word, with the
 *  source and time of the read. A protective hedge is a hedge block instead (cost, worth, expiry; no premium stop). */
export function positionBlocks(part, now) {
  if (!part || part.available === false) return [];
  const source = [part.source, part.as_of ? `read ${whenText(part.as_of, now)}` : null].filter(Boolean).join(' · ');
  return (part.rows || []).map((r, k) => {
    const n = r.now || {};
    const head = {key: `position-${r.symbol || k}`, kind: 'position', title: shortContract(r.name || r.symbol), fullName: r.name || r.symbol,
      word: r.word || null, source};
    const nowLine = line('Now', price(n.price), [n.word, n.at ? whenText(n.at, now) : null].filter(Boolean).join(' · ') || null);
    // T-4297: the open P&L first, as the Trades page shows it (rupees, and its % when served; why not, when it is not known)
    const pnl = isNum(r.pnl) || r.pnl_help ? [line('P&L', amount(r.pnl), isNum(r.pnl) ? (isNum(r.pnl_pct) ? changePct(r.pnl_pct) : null) : r.pnl_help || null)] : [];
    if (r.protection) return {...head, lines: [...pnl, line('Entry', price(r.entry)), nowLine, ...hedgeLines(r.protection)]};
    return {...head, lines: [
      ...pnl,
      line('Entry', price(r.entry)),
      nowLine,
      line('Stop', isNum(r.stop) ? price(r.stop) : 'no stop', [isNum(r.stop_first) ? `moved from ${price(r.stop_first)}` : null, gapText(r.to_stop)].filter(Boolean).join(' · ') || null),
      line('Next target', price(r.target), [gapText(r.to_target), r.plan_exit ? `exit ${r.plan_exit}` : null].filter(Boolean).join(' · ') || null),
      ...(ladderText(r.targets, now) ? [line('Targets', ladderText(r.targets, now))] : []),
      ...(r.risk?.text ? [line('At the stop', r.risk.text)] : []),
      ...(r.keep ? [line('Keep gains', keepText(r.keep))] : []),
      line('State', r.word),
    ]};
  });
}

/** One block per live idea: its entry, stop and targets as the idea store holds them. */
export function ideaBlocks(part, now) {
  if (!part || part.available === false) return [];
  return (part.rows || []).map((i, k) => ({key: `idea-${i.idea_id || k}`, kind: 'idea', title: shortContract(i.name || i.symbol),
    fullName: i.name || i.symbol, word: i.status ? String(i.status).toLowerCase() : null,
    source: [part.source, i.updated_at ? `updated ${whenText(i.updated_at, now)}` : null].filter(Boolean).join(' · '), lines: [
      line('Entry', price(i.entry)), line('Stop', price(i.stop), i.stop_note || null),
      line('Targets', (Array.isArray(i.targets) ? i.targets : []).filter(isNum).map(price).join(' · ')),
      ...(i.view ? [line('View', i.view)] : []),
    ]}));
}

/** T-3778: one block per kind of your record (the trades service's record read, as the Trades page's record card): trades,
 *  won and lost, the net after charges, and the win rate only when the kind has enough trades (else its own note). */
export function recordBlocks(part, now) {
  if (!part || part.available === false) return [];
  const source = [part.source, part.as_of ? `read ${whenText(part.as_of, now)}` : null].filter(Boolean).join(' · ');
  return (part.accounts || []).flatMap((a, i) => (a.rows || []).map((r, k) => ({
    key: `record-${i}-${k}`, kind: 'record', title: [a.account, r.words].filter(Boolean).join(' · '), fullName: r.words,
    word: r.enough ? 'enough trades' : 'too few to read a rate', source, lines: [
      line('Trades', isNum(r.trades) ? String(r.trades) : null),
      line('Won / lost', isNum(r.wins) && isNum(r.losses) ? `${r.wins} / ${r.losses}` : null),
      line('Net after charges', amount(r.net_total)),
      ...(isNum(r.avg_net) ? [line('Average per trade', amount(r.avg_net))] : []),
      ...(isNum(r.worst_loss) ? [line('Worst loss', amount(-Math.abs(r.worst_loss)))] : []),
      line('Win rate', isNum(r.win_rate) ? `${Math.round(r.win_rate * 100)}%` : (r.note || null)),
    ]})));
}

/** The whole card of a question about your own trades: its blocks, the one line of what it could not answer, and the
 *  clarifying question with its choices (each asks again about that one). */
export function ownCard(facts, now = Date.now()) {
  const items = facts?.items || {};
  const total = items.positions?.available !== false && isNum(items.positions?.pnl_total) ? items.positions.pnl_total : null;
  return {blocks: [...positionBlocks(items.positions, now), ...ideaBlocks(items.live_ideas, now), ...recordBlocks(items.record, now)],
    total: total === null ? null : {value: amount(total), count: (items.positions.rows || []).length},   // T-4297: the lead line
    notAnswered: facts?.not_answered || null,
    clarify: facts?.clarify ? {question: facts.clarify.question,
      choices: (facts.clarify.choices || []).filter((c) => c && c.symbol).map((c) => ({...c, label: shortContract(c.label || c.symbol)}))} : null};
}

export const isOwn = (facts) => facts?.subject === 'own' || facts?.subject === 'record';   // T-3778: your record is your own data too
