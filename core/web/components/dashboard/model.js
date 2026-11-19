import {ageSeconds, ageText, timestampAge} from '@/lib/ist-format';
// T-395 Dashboard: pure read models. Every figure comes from an existing endpoint; a missing input reads
// UNAVAILABLE with its reason, never 0 and never an assumed number. No risk is computed here (T-400 is server-side).
import {istClock} from '@/lib/ist-format';
import {dayLabel, hmText, istNow} from '@/lib/market-calendar';
import {isAfterClose, isBeforeOpen} from '@/lib/session-phase';
import {OPEN_PHASES} from '@/lib/market-day';
import {fixed, moveText} from '@/lib/ui-core/money.js';
import {biasStale, trendWord} from '@/lib/ui-core/nifty-plan';
import rFormat from '@/lib/r-format.js';
import {UNAVAILABLE as UNAVAILABLE_WORDS, UNAVAILABLE_VALUE} from '@/lib/missing-words';
import {INDEX_LIST, NOT_RECORDED, everyIndex, hasPrice, indexEntry, kiteQuoteName} from '@/lib/indices';

// T-1506: the one wording of a missing figure (lib/missing-words.ts), as a value or the start of a line
export const NOT_AVAILABLE = UNAVAILABLE_VALUE;
/** A missing-figure text without its leading "Not available" word (the KPI shows the word itself). */
export const withoutUnavailable = s => { const t = String(s); return t.startsWith(NOT_AVAILABLE) ? t.slice(NOT_AVAILABLE.length).replace(/^\s*[:·]?\s*/, '') : t; };
/** True while a polled source has neither data nor an error yet. */
export const isLoading = source => Boolean(source) && !source.data && !source.error;
export const isNum = v => v !== null && v !== undefined && v !== '' && typeof v !== 'boolean' && Number.isFinite(Number(v));
const n = v => Number(v);

// ── formatting: the shared number formats (lib/ui-core/money.js, T-2507 wave 1 audit M5) ────────────────────────
/** A price (only a positive quote is a price): "23,240.80", or "—". */
export const price = (v, digits = 2) => (isNum(v) && n(v) > 0 ? fixed(n(v), digits) : '—');
export const dir = v => (!isNum(v) ? 'flat' : n(v) > 0 ? 'up' : n(v) < 0 ? 'down' : 'flat');


// ── data age (review must-fix 6): from the quote timestamp, counting up between polls (ageSeconds / ageText: lib/ist-format)
/** The newest of several timestamps (ISO strings), or null. */
export function newestStamp(stamps) {
  let best = null, bestT = -Infinity;
  for (const s of stamps || []) { const t = Date.parse(s); if (Number.isFinite(t) && t > bestT) { best = s; bestT = t; } }
  return best;
}
/**
 * The age line for a block of prices. `staleSeconds` = monitoring.quote_stale_seconds (config); unknown limit = stale.
 * Before the open / after the close the prices are a session close, labelled as such instead of "stale".
 */
export function freshness(stamp, now, staleSeconds, phase) {
  const s = ageSeconds(stamp, now);
  const reading = timestampAge(stamp, now);
  const skew = reading.title ? {title: reading.title} : {};
  const clock = stamp ? istClock(stamp, true) : '';
  if (s === null) return {stale: true, text: `as of ${UNAVAILABLE_WORDS} (no quote timestamp)`, age: null};
  // A quote stamped today after the configured indicative pre-open is newer than the prior session close.
  // Keep its own age instead of labelling it as yesterday's close until continuous trading begins.
  const quoteIst = istNow(stamp);
  const preopenEnd = phase?.times?.foPreopen?.[1];
  const indicativePreopen = phase?.id === 'PREOPEN' && quoteIst?.date === phase.date
    && isNum(preopenEnd) && quoteIst.minutes >= n(preopenEnd);
  if (indicativePreopen) {
    const limitKnown = isNum(staleSeconds) && n(staleSeconds) > 0;
    const stale = !limitKnown || s > n(staleSeconds);
    return {stale, closed: false, preopen: true,
      text: `pre-open · as of ${clock} · ${ageText(s, now)}${stale ? (limitKnown ? ` · STALE (over ${staleSeconds} s)` : ` · stale limit ${UNAVAILABLE_WORDS}`) : ''}`, age: s, ...skew};
  }
  const closeLabel = closeWording(phase);
  if (closeLabel && (isAfterClose(phase?.id) || isBeforeOpen(phase?.id))) {
    return {stale: false, closed: true, text: `as of ${clock}`, age: s, ...skew};
  }
  const limitKnown = isNum(staleSeconds) && n(staleSeconds) > 0;
  const stale = !limitKnown || s > n(staleSeconds);
  return {stale, text: `as of ${clock} · ${ageText(s, now)}${stale ? (limitKnown ? ` · STALE (over ${staleSeconds} s)` : ` · stale limit ${UNAVAILABLE_WORDS}`) : ''}`, age: s, ...skew};
}

/** "last session close · Wed 07 Oct" style wording for a closed market, '' while trading. */
export function closeWording(phase) {
  if (!phase) return '';
  const t = phase.times || {};
  if (phase.id === 'CLOSED' || phase.id === 'POSTAUCTION') {
    return `index close ${hmText(t.indexCloseKnown)} · F&O ${hmText(t.foCloseKnown)}`;
  }
  if (phase.id === 'EARLY' || phase.id === 'PREOPEN' || phase.id === 'HOLIDAY' || phase.id === 'WEEKEND') {
    const day = phase.closeOf || phase.last;
    return day ? `last session close · ${dayLabel(day)}` : 'last session close';
  }
  return '';
}

// ── indices ─────────────────────────────────────────────────────────────────────────────────────────────────────
// T-3660: every index's name and Kite quote name come from the one index list (lib/indices.js, from kite_names.py).
export const indexName = row => INDEX_LIST.find(i => i.symbol === row?.symbol)?.label || row?.name || row?.symbol || '—';   // the F&O root only
/** The heatmap catalogue's provider symbol of an index row ('NSE:NIFTY 50', 'BSE:SENSEX'); null for anything else. */
export const providerOf = symbol => { const i = indexEntry(symbol); return i ? kiteQuoteName(i) : null; };

/**
 * T-3660 (owner 16 Nov 2026): the Home "Every index" card: one row per recorded index in list order, its move today
 * (the price itself is the header strip's, one home), or NOT_RECORDED in plain words when the feed has no price for it
 * (never a 0). Pure.
 */
export function everyIndexRows(rows, {plan = null, lanes = {}, chosen = null, opensAt = null} = {}) {
  // spec row H9 (owner 16 Nov 2026: "make it earn its place"): per index the day's change, where it is against the
  // previous day's high and low and inside today's range, and the options lane's state for it; nothing else the strip
  // shows beyond the name and the last price. The page's chosen index comes first (the card draws it expanded).
  const out = everyIndex(rows || []).map(({index, row}) => {
    const lane = laneWords(lanes[index.symbol]);
    if (!hasPrice(row)) {
      return {symbol: index.symbol, label: index.label, recorded: false, value: NOT_RECORDED, tone: 'info', lane,
        against: '', range: '', sentence: `${index.label}: ${NOT_RECORDED} yet. The index feed has no price for it.`};
    }
    const pct = isNum(row.percent_change) ? n(row.percent_change) : null;
    const value = pct === null ? 'move not known' : moveText(pct);
    const against = againstYesterday(row, plan, index.symbol);
    const range = todaysRange(row.move_label ? {} : row, opensAt);   // a last-session row has no range of today yet
    return {symbol: index.symbol, label: index.label, recorded: true, value, tone: pct === null ? 'info' : pct > 0 ? 'ok' : pct < 0 ? 'crit' : 'info',
      lane, against, range, previousClose: isNum(row.previous_close) ? n(row.previous_close) : null,
      sentence: `${index.label}: ${value}${row.move_label ? ` (${row.move_label})` : ' today'}. ${against}. ${range}. ${lane}.`};
  });
  const at = out.findIndex(r => r.symbol === chosen);
  return at > 0 ? [out[at], ...out.slice(0, at), ...out.slice(at + 1)] : out;
}

/** Where the last price is against the previous session's high and low (the plan's, else the row's last session). */
export function againstYesterday(row, plan, symbol) {
  const b = plan?.backdrop?.indices?.[symbol];
  const ls = row?.last_session || {};
  const high = isNum(b?.pdh) ? n(b.pdh) : isNum(ls.high) ? n(ls.high) : null;
  const low = isNum(b?.pdl) ? n(b.pdl) : isNum(ls.low) ? n(ls.low) : null;
  const last = isNum(row?.last) ? n(row.last) : null;
  if (high === null || low === null || last === null) return "Yesterday's high and low not known";
  if (last > high) return `Above yesterday's high by ${fixed(last - high)}`;
  if (last < low) return `Below yesterday's low by ${fixed(low - last)}`;
  return `Inside yesterday's range (${fixed(low)} to ${fixed(high)})`;
}

/** Today's range and where the last price sits in it, in words. */
export function todaysRange(row, opensAt = null) {
  const high = isNum(row?.high) ? n(row.high) : null, low = isNum(row?.low) ? n(row.low) : null, last = isNum(row?.last) ? n(row.last) : null;
  // T-3799 (owner 17 Nov 2026: "Today's range 0.00 points" before the open): no high and low yet means the range starts
  // at the open (the schedule's time when the page knows it), never a range of 0
  if (high === null || low === null || high <= 0 || low <= 0 || high === low) return `Today's range starts at ${opensAt ? `the ${opensAt} open` : 'the open'}`;
  if (high < low) return "Today's range not known";
  const width = high - low;
  if (last === null) return `Today's range ${fixed(width)} points`;
  const at = Math.round(((last - low) / width) * 100);
  return `Today's range ${fixed(width)} points, now ${at >= 80 ? 'near the high' : at <= 20 ? 'near the low' : 'mid-range'} (${at}%)`;
}

/** The options lane's state for one index (laneStates below): watching, alerted or paper, in words. */
export function laneWords(state) {
  if (!state) return 'Options lane: nothing on it today';   // T-3799: plain words
  if (state.alerted) return `Options lane: alerted ${state.alerted} today`;
  if (state.paper) return `Options lane: on paper (${state.paper} today), measured before it alerts`;
  return 'Options lane: watching';
}

/** Per index symbol {watching, alerted, paper} from the monitor's queue and alerts (the lane's rows carry
 *  payload.option_lane; a paper-mode source is stamped paper_only by the ideas service). Pure. */
export function laneStates(monitor) {
  const out = {};
  const alerted = new Set((monitor?.alerts || []).filter(a => a?.idea_id).map(a => String(a.idea_id)));
  for (const item of monitor?.queue?.items || []) {
    const pay = item?.payload || {};
    if (!pay.option_lane || typeof pay.option_lane !== 'object') continue;
    const sym = String(pay.option_lane.symbol || pay.symbol || item.symbol || '').toUpperCase();
    if (!sym) continue;
    const s = out[sym] || (out[sym] = {watching: 0, alerted: 0, paper: 0});
    if (item.paper_only || pay.option_lane.mode === 'paper') s.paper += 1;
    else if (alerted.has(String(pay.idea_id || ''))) s.alerted += 1;
    else s.watching += 1;
  }
  return out;
}

// ── companies: breadth, sectors, movers ─────────────────────────────────────────────────────────────────────────
const priced = item => isNum(item?.dayChangePct) && item.quoteStatus !== 'MISSING';

export function sectorStats(items) {
  const by = new Map();
  for (const item of items || []) {
    if (!priced(item)) continue;
    const e = by.get(item.sector) || {name: item.sector, sum: 0, count: 0};
    e.sum += n(item.dayChangePct); e.count += 1; by.set(item.sector, e);
  }
  return [...by.values()].map(s => ({name: s.name, count: s.count, avg: s.sum / s.count})).sort((a, b) => b.avg - a.avg);
}

/** T-3901 (owner 17 Nov 2026: with Midcap NIFTY chosen the tile still said NIFTY 50's "36 / 14 of 50"): an index's own
 *  up / down count from its companies' live quotes (the heatmap's read), in breadthView's shape: up, down, unchanged
 *  (a move of exactly 0) and the companies with no live move yet (the rest). Pure. */
export function indexBreadth(items) {
  const live = (items || []).filter(i => priced(i) && i.quoteStatus === 'VALID').map(i => n(i.dayChangePct));
  const advances = live.filter(v => v > 0).length, declines = live.filter(v => v < 0).length;
  const unchanged = live.length - advances - declines;
  const quoted = (items || []).length;
  return {advances, declines, unchanged, quoted, rest: quoted - live.length};
}

/**
 * Movers top `limit` each side. basis 'prev' = vs previous close (the quote's change_pct). basis 'open' needs each
 * company's open, which the quote endpoint does not return: UNAVAILABLE with the reason, never a substitute.
 */
export function movers(items, basis = 'prev', limit = 6, phase = null) {
  if (basis === 'open') {
    // T-835: the company quotes now carry Kite's day open; before the open it is not today's, so it is never used then
    if (phase && !OPEN_PHASES.includes(phase.id)) {
      return {unavailable: `${NOT_AVAILABLE}: today's open is set when trading opens, so "vs open" starts then.`, rising: [], falling: []};
    }
    const withOpen = (items || []).filter(i => isNum(i.dayOpen) && n(i.dayOpen) > 0 && isNum(i.currentPrice));
    if (!withOpen.length) {
      return {unavailable: `${NOT_AVAILABLE}: no company open yet · Kite quotes failed or still loading`, rising: [], falling: []};
    }
    const rows = withOpen.map(i => ({...i, move: (n(i.currentPrice) / n(i.dayOpen) - 1) * 100}));
    return {rising: rows.filter(r => r.move > 0).sort((a, b) => b.move - a.move).slice(0, limit),
      falling: rows.filter(r => r.move < 0).sort((a, b) => a.move - b.move).slice(0, limit)};
  }
  const rows = (items || []).filter(priced).map(i => ({...i, move: n(i.dayChangePct)}));
  return {rising: rows.filter(r => r.move > 0).sort((a, b) => b.move - a.move).slice(0, limit),
    falling: rows.filter(r => r.move < 0).sort((a, b) => a.move - b.move).slice(0, limit)};
}

/** Yesterday's high and low of an index from the pre-market plan backdrop (stored closed daily candle), for the range
 *  bar's marks: {high, low, text}; the numbers are null with the plan's own reason when not held. */
export function prevDayRange(plan, symbol) {
  const b = plan?.backdrop?.indices?.[symbol];
  if (!b) return {high: null, low: null, text: `${NOT_AVAILABLE} · pre-market plan unreadable`};
  if (isNum(b.pdh) && isNum(b.pdl)) return {high: n(b.pdh), low: n(b.pdl), text: `yesterday ${price(b.pdl)}–${price(b.pdh)}`};
  return {high: null, low: null, text: `${NOT_AVAILABLE} · ${b.reasons?.pdh || b.reasons?.pdl || 'not held'}`};
}

/** UI WP-2 (spec H11, review 16 Nov: "US oil stocks report: scheduled 21:00 IST, 2026-11-18 10:30 EST"): an event's
 *  words with its IST time first and the issuer's own time (ISO day, foreign zone) left out: "21:00 · US oil stocks
 *  report". The day is the group's heading. Words only: the time is the served one. */
export function eventWords(label) {
  const s = String(label ?? '');
  const m = /:\s*scheduled (\d{1,2}:\d{2}) IST(?:,\s*\d{4}-\d{2}-\d{2}\s+\d{1,2}:\d{2}\s*[A-Z]{2,4})?/.exec(s);
  return m ? `${m[1]} · ${(s.slice(0, m.index) + s.slice(m.index + m[0].length)).trim()}` : s;
}
export const eventText = e => `${eventWords(e.label)}${(e.symbols || []).length ? ` (${e.symbols.join(', ')})` : ''}`;

/**
 * T-2507 (design 8.2 / 8.4.9): the Events card from the pre-market plan calendar (config/event_calendar.yaml): today's
 * events while today is a session, and the next session's once the market has closed (after the close, on a weekend or
 * a holiday: `nextDay`, the next session the calendar names, Monday after a weekend). `groups` = [{when, items, empty}];
 * `detail` is the empty state's reason. The next session's list is the plan's
 * `calendar.events_next` ({session, items}); until the plan serves it, the group says so (never an invented date).
 */
export function eventsView(plan, error = '', phase = null, nextDay = phase?.next || null) {
  const cal = plan?.calendar;
  if (!cal) return {detail: error || 'The pre-market calendar could not be read.', groups: []};
  const items = Array.isArray(cal.events_today) ? cal.events_today : [];
  // T-2684: each item names its source (official calendar, Kite instrument list, NSE event calendar, exchange calendar);
  // an empty day says why and names the next listed event
  const detail = items.length ? 'From the official, Kite and NSE calendars · each event names its source'
    : `${cal.events_reason || 'No events are listed for today.'} This is not a safety signal.`;
  const closedDay = ['WEEKEND', 'HOLIDAY'].includes(phase?.id);
  const groups = closedDay ? [] : [{when: 'Today', items, empty: cal.events_reason || 'No market events listed for today'}];
  if (closedDay || isAfterClose(phase?.id)) {
    const next = cal.events_next || null;
    const day = next?.session || nextDay;
    groups.push({when: day ? `Next session · ${dayLabel(day)}` : 'Next session',
      items: Array.isArray(next?.items) ? next.items : [],
      empty: next ? (next.reason || 'No market events listed for the next session') : `${NOT_AVAILABLE} · the plan lists today's events only`});
  }
  // T-3611 step 8: results dates and scheduled releases further out (scheduled time; the actual once the issuer's
  // announcement was seen), each with its day; the group shows only when the plan lists one (no empty hole)
  const upcoming = Array.isArray(cal.events_upcoming) ? cal.events_upcoming : [];
  if (upcoming.length) groups.push({when: 'Coming up', items: upcoming.map(e => ({...e, label: `${dayLabel(e.date)} · ${eventWords(e.label)}`})), empty: ''});
  return {detail, groups, nextListed: nextListedEvent(groups, cal.next_listed)};
}

/** Dashboard 14 Nov (the Next event tile said "None listed" while the Events card named Tue's expiry): the ONE next listed
 *  event both the tile and the Events card read: the first event of the shown groups (today's in session, else the
 *  next session's), else the plan's `calendar.next_listed` (the first listed event after today, named with its day).
 *  {when, text, more, later} (later: true when it is beyond the shown groups), or null when none is listed. */
export function nextListedEvent(groups, served) {
  for (const g of groups || []) if (g.items.length) return {when: g.when, text: eventText(g.items[0]), more: g.items.length - 1, later: false};
  if (served?.label && dayLabel(served.date)) return {when: dayLabel(served.date), text: eventText(served), more: 0, later: true, source: served.source || null};
  return null;
}

/** The first event to come (eventsView nextListed). null when none is listed. */
export function nextEvent(events) {
  return events?.nextListed || null;
}

/** The market trend (the regime owner's word, design 8.3 "Market trend") from the morning brief's bias, in plain words;
 *  `stale` is the shared "STALE · 3 min" words (lib/ui-core/nifty-plan.ts biasStale). */
export function marketTrend(plan, now = null, chosen = null) {
  const bias = plan?.morning_brief?.bias || null;
  if (!bias) return {value: null, reason: 'the pre-market plan has no market trend reading'};
  if (!bias.value || bias.value === 'UNAVAILABLE') return {value: null, reason: bias.reason || 'no market trend reading'};
  // T-2522: the one trend-word map; a code with no word reads "Not known" and its drawer names the code
  const word = trendWord(bias.value);
  const basis = trendBasis(bias);
  // T-4020 (live 19 Nov 2026: 'NIFTY · live' under every index chip): the ideas service reads ONE trend, on one index. Under
  // another chip the tile says whose trend it is (never reads as the chosen index's), and the chosen one is named
  const other = chosen?.symbol && chosen.symbol !== basis.index ? chosen.label || chosen.symbol : null;
  return {value: word.text, asOf: bias.as_of || null, stale: biasStale(bias, now), ...basis, indexLabel: indexEntry(basis.index)?.label || basis.index, other,
    ...(word.known ? {} : {reason: `the trend reading "${bias.value}" has no plain word yet`})};
}

/** T-4020 (owner 17 Nov 12:47: "is nifty market trend still up and valid?"): what the trend reading rests on, as the
 *  ideas service serves it on the bias (premarket_plan regime_facts / pullback_line): the index it is read on, whether
 *  it is live, when it was read, up to three facts and the words-only pull-back line. Nothing is computed here. */
export function trendBasis(bias) {
  const index = bias?.index || 'NIFTY';
  const at = bias?.as_of ? istClock(bias.as_of) : '';
  const facts = Array.isArray(bias?.facts) ? bias.facts.filter(f => typeof f === 'string' && f).slice(0, 3) : [];
  const pullback = typeof bias?.pullback?.text === 'string' ? bias.pullback.text : '';
  const read = `${indexEntry(index)?.label || index}, ${bias?.live ? 'live reading' : 'last reading'}${at ? ` at ${at}` : ''}`;
  return {index, live: Boolean(bias?.live), facts, pullback, read};
}

/** Yesterday's result in one line: the ideas' total R and how many reached Target 1 or the stop first (the plan's
 *  morning_brief.yesterday: Orchestrator session outcomes of the previous session). */
export function yesterdayLine(plan) {
  const y = plan?.morning_brief?.yesterday;
  if (!y) return {text: `${NOT_AVAILABLE} · the pre-market plan has no result for yesterday`, asOf: null};
  if (!isNum(y.total_r)) return {text: `${NOT_AVAILABLE} · ${y.reason || 'total R not held'}`, asOf: y.as_of || null};
  // T-3799 (owner 17 Nov 2026: "Ideas yesterday +4.59 R · 16 reached Target 1 · 10 hit the stop"): one plain sentence
  const counts = isNum(y.wins) && isNum(y.losses) ? `; ${y.wins} reached their first target and ${y.losses} hit their stop first` : '';
  return {text: `Yesterday's ideas made ${rFormat.rText(n(y.total_r))} in total${counts}.`, asOf: y.as_of || null};
}

/** Ideas waiting in Ideas (the monitor queue count): {count, asOf}; null until the monitor answers. The decision is
 *  the Desk's; the Dashboard only links to it. */
export function deskWaiting(monitor) {
  if (!monitor) return null;
  // Owner 6 Nov 2026 + T-2953: only a Ready - verified idea (the server's desk_action TAKE) is something to act on; the
  // rest of the queue is watch-only (type not proven), so it is counted apart and never says Act now
  const items = monitor.queue?.items || [];
  const count = items.filter(i => i?.desk_action === 'TAKE').length;
  const queued = isNum(monitor.counts?.queue) ? n(monitor.counts.queue) : items.length;
  return {count, watching: Math.max(0, queued - count), asOf: monitor.as_of || null};
}
