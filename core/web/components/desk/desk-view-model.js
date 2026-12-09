// T-3266 (owner 8 Nov 2026, Desk rebuild): the Desk page's own small view model over the ONE prepared read
// GET /api/ideas/desk/view (core/ideas/desk_view.py builds every row: label, numbers, one status word, the band). This
// file only groups the served rows into the three sections, says when a part could not be read, and works out ages.
// It never imports the shared desk brain (lib/desk-logic). Pure: no DOM, fetch, storage or clock of its own.
import {coarseDuration} from '@/lib/ui-core/age.js';
import {alertChartHref} from '@/lib/alert-chart-link';
import {settingLine} from './take-summary';
import {istClock} from '@/lib/ist-format';
import {kindStrings} from './kinds';
import {indexEntry} from '@/lib/indices';
import {moodLine, partRows} from '@/components/mood/mood-model';
import {paperStrings, withPaperGroup} from './paper-only';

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

/** The KPI line as served (numbers only): "Act now 2 · Not ready 3 · Alerts sent today 51", each with the served title
 *  that says what it counts (T-3825). A viewer's stripped read has no owner figures. */
export function kpiLine(body) {
  return (Array.isArray(body?.kpis) ? body.kpis : []).filter(k => k && k.label)
    .map(k => ({key: k.key, text: `${k.label} ${k.value}`, title: typeof k.title === 'string' ? k.title : ''}));
}

// the tone of a status word (presentation only; the word itself comes from the server)
const TONES = Object.freeze({'Ready': 'act', 'New': 'act', 'Stale': 'warn', 'Thin': 'warn', 'Blocked': 'warn'});

export const toneOf = status => (MUTED_STATUS.has(status) ? 'mute' : TONES[status] || 'info');
const MUTED_STATUS = new Set(['Paper', 'Experimental']);

/** Owner 16 Nov 2026: a paper or experimental row is measured, not takeable: visibly different (its label and the muted
 *  chip tone) and never in Act now. */
export const isMeasuredOnly = row => Boolean(row && (row.experimental === true || row.status === 'Paper' || row.paper === true));

/** The served rows in their three bands (server order kept). A body without rows gives three empty bands. Owner 10 and
 *  12 Nov 2026: the Desk shows ideas still to take; a position you hold lives on Trades (the server sends none). A paper
 *  or experimental row the server ever placed in Act now waits in Watch (owner 16 Nov 2026). */
export function deskSections(body) {
  const rows = (Array.isArray(body?.rows) ? body.rows : []).filter(Boolean)
    .map(r => (r.band === 'act' && isMeasuredOnly(r) ? {...r, band: 'watch'} : r));
  // owner 19 Nov 2026: a paper only family's rows leave the bands for their own group (./paper-only.js)
  return withPaperGroup(BANDS.map(b => ({...b, rows: rows.filter(r => r.band === b.id)})), rows);
}

const numOf = (row, name) => (Array.isArray(row?.numbers) ? row.numbers.find(n => n && n.name === name)?.value ?? null : null);
const factOf = (row, name) => (Array.isArray(row?.facts) ? row.facts.find(f => f && f.name === name)?.value ?? null : null);

/** "until 11:30 · 42 min left" from the served `decision.until`; '' when not served; "entry window closed" once past. */
export function timeLeft(until, now) {
  const at = Date.parse(until || '');
  if (!Number.isFinite(at) || !Number.isFinite(now)) return '';
  const min = Math.floor((at - now) / 60_000);
  if (min < 0) return 'entry window closed';
  const clock = istClock(at);
  return `until ${clock} · ${min < 60 ? `${min} min` : `${Math.floor(min / 60)} h ${min % 60} min`} left`;
}

/**
 * Owner 16 Nov 2026 ("make the UI more meaningful"): the decision facts an act-now card (and every Strategy idea) leads
 * with, in one glance, from the served row only: what to do, entry, stop, target, the risk for one lot, the time left and
 * why now; a Strategy idea: its legs, max profit, max loss, margin and certification. [] for any other row. The case's
 * details below never repeat a fact shown here (`keys`).
 */
export function decisionFacts(row, now) {
  if (!row) return [];
  if (row.kind === 'strategy') {
    const legs = Array.isArray(row.legs) ? row.legs.filter(Boolean) : [];
    return [
      {key: 'do', label: 'What to do', value: row.label},
      {key: 'legs', label: 'Legs', value: legs.length ? `${legs.length}: ${legs.join(' · ')}` : null},
      {key: 'Max profit', label: 'Max profit', value: factOf(row, 'Max profit')},
      {key: 'Max loss', label: 'Max loss', value: factOf(row, 'Max loss') || numOf(row, 'Max loss'), tone: 'act'},
      {key: 'Margin', label: 'Margin', value: factOf(row, 'Margin')},
      {key: 'Certification', label: 'Certification', value: row.certification || factOf(row, 'Certification')},
    ].filter(f => f.value);
  }
  if (row.band !== 'act' || row.kind !== 'idea') return [];
  // T-3923: the served risk names its own unit ("Risk 1 lot: ..." for an option, "Risk 1 share: ..." for a stock)
  const served = /^Risk 1 (lot|share):\s*(.*)$/.exec(String(row.decision?.risk || ''));
  const risk = served ? served[2] : String(row.decision?.risk || '');
  const unit = served ? served[1] : 'lot';
  return [
    {key: 'do', label: 'What to do', value: row.label},
    {key: 'Entry', label: 'Entry', value: numOf(row, 'Entry')},
    {key: 'Stop', label: 'Stop', value: numOf(row, 'Stop'), tone: 'act'},
    {key: 'T1', label: 'Target', value: numOf(row, 'T1')},
    {key: 'risk', label: `Risk for 1 ${unit}`, value: risk || null},
    {key: 'time', label: 'Time left', value: timeLeft(row.decision?.until, now) || null},
    {key: 'why', label: 'Why now', value: row.why || null},
  ].filter(f => f.value);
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
  return {whyTitle: whyTitleOf(row), why, levels, chartHref: href};
}

/** T-3612: the why card's title by the row's kind: a Strategy idea's case is what could go wrong (its shape's risk, an
 *  event before expiry, fills); T-4056: the same title when the row has no reason recorded. */
export const whyTitleOf = row => (row?.kind === 'idea' ? 'Why it fired' : row?.kind === 'strategy' ? 'What could go wrong'
  // T-3917 reopened (live 19 Nov 2026: 'What fires it: No reason recorded' beside a Not offered notice): an alert row
  // and a setup of today that was missed or not alerted say why, under a title that fits them
  : row?.kind === 'alert' || row?.kind === 'setup' || row?.kind === 'review' ? 'Why' : 'What fires it');

/** The row the case column opens with until you pick one (the old Desk's default selection): the first Act now idea,
 *  else the first Watch row; null on an empty Desk (the case cards then say there is no idea under this choice, T-4056). */
export function defaultRow(sections) {
  const band = id => (sections || []).find(s => s.id === id)?.rows || [];
  // T-3637: off-market, the last session's first idea; live 9 Dec 2026: a choice with only Info rows (Stocks: 13 holding reviews)
  // opens its first Info row, not five cards saying "No idea under this choice"
  return band('act')[0] || band('watch')[0] || band('last')[0] || band('info')[0] || null;
}

/** One line per part the server could not build: "Your positions could not be read: <reason>". A part a viewer may not
 * see (stripped to null) says nothing. */
export function partLines(body) {
  const parts = body?.parts && typeof body.parts === 'object' ? body.parts : {};
  return Object.entries(parts).filter(([, p]) => p && p.state === 'error')
    .map(([name, p]) => ({key: name, text: `${PART_WORDS[name] || 'Part'} could not be read: ${p.reason || 'no reason given'}`}));
}

/** T-4111 (1): the Desk's positions are the last good read of your trades when the fresh one was slow: the served words
 *  ("positions as of 13:28, the trades service was slow to answer"); null when they were just read. */
export function positionsLine(body) {
  const p = body?.positions;
  return p && typeof p.words === 'string' && p.words ? p.words : null;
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

/** T-3773: the silence card as served (nothing to take now): its title with the time it was true ("as of 10:42") and
 *  the lines that would change it (a level, a check, a time), in the served order. Null when the build has none (a row
 *  to take now, or the ideas could not be read). Words only as served: the card never recommends a trade. */
export function silenceView(body) {
  const s = body?.silence;
  if (!s || typeof s.title !== 'string' || !s.title) return null;
  const clock = istClock(s.as_of);
  const lines = (Array.isArray(s.changes) ? s.changes : []).filter(c => c && typeof c.text === 'string' && c.text)
    .map(c => ({kind: String(c.kind || 'other'), text: c.text}));
  return {title: s.title, asOf: clock ? `as of ${clock}` : null, lines,
    empty: lines.length ? null : (typeof s.none_named === 'string' && s.none_named) || null,
    basis: typeof s.basis === 'string' ? s.basis : null};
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

/** T-3825 (owner 17 Nov 2026: "alert banner and act now are not matching ?"): the Act now band in its two served parts
 *  (core/ideas/alerts/needs_you.py): "Take now" (what needs you now: the banner and the header's alert count say the same
 *  number) and "Sent, still running" (sent earlier, kept until its own exit, owner 16 Nov T-3687; no new entry now).
 *  A row with no part (an older body) is Take now. null for any other band. Server order kept inside each part. */
export const ACT_PARTS = Object.freeze([{id: 'take', title: 'Take now'}, {id: 'running', title: 'Sent, still running'}]);
export function actParts(band) {
  if (!band || band.id !== 'act') return null;
  const rows = Array.isArray(band.rows) ? band.rows : [];
  return ACT_PARTS.map(p => ({...p, rows: rows.filter(r => (r.part === 'running' ? 'running' : 'take') === p.id)}));
}

/** T-3825: when a row last changed state as served (it became Ready, Ready again, Confirming, or was missed); its own
 *  time when it has no state. The server orders every band by it, newest first (ideas/desk_view.rank). */
export const changedAt = row => Date.parse(row?.changed_at || row?.at || '');

/** The row's status with the time it sorts by, as served: "Ready since 10:32", "Missed at 10:18"; the status alone
 *  when the row has no time (an index level). */
export const statusText = row => [row?.status, row?.changed].filter(Boolean).join(' ');

/** How many rows of a band changed state since the viewer's last look ("2 new"); '' when none or no earlier look known.
 *  T-3825: counted by the state change (a card that became Ready again is new), never the signal candle. */
export function newSince(rows, since) {
  if (!Number.isFinite(since)) return '';
  const n = (rows || []).filter(r => changedAt(r) > since).length;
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
  const positionsRead = positionsLine(body);
  if (positionsRead) out.push(positionsRead);
  for (const r of Array.isArray(body?.rows) ? body.rows : []) {
    out.push(r.label, r.status, r.why || '', numbersLine(r, now), ...rowChips(r).map(c => c.text), ...rowLines(r), settingLine(r), ...paperStrings(r));
    const c = caseView(r);
    if (c) out.push(c.whyTitle, ...c.why, ...c.levels.flatMap(l => [l.name, l.value, l.sub || '']));
    const n = newsView(r);
    if (n) out.push(n.text, n.note, ...n.links.map(l => l.title), ...n.later);
  }
  if (body?.day?.text) out.push(body.day.text);
  out.push(...kindStrings(body));   // owner 16 Nov 2026: the kind switcher and each row's kind facts
  return out.filter(Boolean);
}

/** The reason a row waits (never on an Act now row, never a holding review: it does not wait for anything): the next
 *  open it waits for, else its own short reason. */
export function waitReason(row) {
  if (!row || row.band === 'act' || row.kind === 'review') return null;
  const status = String(row.status || '');
  if (/^Waits for /i.test(status)) return status;
  return row.why ? String(row.why) : null;
}

// ── T-3812 (owner 17 Nov 2026: "verify content on ui, many places still weird wording") ──

/** The row's name on screen: an index row by the index's display name (lib/indices: 'NIFTY FPI 150', never 'NIFTYFPI'). */
export function rowTitle(row) {
  const label = String(row?.label || '');
  return row?.kind === 'level' ? indexEntry(label)?.label || label : label;
}

/** A group's head line: "19 wait for Tue 17 Nov open" for the next open, else "2 · <the shared reason>". */
export function groupHead(group) {
  const n = group.rows.length;
  return /^Waits for /i.test(group.reason) ? `${n} wait for ${group.reason.slice('Waits for '.length)}` : `${n} · ${group.reason}`;
}

/** The mood of a row's underlying in words: the row chip says the mood only ("Market mood: Bullish"); the case card
 *  says what it was read from (an index has more measures than a stock, so "4 of 5" and "4 of 4" differ), each
 *  measure, the time and that it is information only. null without a mood. */
export function moodView(mood) {
  const line = moodLine(mood);
  if (!line) return null;
  const parts = partRows(mood);
  const read = parts.filter(p => p.value !== 'No data');
  const missing = parts.filter(p => p.value === 'No data').map(p => p.label.toLowerCase());
  const kind = mood.kind === 'index' ? 'an index' : 'a stock';
  const head = `${mood.label}, read from ${read.length} of the ${parts.length} measures used for ${kind}`
    + (missing.length ? ` (no data for ${missing.join(', ')}).` : '.');
  // T-3834: the card also says what speaks against, whose breadth it read and what the mood is not.
  // T-3828 (owner 17 Nov 2026: "as it say market is bulish i took the trade"): the mood's own record goes with it, and
  // the chip is never louder than the idea's own evidence (muted, information only)
  const record = String(mood.record?.label?.text || '');
  const measured = Boolean(record) && !/^not measured yet/i.test(record);
  return {chip: {text: `Market mood: ${mood.label}${measured ? '' : ' · not measured yet'}`, tone: 'mute',
    title: [head, record, line.title].filter(Boolean).join(' ')}, head, parts, measured,
    when: line.when, stale: line.stale, against: line.against, scope: line.scope, notThis: line.notThis, note: mood.status === 'UNCALIBRATED' ? 'Its cut-offs are first estimates, not yet checked against past days.' : '',
    info: 'Information only: it never changes an idea.'};
}

/** T-3381: the served fold of a row (its idea type is not proven on paper), else null. Any band. */
const foldOf = row => (row && typeof row.fold === 'string' && row.fold ? row.fold : null);

/** A band's rows with the waiting rows that share one reason grouped under it (two or more), in the order the first
 *  of each appears; every row stays whole (its own status and case keep its reason). T-3381: rows the server folds
 *  (idea type not proven on paper, ranked last in the band) group under their fold, drawn closed, in any band.
 *  T-3927 (live 17 Nov 2026: Info read 46m, 2h, 46m, 1h, ... with 11:30 rows under 09:20 rows): an Info row is never
 *  gathered by its reason, so the band keeps the served newest-first order.
 *  -> [{reason|null, rows, folded}] */
export function groupByReason(rows) {
  const list = Array.isArray(rows) ? rows : [];
  const why = r => foldOf(r) || (r?.band === 'info' ? null : waitReason(r));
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

/** T-3927 (live 17 Nov 2026: 185 Info rows, a 19,000 px list): how many rows of a long band are drawn, a short first
 *  page that grows by one page per "Show more", and always far enough to hold the selected row.
 *  -> {rows, more} (`more`: rows not drawn yet) */
export const BAND_PAGE = 25;
export function bandPage(rows, pages, selected = null) {
  const list = Array.isArray(rows) ? rows : [];
  const at = selected ? list.findIndex(r => r.key === selected) : -1;
  const n = Math.max(BAND_PAGE * Math.max(1, Math.floor(Number(pages)) || 1), at + 1);
  return {rows: list.slice(0, n), more: Math.max(0, list.length - n)};
}
