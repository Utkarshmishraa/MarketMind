// T-3266 (owner 8 Nov 2026, Desk rebuild): the Desk page's own small view model over the ONE prepared read
// GET /api/ideas/desk/view (core/ideas/desk_view.py builds every row: label, numbers, one status word, the band). This
// file only groups the served rows into the three sections, says when a part could not be read, and works out ages.
// It never imports the shared desk brain (lib/desk-logic). Pure: no DOM, fetch, storage or clock of its own.
import {coarseDuration} from '@/lib/ui-core/age.js';
import {alertChartHref} from '@/lib/alert-chart-link';
import {settingLine} from './take-summary';
import {istDateWeekday} from '@/lib/ist-format';
import {INDEX_LIST, indexRoot} from '@/lib/indices';

export const DESK_VIEW_PATH = '/api/ideas/desk/view';
/** An approved idea's bookkeeping link: "I took this" (enter) or Skip (the write proxy carries the POST). */
export const LINK_PATH = (linkId, action) => `/api/ideas/links/${encodeURIComponent(linkId)}/${action}?mode=live`;
export const DESK_VIEW_KEY = Object.freeze(['desk-view']);
/** the safety poll while the event stream is down (the stream's desk_view_changed re-reads it at once when it is up) */
export const DESK_VIEW_POLL_MS = 15_000;

// the three bands, ranked; info starts folded (owner 8 Nov: act-now / watch / info)
export const BANDS = Object.freeze([
  {id: 'act', title: 'Act now', open: true},
  {id: 'watch', title: 'Watch', open: true},
  {id: 'info', title: 'Info', open: false},
]);
const PART_WORDS = Object.freeze({ideas: 'Ideas', alerts: 'Alerts', index: 'Index prices',
  watch: 'Watch list', replay: 'This replay', review: 'This session', lane: 'The lane check'});

/** The KPI line as served (numbers only): "Ready 2 · Alerts today 51 · ...". A viewer's stripped read has no owner figures. */
export function kpiLine(body) {
  return (Array.isArray(body?.kpis) ? body.kpis : []).filter(k => k && k.label).map(k => ({key: k.key, text: `${k.label} ${k.value}`}));
}

// the tone of a status word (presentation only; the word itself comes from the server)
const TONES = Object.freeze({'Ready': 'act', 'New': 'act', 'Stale': 'warn', 'Thin': 'warn', 'Blocked': 'warn'});

export const toneOf = status => TONES[status] || 'info';

/** The served rows in their three bands (server order kept). A body without rows gives three empty bands. Owner 10 and
 *  12 Nov 2026: the Desk shows ideas still to take; a position you hold lives on Trades (the server sends none). */
export function deskSections(body) {
  const rows = (Array.isArray(body?.rows) ? body.rows : []).filter(Boolean);
  return BANDS.map(b => ({...b, rows: rows.filter(r => r.band === b.id)}));
}

/** T-3637 (owner 15 Nov 2026: off-market Ideas was one small card and an empty page): with the market closed and nothing
 *  to act on or watch, the list is what is set up for the next open (every live row, open) and the last session's ideas
 *  with their outcomes (the server's review of the session in hand, `?review=today`), labelled 'Last session'. Its keys
 *  are kept apart from the live rows'. In session, or with a row to act on or watch, the bands stay as they are. */
export function offMarketSections(sections, review, closed) {
  const live = sections || [];
  if (!closed || live.some(s => (s.id === 'act' || s.id === 'watch') && s.rows.length)) return live;
  const last = (Array.isArray(review?.rows) ? review.rows : []).filter(r => r && r.kind !== 'level' && r.kind !== 'pick')
    .map(r => ({...r, key: `last:${r.key}`}));
  const day = review?.session ? istDateWeekday(review.session) : '';
  return [{id: 'next', title: 'Set for the next open', open: true, rows: live.flatMap(s => s.rows)},
    {id: 'last', title: `Last session${day ? ` · ${day}` : ''}`, open: true, rows: last}];
}

// the levels the "Take this?" summary already shows (./take-summary.js): drawn once
const TAKE_LEVELS = new Set(['entry', 'stop', 't1']);

/** Owner 12 Nov 2026 (T-3402): the selected row's case as served (core/ideas/desk_view_case.py): why it fired (an
 *  idea) or what fires it (a level, a pick), the levels to watch and its Charts link. `take`: the idea's Take this?
 *  summary is drawn above, so its entry, stop and T1 are not repeated, and its case head carries the chart. Null for a
 *  row the server sent no case. */
export function caseView(row, {take = false} = {}) {
  const c = row?.case && typeof row.case === 'object' ? row.case : null;
  if (!c) return null;
  const why = (Array.isArray(c.why) ? c.why : []).filter(w => typeof w === 'string' && w);
  const levels = (Array.isArray(c.levels) ? c.levels : []).filter(l => l && l.name && l.value && !(take && TAKE_LEVELS.has(l.key)));
  const chart = c.chart && typeof c.chart === 'object' && c.chart.symbol ? c.chart : null;
  // an idea opens at its alert time with its levels; a level or a pick (no time) opens its symbol (parseChartLink)
  const plainHref = s => `/charts?${new URLSearchParams({symbol: String(s)}).toString()}`;
  const href = take || !chart ? null : (chart.at ? alertChartHref({...chart, what: 'alert'}) : null) || plainHref(chart.symbol);
  // T-3612: a Strategy idea's case is what could go wrong (its shape's risk, an event before expiry, fills)
  const whyTitle = row.kind === 'idea' ? 'Why it fired' : row.kind === 'strategy' ? 'What could go wrong' : 'What fires it';
  return {whyTitle, why, levels, chartHref: href};
}

/** The row the case column opens with until you pick one (the old Desk's default selection): the first Act now idea,
 *  else the first Watch row; null on an empty Desk (the case column then says "Select a row"). */
export function defaultRow(sections) {
  const band = id => (sections || []).find(s => s.id === id)?.rows || [];
  return band('act')[0] || band('watch')[0] || band('last')[0] || null;   // T-3637: off-market, the last session's first idea
}

/** One line per part the server could not build: "Your positions could not be read: <reason>". A part a viewer may not
 * see (stripped to null) says nothing. */
export function partLines(body) {
  const parts = body?.parts && typeof body.parts === 'object' ? body.parts : {};
  return Object.entries(parts).filter(([, p]) => p && p.state === 'error')
    .map(([name, p]) => ({key: name, text: `${PART_WORDS[name] || 'Part'} could not be read: ${p.reason || 'no reason given'}`}));
}

/** "1 min", "4 min", "2 h", "3 d" since `at` (ISO), the app's one coarse age (lib/ui-core/age.js); null when unknown. */
export function ageText(at, now) {
  const t = Date.parse(at || '');
  return Number.isFinite(t) && Number.isFinite(now) ? coarseDuration((now - t) / 1000) : null;
}

/** Owner 12 Nov 2026: the scanner's ONE compact line as served ("Next up: X CE 2.1% from level · Y PE at level"),
 *  with the scanner's own count of scanned names and the age of the close it scanned; null before the first scan. The
 *  scanner never alerts: a display line only. */
export function scannerLine(body, now) {
  const s = body?.scanner;
  if (!s || typeof s.text !== 'string' || !s.text) return null;
  const age = ageText(s.at, now);
  const count = Number.isFinite(Number(s.scanned)) ? `${Number(s.scanned)} scanned` : null;
  const tail = [count, age ? `${age} ago` : null].filter(Boolean).join(', ');
  return tail ? `${s.text} · ${tail}` : s.text;
}

/** The row's numbers as one line ("Entry 120.50 · Stop 101.25 · T1 140.00"), its age last. */
export function numbersLine(row, now) {
  const parts = (Array.isArray(row?.numbers) ? row.numbers : []).map(n => `${n.name} ${n.value}`);
  const age = ageText(row?.at, now);
  return [...parts, ...(age ? [age] : [])].join(' · ');
}

/** The row a ?focus= request (the shell's alert button) opens: a row whose key names it, else the first act-now row. */
export function focusRow(body, focus) {
  if (!focus) return null;
  const rows = Array.isArray(body?.rows) ? body.rows : [];
  const id = String(focus);
  return rows.find(r => String(r.key).endsWith(`:${id}`)) || (id === 'latest' ? rows.find(r => r.band === 'act') || null : null);
}

// ── T-3293 (owner 10 Nov 2026): the Desk of another day. Research › Test a day links /ideas?testRun=<id>, the
// Dashboard and the alert rail ?review=today|alerts|<YYYY-MM-DD>; the one prepared read answers that day (the server's
// ideas/desk_view_days.py), labelled, with a link back to live Ideas. ──
const RUN_ID = /^[A-Za-z0-9_.:-]{1,80}$/;
const REVIEW = /^(today|alerts|\d{4}-\d{2}-\d{2})$/;

/** The Desk's day from the page address: {kind: 'live'} | {kind: 'replay', run} | {kind: 'review', day}. */
export function deskMode(search) {
  const q = new URLSearchParams(typeof search === 'string' ? search : '');
  const run = q.get('testRun');
  if (run && RUN_ID.test(run)) return {kind: 'replay', run};
  const day = q.get('review');
  if (day && REVIEW.test(day)) return {kind: 'review', day};
  return {kind: 'live'};
}

/** The read's path and cache key of a mode (live Ideas keeps its own key and the push re-read). */
export function deskRead(mode) {
  if (mode?.kind === 'replay') return {path: `${DESK_VIEW_PATH}?testRun=${encodeURIComponent(mode.run)}`, key: [...DESK_VIEW_KEY, 'run', mode.run], pollMs: 0};
  if (mode?.kind === 'review') return {path: `${DESK_VIEW_PATH}?review=${encodeURIComponent(mode.day)}`, key: [...DESK_VIEW_KEY, 'review', mode.day], pollMs: 60_000};
  return {path: DESK_VIEW_PATH, key: DESK_VIEW_KEY, pollMs: DESK_VIEW_POLL_MS};
}

/** The banner of another day's Desk ("Replay of 2026-11-06 · SIMULATED", back to live Ideas); null on the live one. */
export function dayBanner(body, mode) {
  if (!mode || mode.kind === 'live') return null;
  const fallback = mode.kind === 'replay' ? 'Replay · SIMULATED' : 'Session review';
  return {text: body?.label || fallback, href: body?.live_href || '/ideas', link: 'Back to live Ideas',
    simulated: mode.kind === 'replay'};
}

/** T-3293 (the old TEST time slider): the minutes of a replayed day that change what the Desk showed (each row's time),
 *  oldest first. */
export function replaySteps(body) {
  const ts = (Array.isArray(body?.rows) ? body.rows : []).map(r => Date.parse(r?.at || '')).filter(Number.isFinite);
  return [...new Set(ts.map(t => Math.floor(t / 60_000) * 60_000))].sort((a, b) => a - b);
}

/** The replayed day as the Desk stood at `at` (ms): the rows that had happened by then; a row with no time (a level,
 *  the watch list) stands all day. `at` null = the whole day. */
export function rowsAt(body, at) {
  if (!body || !Number.isFinite(at)) return body;
  return {...body, rows: (body.rows || []).filter(r => !r?.at || !(Date.parse(r.at) >= at + 60_000))};
}

/** The row's chips as served (asset, expiry, My strategy, not-actionable), the status word apart. */
export const rowChips = row => (Array.isArray(row?.chips) ? row.chips.filter(c => c && c.text) : []);
/** The row's short lines as served (risk and Ready since, backtest advice, paper, alert vs now, levels age, own lines). */
export const rowLines = row => (Array.isArray(row?.lines) ? row.lines.filter(l => typeof l === 'string' && l) : []);

/** T-3611 step 5: a sent alert's news context as served (desk_view.news_row): its words, tone, the note that news is a
 *  warning and never a change to the setup, its evidence links (http(s) only) and later news lines; null without one. */
export function newsView(row) {
  const n = row?.news && typeof row.news === 'object' ? row.news : null;
  if (!n || typeof n.text !== 'string' || !n.text) return null;
  const links = (Array.isArray(n.links) ? n.links : []).filter(l => l && typeof l.url === 'string' && /^https?:\/\//.test(l.url))
    .map(l => ({title: String(l.title || 'Report'), url: l.url, official: Boolean(l.official)}));
  const later = (Array.isArray(n.later) ? n.later : []).filter(x => typeof x === 'string' && x);
  return {text: n.text, tone: n.tone || 'mute', note: String(n.note || ''), links, later};
}

/** How many idea rows are the owner's own setups (the My strategy filter's count). */
export const myStrategyCount = sections => (sections || []).reduce((n, s) => n + s.rows.filter(r => r.my_strategy).length, 0);
/** The sections with only the owner's own setups (the filter on); the bands stay, each with its own count. */
export const onlyMine = sections => (sections || []).map(s => ({...s, rows: s.rows.filter(r => r.my_strategy)}));

/** How many rows of a band arrived since the viewer's last look ("2 new"); '' when none or no earlier look known. */
export function newSince(rows, since) {
  if (!Number.isFinite(since)) return '';
  const n = (rows || []).filter(r => Date.parse(r?.at || '') > since).length;
  return n ? `${n} new` : '';
}

/** The tab title's count: the act-now rows that need you (a new alert). */
export const needsYouCount = body => (Array.isArray(body?.rows) ? body.rows : [])
  .filter(r => r && r.band === 'act' && r.status === 'New').length;

/** Every string the page draws from one body (the screen-words test: no ticket numbers or internal codes). */
export function screenStrings(body, now) {
  const out = [...partLines(body).map(p => p.text), ...BANDS.map(b => b.title), ...kpiLine(body).map(k => k.text)];
  if (body?.label) out.push(body.label);
  const next = scannerLine(body, now);
  if (next) out.push(next);
  for (const r of Array.isArray(body?.rows) ? body.rows : []) {
    out.push(r.label, r.status, r.why || '', numbersLine(r, now), ...rowChips(r).map(c => c.text), ...rowLines(r), settingLine(r));
    const c = caseView(r);
    if (c) out.push(c.whyTitle, ...c.why, ...c.levels.flatMap(l => [l.name, l.value, l.sub || '']));
    const n = newsView(r);
    if (n) out.push(n.text, n.note, ...n.links.map(l => l.title), ...n.later);
  }
  if (body?.day?.text) out.push(body.day.text);
  return out.filter(Boolean);
}

/** Owner 13 Nov 2026 (Desk segment buttons, two rows): which instrument a row is ('index' | 'stock_option' | 'stock';
 *  null = a row with no instrument of its own: shown only under All) and which side ('buy' | 'sell' | null), from the
 *  row's served group and its label's first word ("Buy RADICO NOV 4650 CE"). Pure. */
// T-3612: a Strategy idea (group strategy) is a multi-leg index option setup: under Index options
const INSTRUMENT_OF = {index_option: 'index', index_level: 'index', strategy: 'index', stock_option: 'stock_option', stock: 'stock'};
export const INSTRUMENTS = Object.freeze([['all', 'All'], ['index', 'Index options'], ['stock_option', 'Stock options'], ['stock', 'Stocks']]);
export const SIDES = Object.freeze([['all', 'All'], ['buy', 'Buy'], ['sell', 'Sell']]);
export const rowInstrument = row => INSTRUMENT_OF[row?.group] || null;
export function rowSide(row) {
  const w = String(row?.label || '').trim().split(/\s+/)[0].toLowerCase();
  return w === 'buy' ? 'buy' : w === 'sell' ? 'sell' : null;
}
/** T-3660 (owner 16 Nov 2026): the index filter under Index options: All and every recorded index (lib/indices.js). */
export const INDEX_CHOICES = Object.freeze([['all', 'All'], ...INDEX_LIST.map(i => [i.symbol, i.label])]);
/** The index an index row is about (its label's first symbol word: "NIFTY", "Buy SENSEX 20 NOV 81000 CE"); else null. */
export function rowIndex(row) {
  if (rowInstrument(row) !== 'index') return null;
  const words = String(row?.label || '').trim().split(/\s+/);
  return indexRoot(/^(buy|sell)$/i.test(words[0] || '') ? words[1] : words[0]);
}
const keep = (row, inst, side, idx = 'all') => (inst === 'all' || rowInstrument(row) === inst) && (side === 'all' || rowSide(row) === side)
  && (idx === 'all' || rowIndex(row) === idx);
/** The sections with only the chosen instrument, side and (under Index options) index; the bands stay, each with its count. */
export const segmentSections = (sections, inst = 'all', side = 'all', idx = 'all') => (sections || [])
  .map(s => ({...s, rows: s.rows.filter(r => keep(r, inst, side, inst === 'index' ? idx : 'all'))}));
/** Row counts per button: an instrument button counts under the chosen side, a side button under the chosen instrument,
 *  an index button (T-3660) the index rows under the chosen side. */
export function segmentButtonCounts(sections, inst = 'all', side = 'all', idx = 'all') {
  const rows = (sections || []).flatMap(s => s.rows);
  const pick = inst === 'index' ? idx : 'all';
  return {inst: Object.fromEntries(INSTRUMENTS.map(([k]) => [k, rows.filter(r => keep(r, k, side)).length])),
    side: Object.fromEntries(SIDES.map(([k]) => [k, rows.filter(r => keep(r, inst, k, pick)).length])),
    idx: Object.fromEntries(INDEX_CHOICES.map(([k]) => [k, rows.filter(r => keep(r, 'index', side, k)).length])),
    noSide: rows.filter(r => keep(r, inst, 'all', pick) && rowSide(r) === null).length};
}
/** Owner 16 Nov 2026 (Ideas showed "Index options 21" but "Buy 0 / Sell 0": watch rows have no side yet): when a side
 *  button counts 0 while the chosen instrument has rows with no side, the side row says so in plain words; else null. */
export function noSideWords(counts) {
  const n = counts?.noSide || 0;
  return n > 0 && (!counts.side?.buy || !counts.side?.sell) ? `${n} watching, no side yet` : null;
}

/** What a segment count counts, in words: "7 index-option ideas watched" (a side chosen: "4 buy index-option ideas
 *  watched"); All counts every row in Ideas. */
const COUNT_NOUN = {index: ['index-option idea', 'index-option ideas'], stock_option: ['stock-option idea', 'stock-option ideas'], stock: ['stock idea', 'stock ideas']};
export function segmentCountWords(inst = 'all', side = 'all', n = 0) {
  const pre = side === 'buy' || side === 'sell' ? `${side} ` : '';
  if (!COUNT_NOUN[inst]) return `${n} ${pre}${n === 1 ? 'row' : 'rows'} in Ideas`;
  return `${n} ${pre}${COUNT_NOUN[inst][n === 1 ? 0 : 1]} watched`;
}

/** The reason a row waits (never on an Act now row): the next open it waits for, else its own short reason. */
export function waitReason(row) {
  if (!row || row.band === 'act') return null;
  const status = String(row.status || '');
  if (/^Waits for /i.test(status)) return status;
  return row.why ? String(row.why) : null;
}

/** T-3381: the served fold of a row (its idea type is not proven on paper), else null. Any band. */
const foldOf = row => (row && typeof row.fold === 'string' && row.fold ? row.fold : null);

/** A band's rows with the waiting rows that share one reason grouped under it (two or more), in the order the first
 *  of each appears; every row stays whole (its own status and case keep its reason). T-3381: rows the server folds
 *  (idea type not proven on paper, ranked last in the band) group under their fold, drawn closed, in any band.
 *  -> [{reason|null, rows, folded}] */
export function groupByReason(rows) {
  const list = Array.isArray(rows) ? rows : [];
  const why = r => foldOf(r) || waitReason(r);
  const tally = new Map();
  for (const r of list) { const w = why(r); if (w) tally.set(w, (tally.get(w) || 0) + 1); }
  const out = [];
  const at = new Map();
  for (const r of list) {
    const w = why(r);
    if (w && tally.get(w) > 1) {
      if (!at.has(w)) { at.set(w, out.length); out.push({reason: w, rows: [], folded: Boolean(foldOf(r))}); }
      out[at.get(w)].rows.push(r);
    } else out.push({reason: null, rows: [r], folded: false});
  }
  return out;
}
