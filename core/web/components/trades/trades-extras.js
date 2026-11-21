// Owner 11 Nov 2026 ("Trades used to show more information"): the old Trades page's list tools and figures, over the
// trades service's one view (core/trades/view_parts.py, view_file.py, view_lines.py serve every figure): the two red
// chips Rule broken / No stop with their counts, ?sort=risk (open positions by the money at their stop), the KPI tiles
// Won / lost, Given back and Rules broken, Room today (the header's shared risk-day read, lib/room-today.ts) and the
// after-exit card's words. Pure: no DOM, fetch or clock of its own. Advisory only: nothing here blocks or orders.
import {kpiMoney, sentenceMoney} from '@/lib/ui-core/money.js';
import {roomToday} from '@/lib/room-today';
import {accountLead, sessionOf} from '@/lib/trade-totals';
import {beforeOpenLine} from '@/lib/ui-core/empty-words';
import {price as fmt} from './trades-words';
import {indexName} from '@/lib/indices';

const isNum = v => typeof v === 'number' && Number.isFinite(v);

/** The two red chips of the list: closed trades with a broken rule, positions and trades with no stop. */
export const RED_CHIPS = Object.freeze([['broken', 'Rule broken'], ['nostop', 'No stop']]);

export const isBroken = (kind, row) => (kind === 'closed' ? (row.broken || []).length > 0 : (row.broken_count || 0) > 0);
// T-3398: an expired contract (word 'expired') is settled: it has no stop to set, so it is never a No stop row
export const isNoStop = (kind, row) => (kind === 'closed' ? Boolean(row.no_stop) : row.stop == null && row.word !== 'expired');

/** T-4187 (live 19 Nov 2026: the Trades list drew 'NIFTY NOV 25150 CE' with the same 195 qty, in 220.52 and out 126.65 at
 *  the same second four times, three of them 'not known'): closed rows with different ids that are the same trade (same
 *  contract, side, quantity, entry, exit and exit time) are one row, the one with its net known first. The trades
 *  service served four rows for one close (reported); the figures are the service's and unchanged. */
export function distinctTrades(rows) {
  const key = r => [r.name, r.side, r.qty, r.entry, r.exit, r.exit_at].join('|');
  const out = new Map();
  for (const r of rows || []) {
    if (r.exit_at == null || r.exit == null) { out.set(`id:${r.id}`, r); continue; }   // no exit to compare: never merged
    const k = key(r), held = out.get(k);
    if (!held || (held.net == null && r.net != null)) out.set(k, r);
  }
  return [...out.values()];
}

/** T-4302 (live 20 Nov: 'Rule broken 35 / No stop 4' over a list with no closed trade): the closed rows a tab lists. Today
 *  lists only the figures' session; History every closed row of its range. The chips count these rows, never more. */
export function closedListed(rows, today, session) {
  return (rows || []).filter(r => !today || !session || r.day === session);
}

/** {broken, nostop}: how many rows each chip would keep. */
export function chipCounts(open, closed) {
  const n = test => open.filter(r => test('open', r)).length + closed.filter(r => test('closed', r)).length;
  return {broken: n(isBroken), nostop: n(isNoStop)};
}

/** The rows a pressed chip keeps ('all': every row). */
export function filterRows(kind, rows, filter) {
  if (filter === 'broken') return rows.filter(r => isBroken(kind, r));
  if (filter === 'nostop') return rows.filter(r => isNoStop(kind, r));
  return rows;
}

const RISK_RANK = {no_stop: 0, unknown: 1, at_risk: 2, keeps: 3};
/** ?sort=risk (the header's open-risk link): no stop first, then not known, then the most money at the stop. */
export function byRisk(rows) {
  return [...rows].sort((a, b) => ((RISK_RANK[a.risk?.state] ?? 1) - (RISK_RANK[b.risk?.state] ?? 1))
    || ((b.risk?.value ?? 0) - (a.risk?.value ?? 0)));
}

/** "Stop 92.00 · ₹4,200 to stop" / "No stop" with the tone of the money at the stop. T-3811: a figure at the stop says
 *  it is after charges (beside the keep-gains line's stop, so the two are never read as two different gains). */
export function riskLine(row) {
  const r = row.risk;
  if (!r) return null;
  const net = isNum(r.value) && (r.state === 'keeps' || r.state === 'at_risk') && !/after charges/.test(r.text || '') ? ' after charges' : '';
  return {text: `${r.text}${net}`, tone: r.state === 'at_risk' ? 'crit' : r.state === 'keeps' ? 'up' : 'act', help: r.help || null};
}

/** T-3756 (position co-pilot, first slice): the room to the stop and to the next target in the row's own words, the
 *  underlying points the delta turns it into ("about"), and what time costs per trading hour: all from the service's
 *  `copilot` block (core/trades/copilot.py), modelled figures marked. No order word: it is information. null when the block
 *  holds nothing to say (unavailable, or no stop and no target). */
export function copilotLine(row) {
  const c = row?.copilot;
  if (!c || c.state !== 'ok') return null;
  const gap = (g, word) => (g && isNum(g.premium) && g.premium > 0
    ? `${word} ${fmt(g.premium)}${isNum(g.pct) ? ` (${g.pct.toFixed(1)}%)` : ''}${isNum(g.underlying_points) ? `, about ${Math.round(g.underlying_points).toLocaleString('en-IN')} points on ${indexName(row.underlying, row.underlying) || 'the underlying'}` : ''}` : null);
  const hour = c.decay && isNum(c.decay.per_hour_rupees)
    ? `time ${c.decay.per_hour_rupees < 0 ? 'costs' : 'pays'} about ${sentenceMoney(Math.abs(c.decay.per_hour_rupees))} an hour (modelled)` : null;
  const parts = [gap(c.distance?.to_stop, 'To stop'), gap(c.distance?.to_target, 'to target'), hour, c.same_bet || null].filter(Boolean);   // T-3776: 'Same bet as your Bank NIFTY call'
  return parts.length ? {text: parts.join(' · '), tone: c.quality === 'LIVE' ? 'info' : 'act',
    help: [c.label, c.distance?.points_basis, c.decay?.basis].filter(Boolean).join(' ')} : null;
}

const EXTRA_HELP = Object.freeze({
  wonlost: 'Trades closed since Monday that made money and that lost money, after charges, from your Kite fills: the same count as the Net this week tile.',
  givenback: 'How much of today\'s best P&L (realised plus open) is gone now. Advisory: it never blocks a trade.',
  broken: 'Open positions and trades closed today with one of your own rules broken (entry window, chase, size, stop). Advisory only.',
  room: 'Today\'s loss against your own daily loss limit (System › Every setting). Amber near the limit, red past it; it only warns and never blocks a trade.',
});

// UI spec TO2/TH1 (16 Nov: "5 won · 16 lost" on the day tile, "6 won · 15 lost" on the week tile and "5 / 16" on Won /
// lost, all for the same 21 trades of one Monday): the trades service counts the day's won / lost from the tracker's
// gross realised P&L (core/trades/fills_basis.py day_summary) but the week's from each closed leg's net after charges
// (core/trades/view_parts.py tally, the rule every closed row's won / lost word uses). ONE counting rule on this page:
// net after charges, the week's tally; the window is in the label. The day tile keeps its net but drops the counts of
// the other basis until the service counts the day the same way.
export const WONLOST_LABEL = 'Won / lost · this week';
const dropDayCounts = block => (block?.today ? {...block, today: {...block.today, won: undefined, lost: undefined}} : block);
/** The totals part with the day's won / lost (the other basis) left out, every account block alike. */
export function oneCountTotals(part) {
  if (!part || part.state === 'unreadable') return part;
  return Array.isArray(part.accounts) ? {...part, accounts: part.accounts.map(dropDayCounts)} : dropDayCounts(part);
}

// UI spec TO3 (16 Nov: "Positions P&L from entry, less today's c…", "Today's M2M (before charges" cut at 1366): short
// tile labels; the full wording of lib/trade-totals stays in front of the tile's (?) text. KpiStrip's kpiLabel (X13) is
// the floor under them: a label still over layout.json text.kpiLabelMax shows its head, the whole in the tooltip.
// T-3912 (17 Nov: Account A's "Day P&L after charges +85,913" was its two carried futures pairs' P&L since entry, beside
// "Today (Kite M2M) +30,449"): the figure is the positions' P&L FROM ENTRY less today's charges (core/trades DAY_NET_V2),
// so its short label says that; today's move from the previous close is the Kite M2M tile.
// T-3811 (19 Nov): under Both a label leads with its account's letter ("A: ", lib/trade-totals accountLead); the short
// label keeps that lead, so the tile itself says whose figure it is.
const LEAD = '^((?:[A-Z]: )?)';
const SHORT_LABELS = [["Positions P&L from entry, less today's charges", 'Net P&L from entry'],
  ['Positions P&L from entry, less charges', 'Net P&L from entry'], ["Today's M2M \\(before charges\\)", 'Today (Kite M2M)'],
  ['M2M before charges', 'Kite M2M'], ['Net this week', 'Closed this week, net']]   // T-3811: what each figure covers
  .map(([long, short]) => [new RegExp(LEAD + long), short]);
/** The strip's tiles with short labels; a shortened label's full words lead its help text. */
export function shortKpiLabels(kpis) {
  return (kpis || []).map(k => {
    const hit = SHORT_LABELS.find(([rx]) => rx.test(k.label || ''));
    if (!hit) return k;
    const long = String(k.label).split(' · ')[0];
    return {...k, label: k.label.replace(hit[0], `$1${hit[1]}`), help: k.help ? `${long}. ${k.help}` : long};
  });
}

/** The KPI tiles the old Today strip had beside the totals: Won / lost, Given back, Rules broken, Room today. The four
 *  tiles are always drawn (loading until the view lands), so the strip never grows under the page as reads land (T-2604). */
export function extraKpis({totals = null, notes = null, open = [], closed = [], riskDay = null, loading = false, sessionMode = null,
  scope = 'book'} = {}) {
  // T-3419: Room today is the main book's (the risk budget); Won / lost is each account's own tile under Both. So: the
  // book shows all four; Account A alone its won / lost, given back and rules broken; Both rules broken and each
  // account's own Given back (T-3432: its own best and close, side by side, never one account's best against the
  // other's close and never summed).
  const keep = scope === 'book' ? null : scope === 'both' ? new Set(['broken']) : new Set(['wonlost', 'givenback', 'broken']);
  const tiles = allExtraKpis({totals, notes, open, closed, riskDay, loading, sessionMode}).filter(t => !keep || keep.has(t.id));
  if (scope !== 'both' || !Array.isArray(notes?.accounts)) return tiles;
  const preOpen = beforeOpenLine(sessionMode, 'today’s trades');
  return [...tiles, ...notes.accounts.map(block => givenBackTile({state: notes.state, ...block}, {loading, preOpen,
    id: `givenback-${block.account?.letter || block.account?.id}`, lead: accountLead(block.account),
    whose: block.account?.label ? `${block.account.label}. ` : ''}))];
}

/** One account's Given back tile: how much of its own best point today is gone now (T-3432). `lead` (T-3811): the
 *  account's letter first under Both, its full name first in the help. */
function givenBackTile(notes, {loading, preOpen, id = 'givenback', lead = '', whose = ''}) {
  const notesOk = notes && notes.state === 'ok';
  const known = notesOk && isNum(notes.given_back);
  // UI spec TO4 (16 Nov: "Given back · Not available"): the tile stays (T-2604) and says a value: read with no best point
  // recorded today, nothing was given back (₹0, "no best point today"); only an unread note keeps its reason
  const none = notesOk && !known && !preOpen;
  return {id, label: `${lead}Given back`, help: whose + EXTRA_HELP.givenback, ...(loading ? {value: null, loading: true} : {
    value: known && !preOpen ? kpiMoney(notes.given_back) : none ? kpiMoney(0) : null,
    change: known && !preOpen && isNum(notes.best) ? `of today's best ${sentenceMoney(notes.best)}` : none ? 'no best point today' : '',
    reason: (known && !preOpen) || none ? undefined : preOpen || notes?.reason || 'Not read yet.'})};
}

function allExtraKpis({totals, notes, open, closed, riskDay, loading, sessionMode}) {
  const tile = (id, label, extra) => ({id, label, help: EXTRA_HELP[id], ...(loading ? {value: null, loading: true} : extra)});
  const week = totals?.week || {};
  const session = sessionOf(totals);   // the session of the figures (the service's calendar; under Both too)
  const known = isNum(week.won) || isNum(week.lost);
  const broken = open.filter(r => isBroken('open', r)).length + closed.filter(r => isBroken('closed', r) && r.day === session).length;
  const room = roomToday(riskDay);
  // T-2856 (live 12 Nov 09:08: Given back 'Not available' with no reason): before today's open the figures of today wait
  // with the shared before-the-open words (the open from the shell's session answer), the same line as Holdings
  // T-3811 (live 17 Nov 08:25: "Given back: Not available" while the strip showed Mon 16 Nov's figures): the before-the-
  // open words apply only when the strip shows today; a strip of an earlier session says that session's value
  const preOpen = totals?.today?.is_today === false ? null : beforeOpenLine(sessionMode, 'today’s trades');
  return [
    tile('wonlost', WONLOST_LABEL, {value: known ? `${week.won ?? 0} / ${week.lost ?? 0}` : null,
      reason: known ? undefined : preOpen || 'Not known yet.'}),
    givenBackTile(notes, {loading, preOpen}),
    tile('broken', 'Rules broken', {value: String(broken)}),
    tile('room', 'Room today', {value: room.value, change: room.change, reason: room.reason || undefined, state: room.tone}),
  ];
}

// ── Owner 12 Nov 2026 ("make sure the user wins money"): the ONE next action of each open position, picked from the
// service's own words (the row's word, keep, chips and the trade file's time facts; core/trades/view_parts.py). Nothing
// is judged here that the service has not judged: the order only says which served fact matters first. Advisory only. ──

/** -> {key, word, text, tone, now}: `now` = it needs you now (stop hit, no stop, time exit due, all targets, expires today). */
export function nextAction(row) {
  const r = row || {};
  const time = r.file?.time || {};
  const keep = r.keep || null;
  const chip = key => (r.chips || []).find(c => c && c.key === key) || null;
  // T-3356: a hedged pair's protection leg: kept as insurance, judged by the pair's stop (never "Exit" on its own)
  // T-3398: the contract's expiry day has ended (the service's word): settled at its last price, nothing to do on it
  if (r.word === 'expired') return {key: 'expired', word: 'Expired', text: r.help || 'settled at its last price', tone: 'info', now: false};
  if (r.word === 'protection') return {key: 'hedge', word: 'Keep as protection', text: isNum(r.stop) ? `pair stop ${fmt(r.stop)}` : 'the protected leg has the stop', tone: 'info', now: false};
  if (r.word === 'stop hit') return {key: 'exit-stop', word: 'Exit now', text: 'the stop is hit', tone: 'crit', now: true};
  // T-3910: the stop was touched and the price is back past it, or the price through it is doubted: never "Exit now"
  if (r.word === 'stop touched') return {key: 'stop-touched', word: 'Stop touched', text: 'price back past it: your call', tone: 'act', now: true};
  if (r.word === 'price doubted') return {key: 'price-doubt', word: 'Price doubted', text: 'check it on Kite', tone: 'act', now: true};
  if (r.word === 'no stop') return {key: 'set-stop', word: 'Set a stop', text: 'no stop in force', tone: 'crit', now: true};
  if (time.plan_exit_applies && isNum(time.minutes_to_plan_exit) && time.minutes_to_plan_exit <= 0) {
    return {key: 'time-exit', word: 'Time exit due', text: r.plan_exit ? `your plan exit ${r.plan_exit} has passed` : 'your plan exit time has passed', tone: 'act', now: true};
  }
  if (r.word === 'targets hit') return {key: 'exit-targets', word: 'Exit', text: 'every target is hit: book the rest', tone: 'ok', now: true};
  if (chip('expiry')?.text === 'Expires today') return {key: 'expiry', word: 'Exit today', text: 'it expires today', tone: 'act', now: true};
  // T-4153: the target named is the highest one reached (the file's recorded hits), not always T1
  if (r.word === 'target hit' || keep?.word === 'book part') {
    const reached = Math.max(0, ...(r.file?.targets || []).filter(t => t && t.hit_at && !t.planned && isNum(t.n)).map(t => t.n));
    return {key: 'book', word: reached ? `Book part at T${reached}` : 'Book part', text: reached ? `T${reached} is reached` : 'a target is reached', tone: 'ok', now: true};
  }
  if (keep?.word === 'trail') return {key: 'trail', word: 'Trail stop', text: `to ${fmt(keep.stop)}`, tone: 'ok', now: true};
  if (r.word === 'stale') return {key: 'check', word: 'Check the price', text: 'the price is stale', tone: 'act', now: false};
  const plan = [isNum(r.stop) ? `stop ${fmt(r.stop)}` : '', isNum(r.target) ? `target ${fmt(r.target)}` : '', r.plan_exit ? `exit by ${r.plan_exit}` : '']
    .filter(Boolean).join(' · ');
  return {key: 'hold', word: 'Hold', text: plan || 'within your plan', tone: 'info', now: false};
}

const PLAN_WORDS = Object.freeze({
  OK: ['Within your daily limit', 'ok'], NEAR: ['Near your daily limit: no new risk', 'act'],
  OVER: ['Over your daily limit: stop for today', 'crit'], NO_LIMIT: ['No daily limit set', 'info'],
});
/** Owner 12 Nov 2026: open rows split into hedged pairs (each with its legs) and the positions on their own. */
export function openPositions(groups, rows) {
  const byId = new Map((rows || []).map(r => [String(r.id), r]));
  const inPair = new Set();
  const pairs = (groups || []).map(g => {
    const legs = (g.legs || []).map(id => byId.get(String(id))).filter(Boolean);
    legs.forEach(r => inPair.add(String(r.id)));
    return {group: g, legs};
  }).filter(p => p.legs.length);   // a filter that hides every leg hides the pair
  return {pairs, alone: (rows || []).filter(r => !inPair.has(String(r.id)))};
}

/** Today against your plan, one line: the served room state in words and how many open positions need you now.
 *  Advisory (D-006): it never blocks a trade. -> {text, tone} or null before the view lands.
 *  T-3932 (live 17 Nov: "Open 2" beside "1 of 4 open needs action now"): the count is in POSITIONS, the unit of the
 *  list's Open count: a hedged pair (`groups`, the open part's groups) is one position, and it needs you when one of
 *  its legs does. */
export function planLine({open = [], groups = [], riskDay = null} = {}) {
  const room = roomToday(riskDay);
  const [limit, tone] = PLAN_WORDS[room.state] || ['Daily limit not known', 'act'];
  const positions = openPositions(groups, open);
  const units = [...positions.alone.map(r => [r]), ...positions.pairs.map(p => p.legs)];
  const due = units.filter(legs => legs.some(r => nextAction(r).now)).length;
  const act = units.length ? (due ? `${due} of ${units.length} open need${due === 1 ? 's' : ''} action now` : `${units.length} open: hold`) : 'No open position';
  return {text: `${limit} · ${act}`, tone: tone === 'ok' && due ? 'act' : tone};
}

/** The after-exit card's words while it shows (your re-entry record on the same underlying), else null. */
export function afterExitWords(a, now) {
  if (!a || !a.show_until || !(Date.parse(a.show_until) > now)) return null;
  const title = `After your exit${a.underlying ? ` on ${a.underlying}` : ''}`;
  if (!isNum(a.reentries) || !a.reentries) return {title, record: 'No re-entry within the window in your record.', note: 'Advisory only: nothing is blocked.'};
  const net = isNum(a.net) ? `, net ${sentenceMoney(a.net, {sign: true})}` : '';
  const span = [a.window_minutes ? `within ${a.window_minutes} min` : '', a.lookback_days ? `last ${a.lookback_days} days` : ''].filter(Boolean).join(', ');
  return {title, record: `Re-entries${span ? ` (${span})` : ''}: ${a.won ?? 0} of ${a.reentries} won${net}`,
    note: 'Your own record, not advice. Advisory only: nothing is blocked.'};
}
