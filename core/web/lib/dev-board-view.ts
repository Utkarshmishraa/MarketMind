// T-1612 (owner 24 Oct 2026: "see if you can redesign the dev board to make it more meaningful than to just look like
// jira"; 30 Oct 2026: "can we simplify the dev board, it's too complex to understand right now", "no pending list?"):
// the ONE place that turns task-database rows (GET /development/board, parsed from docs/BOARD.md, which scripts/tasks.py
// generates) into what the owner reads: one summary sentence and four sections (needs you, being built now, still to
// do, finished this week). Pure functions (no DOM, no fetch), unit-tested in tests/t1612-dev-board-view.test.js.
// Display only: it never changes a ticket; the task database stays the one source (no second goal store: the goal and
// area are derived from the ticket's own words by the rules below, first match wins).
// T-1625: ages come from the day the task database recorded for the ticket's stage (row.dates: created, started,
// built, done, from scripts/tasks.py); only when that day is unknown is the latest date in the ticket's text used, and
// the row says so in words ("date unknown").
import {plainText} from './plain-words';
import {istDateTime} from './ist-format.js';

/** Tunable numbers of the view in one place (the UI tests read behaviour, not these values). */
// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
/** One board row as GET /development/board serves it (lean or full). */
export type BoardRow = Served;
export const VIEW = Object.freeze({
  recentDays: 7,           // "Finished this week": live-checked within this many days
  stuckDays: Object.freeze<Record<string, number>>({idea: 21, building: 3, built: 5}),   // older than this in a stage = stuck
  preview: 5,              // items shown before "Show all" (Being built now)
  needsYou: 8,             // Needs you: shown before "Show all"
  todo: 10,                // Still to do: shown before "Show all"
  finished: 10,            // Finished this week: shown before "Show all"
  sectionPage: 100,        // T-2589: rows per page of a section's full list
});

/** The priority a title starts with ("P2 · ..."), as a plain word; the title is shown without it. */
export const PRIORITY_WORDS: Readonly<Record<string, string>> = Object.freeze({P0: 'urgent', P1: 'high', P2: 'normal', P3: 'low'});
export const NO_PRIORITY = 'no priority';
/** The plain priority word of a title: urgent / high / normal / low, or "no priority". */
export const priorityWord = (title: unknown): string => PRIORITY_WORDS[priorityOf(title) as string] || NO_PRIORITY;
const PRIORITY_RX = /^\s*(?:\*\*)?\s*(P[0-3])\b\s*[·:\-–—]?\s*/i;
const CODE_PREFIX_RX = /^\s*(?:owner|user)\s+(?:decision|action|call)\b\s*(?:\([^)]*\))?\s*[-:–—]?\s*/i;
export function priorityOf(title: unknown): string | null {
  const m = PRIORITY_RX.exec(String(title || ''));
  return m ? m[1].toUpperCase() : null;
}
/** T-2360: the severity (impact) the server read from the title marker "P2 · S2 · ..." (development_workspace
 * split_severity / SEVERITY_WORDS: the words come with the row), or this when the ticket has none yet. */
export const NO_SEVERITY = 'severity not set';
export const severityWord = (row: BoardRow | null | undefined): string => (row && row.severity && row.severity_word) || NO_SEVERITY;
/** The severity filter's choices: the words the board's rows carry, S1 first, "severity not set" last. */
export function severityOptions(rows: readonly Served[] | null | undefined): string[] {
  const seen = new Map<string, string>((rows || []).map(r => [r.severityWord, r.severity || 'S9']));
  return [...seen].sort((a, b) => a[1].localeCompare(b[1])).map(([word]) => word);
}
// display only: the marker is dropped from the shown title (the server parsed it; the chip says it in words)
const SEVERITY_MARK_RX = /^\s*S[1-3]\b\s*[·:\-–—]\s*/i;
/** The title without its priority prefix, severity marker and "OWNER DECISION -" style code. */
export const stripPrefixes = (title: unknown): string => String(title || '').replace(PRIORITY_RX, '').replace(SEVERITY_MARK_RX, '').replace(CODE_PREFIX_RX, '');

/** The flow, left to right. Board states (development_workspace.task_state) map onto four plain stages. */
export type Stage = {id: string; label: string; help: string; states: string[]};
export const STAGES: ReadonlyArray<Stage> = Object.freeze([
  {id: 'idea', label: 'Idea', help: 'Written down, not started yet', states: ['TODO', 'UNKNOWN']},
  {id: 'building', label: 'Building', help: 'Someone is working on it now (or it is blocked)', states: ['IN PROGRESS', 'BLOCKED']},
  {id: 'built', label: 'Built', help: 'Built and tested; waiting for the next release or a live check', states: ['IN REVIEW', 'READY TO DEPLOY']},
  {id: 'live', label: 'Live-checked', help: 'Checked on the live machine and closed', states: ['DONE']},
]);
const STAGE_OF: Record<string, string> = Object.fromEntries(STAGES.flatMap(s => s.states.map(state => [state, s.id])));
/** The recorded date (row.dates key, T-1625) that says since when a ticket is in each stage. */
export const STAGE_DATE: Readonly<Record<string, string>> = Object.freeze({idea: 'created', building: 'started', built: 'built', live: 'done'});

/** The app area a ticket changes (first match on the title, then on the details). One row per area (the Area filter
 *  lists these names as React keys, T-2596); a ticket no rule matches falls to the last row, System (firstMatch). */
export const AREAS: ReadonlyArray<[string, RegExp]> = Object.freeze<[string, RegExp][]>([
  ['Research', /\bback-?test|\breplay|paper[- ]?(ledger|cost|trad|p&l)|\bholdout|\bstud(y|ies)\b|idea famil|\bcalibrat|\bpre-?regist/i],
  ['Charts', /\bcharts?\b|candle|supertrend|vwap|indicator/i],
  ['Trades', /\btrades?\b(?! idea)|journal|holding|portfolio|p&l|broker fill|positions?\b/i],
  ['Option chain', /\boptions?\b|\binsight\b|\bstrikes?\b|\bexpiry|banknifty|\boi\b|f&o|\bfno\b/i],
  ['Ideas', /\bdesk\b|\bideas?\b|approv|\balerts?\b|\bsignals?\b|orchestrator|case card|approaching/i],
  ['Data', /market[- ]data|\bkite\b|\bquotes?\b|\bfeed\b|\bnews\b|\bdata(base)?s?\b|sqlite|\bcache|redis|\btokens?\b|\bticks?\b/i],
  ['System', /\bdeploy|docker|\bgate\b|\bsmoke|\bai\b|ollama|\bservices?\b|\bserver\b|backup|\bwsl\b|\btests?\b|release|machine/i],
]);

/** The outcome a ticket serves (first match on the title, then on the details); the owner's goals first. */
export const GOALS: ReadonlyArray<[string, string, RegExp]> = Object.freeze<[string, string, RegExp][]>([
  ['Approvable alerts', 'Ideas you can approve with evidence behind them', /approv|\balerts?\b|evidence|eligible|\bsignals?\b|idea famil|approaching|\bgate verdict/i],
  ['Faster pages', 'Pages that open and refresh quickly', /\bfast(er)?\b|\bslow|\bspeed|\bperf|latency|load (time|budget)|page weight|\bstall|\bpoll|\bbudget\b|\bindex(es)? for/i],
  ['One market-data owner', 'One service reads market data; every page uses it', /market[- ]data|data layer|\bquotes?\b|\bstream|\bticks?\b|kite rate|one data/i],
  ['One application', 'One app instead of several old ones', /one app|\bretire|desk v2|react desk|\bframed\b|one layout|\btemplate\b|\baiad web|\bmerge\b.*\binto\b|single app/i],
  ['Clean-up', 'Old code, files and duplicates removed', /clean-?up|\bdelete|\bremov|\bdead\b|duplicat|debris|\bprune|\bunused/i],
  ['Safe releases', 'Releases that are tested, deployed and rolled back safely', /\bdeploy|\bgate\b|\brelease|docker|rollback|precheck|\bhooks?\b|\bimages?\b|\bbackups?\b|watchdog/i],
  ['Trading rules and research', 'Rules checked against sources and tested on past data', /back-?test|\breplay|\bstud(y|ies)\b|\brules?\b|liquidity|calibrat|expiry|research|strateg|paper/i],
  ['Clear screens', 'Screens a trader reads at a glance', /\bui\b|screen|\bpages?\b|\bcards?\b|layout|label|words|readab|mobile|phone|header|drawer/i],
  ['Other work', 'Everything else', /./],
]);

const MONTHS: Record<string, number> = {jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5, jul: 6, aug: 7, sep: 8, oct: 9, nov: 10, dec: 11};
const DAY_MS = 86_400_000;
const IST_MS = 5.5 * 3_600_000;
const istDay = (ms: number): number => Math.floor((ms + IST_MS) / DAY_MS) * DAY_MS;   // midnight (UTC epoch) of the IST calendar day

/**
 * The latest calendar day a ticket's text mentions ("Owner 24 Oct", "verified 17 Oct", "2026-10-23"), never in the
 * future. A day without a year is in the current year. Returns epoch ms of that day (UTC midnight) or null.
 */
export function latestDate(text: unknown, now: number): number | null {
  const today = istDay(now), year = new Date(today).getUTCFullYear();
  let best: number | null = null;
  const take = (ms: number) => { if (Number.isFinite(ms) && ms <= today && (best === null || ms > best)) best = ms; };
  const s = String(text || '');
  for (const m of s.matchAll(/\b(20\d\d)-(\d\d)-(\d\d)\b/g)) take(Date.UTC(+m[1], +m[2] - 1, +m[3]));
  for (const m of s.matchAll(/\b(\d{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?(?:\s+(20\d\d))?\b/gi)) {
    const day = +m[1];
    if (day >= 1 && day <= 31) take(Date.UTC(m[3] ? +m[3] : year, MONTHS[m[2].toLowerCase()], day));
  }
  return best;
}

/** Whole days between a day and today (IST). */
export const daysSince = (day: number | null, now: number): number | null => (day === null ? null : Math.round((istDay(now) - day) / DAY_MS));

/** "today", "yesterday", "3 days", "date unknown"; a day guessed from the ticket text reads "about 3 days". */
export function ageText(days: number | null | undefined, guessed: boolean = false): string {
  if (days === null || days === undefined) return 'date unknown';
  if (days <= 0) return 'today';
  if (days === 1) return 'yesterday';
  return guessed ? `about ${days} days` : `${days} days`;
}

/** A recorded YYYY-MM-DD day (an IST calendar day) as epoch ms of its UTC midnight, like latestDate; else null. */
export function recordedDay(value: unknown): number | null {
  const m = /^(20\d\d)-(\d\d)-(\d\d)$/.exec(String(value || ''));
  return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) : null;
}

/** "24 Oct" for a day from latestDate. */
export function dayText(day: number | null): string {
  if (day === null) return '';
  const d = new Date(day);
  return `${d.getUTCDate()} ${'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ')[d.getUTCMonth()]}`;
}

const CODE_RX = /\(?\b(?:T|R|RV|F|FT|D|C|MF|ADR-C)-?\d+[a-z]?(?:\s*(?:\/|,|and|\.\.)\s*(?:T|R|RV|F|FT|D|C)?-?\d+)*\b\)?/g;
const SHA_RX = /\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b/g;

/** A ticket's words as the owner reads them: no ticket codes, commit ids or code names; who/when prefix dropped. */
export function plainTitle(title: unknown): string {
  const raw = String(title || '');
  // a decision row's "D Owner decision: ..." marker reads "Decision: ..."; an auto-made "[perf]" tag is dropped
  const decision = /^\s*D\s+owner\s+decision\b/i.test(raw);
  let s = stripPrefixes(raw.replace(/\*\*/g, '').replace(/^\s*D\s+(?=owner\s+decision\b)/i, '').replace(/^\s*\[[a-z]+\]\s*/i, ''));
  if (decision) s = `Decision: ${s}`;
  const before = s;
  s = s.replace(/^(?:owner|user)(?:,)?\s+\d{1,2}\s+[a-z]{3,9}(?:\s+20\d\d)?(?:\s+~?[\d:]+(?:\s*(?:ist|am|pm))?)?\s*(?:night|evening|morning)?\s*[:,-]\s*/i, '');
  const prefixed = s !== before || decision;
  s = s.replace(CODE_RX, '').replace(SHA_RX, '');
  s = plainText(s);
  s = s.replace(/`/g, '').replace(/\(\s*[,;/]?\s*\)/g, '').replace(/\s+([,.;:)])/g, '$1').replace(/\(\s+/g, '(')
    .replace(/\s{2,}/g, ' ').replace(/^[\s,.;:/-]+|[\s,;:/-]+$/g, '').trim();
  // a sentence whose who/when prefix was cut starts with a capital; otherwise the ticket's own first word is kept
  return s ? (prefixed ? s.charAt(0).toUpperCase() + s.slice(1) : s) : raw;
}

const capital = (s: string): string => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);

function firstMatch<R extends readonly unknown[]>(rules: readonly R[], title: unknown, details: unknown, pick: (rule: R) => string): string {
  for (const text of [title, details]) for (const rule of rules) if ((rule[rule.length - 1] as RegExp).test(String(text || ''))) {
    if ((rule[rule.length - 1] as RegExp).source !== '.') return pick(rule);
  }
  return pick(rules[rules.length - 1]);
}
// T-1283: a lean row (leanItem below) carries what the details decided, computed once from the full row
export const areaOf = (row: BoardRow): string => row.derived ? row.derived.area : firstMatch(AREAS, row.title, row.scope, r => r[0]);
export const goalOf = (row: BoardRow): string => row.derived ? row.derived.goal : firstMatch(GOALS, row.title, row.scope, r => r[0]);

/** The lead's recommendation written in the ticket ("Recommend: renew now"), or its options; '' when none. */
export function recommendation(row: BoardRow): string {
  if (row.derived) return row.derived.recommendation;
  const text = [row.title, row.scope, row.reported_status].filter(Boolean).join(' \n ');
  const rec = text.match(/\brecommend(?:ation|ed|s)?\b\s*[:,-]?\s*([^.;|\n]+)/i);
  if (rec) return capital(plainTitle(rec[1]));
  const opts = text.match(/\boptions?\s*:\s*([^|\n]+?)(?:\.\s|\.?$)/i);
  return opts ? `Options: ${capital(plainTitle(opts[1]))}` : '';
}

const OPEN_STATES = new Set(['TODO', 'UNKNOWN', 'IN PROGRESS', 'BLOCKED', 'IN REVIEW', 'READY TO DEPLOY']);
const isTask = (row: BoardRow): boolean => row.category === 'TASK' || row.category === 'REVIEW';
const ownerIsUser = (row: BoardRow): boolean => /^user\b/i.test(String(row.owner || '').trim());
// T-2589: the server decides who waits on the owner (development_workspace._waits_on_owner, sent as waits_on_owner:
// a status that records a decision no longer waits); this text rule is only for a row without that field
const waitsOnOwnerText = (row: BoardRow): boolean => /\b(owner|user)\s+(decides|decision|call|to decide|approval|approves|to approve|action)\b|\bneeds (the )?(owner|user)\b|\bawaiting (the )?(owner|user)\b/i.test(String(row.reported_status || ''));
const ownerWaits = (row: BoardRow): boolean => (typeof row.waits_on_owner === 'boolean' ? row.waits_on_owner : ownerIsUser(row) || waitsOnOwnerText(row));
const looksLive = (row: BoardRow): boolean => /\b(deployed|live)\b/i.test(row.reported_status || '') && !/next release|not (yet )?deployed|undeployed|before deploy/i.test(row.reported_status || '');

/** The latest day a ticket's own words name (the age fallback when no stage date is recorded). */
const textDay = (row: BoardRow, now: number): number | null => latestDate([row.title, row.reported_status, row.scope].join(' \n '), now);

/** The words the All tickets search looks in (one rule for the page's own filter and the board read's ?q= search). */
export const searchText = (row: BoardRow): string => `${row.id} ${row.title} ${plainTitle(row.title)} ${row.scope || ''} ${row.reported_status}`.toLowerCase();

/**
 * T-1283 (the Development page moved 463 KB in its first 10 s, 1.1 of the board's 1.7 MB being the tickets' details):
 * the list row without its `scope`. What the view derives from the details (area, goal, the lead's recommendation and
 * the latest day the text names) is computed here from the FULL row and carried in `derived`, so boardView reads the
 * same panels, groups and ages from a lean row; the ticket drawer and the search read the details on demand
 * (app/api/development/board: ?ticket=, ?q=). `now` is the reading time (the day cap of latestDate).
 */
export function leanItem(row: BoardRow, now: number): BoardRow {
  const {scope, ...rest} = row;
  return {...rest, has_details: Boolean(scope), derived: {area: areaOf(row), goal: goalOf(row), recommendation: recommendation(row), text_day: textDay(row, now)}};
}

/** One row with everything the view shows (stage, ages, area, goal, plain words). */
export type ViewRow = ReturnType<typeof viewRow>;
export function viewRow(row: BoardRow, now: number) {
  const stage = STAGE_OF[row.state] || null;
  const recorded = stage ? recordedDay((row.dates || {})[STAGE_DATE[stage]]) : null;
  const day: number | null = recorded ?? (row.derived ? row.derived.text_day : textDay(row, now));
  const dateSource = recorded !== null ? 'recorded' : day !== null ? 'ticket text' : null;
  const days = daysSince(day, now);
  const stageLabel = (STAGES.find(s => s.id === stage) || {label: undefined}).label;
  const limit = stage ? VIEW.stuckDays[stage] : undefined;
  return {
    priority: priorityOf(row.title), priorityWord: priorityWord(row.title),
    severity: row.severity || null, severityWord: severityWord(row),
    id: row.id, raw: row, stage, state: row.state, owner: row.owner || 'Unassigned',
    title: plainTitle(row.title), status: plainTitle(row.reported_status || ''),
    area: areaOf(row), goal: goalOf(row), day, days, age: ageText(days, dateSource === 'ticket text'),
    dayText: dayText(day), dateSource,
    dateNote: dateSource === 'recorded' ? `${stageLabel} since ${dayText(day)}`
      : dateSource ? `Date unknown; the ticket last mentions ${dayText(day)}` : 'Date unknown',
    blocked: row.state === 'BLOCKED',
    stuck: row.state === 'BLOCKED' || (limit !== undefined && days !== null && days > limit),
    live: looksLive(row),
  };
}

type Ranked = {days?: number | null; stuck?: boolean; priority?: string | null};
const byAgeDesc = (a: Ranked, b: Ranked): number => (b.days ?? -1) - (a.days ?? -1);
const byNewest = (a: Ranked, b: Ranked): number => (a.days ?? 1e9) - (b.days ?? 1e9);
const stuckFirst = (a: Ranked, b: Ranked): number => Number(b.stuck) - Number(a.stuck) || byAgeDesc(a, b);
const PRIORITY_RANK: Record<string, number> = {P0: 0, P1: 1, P2: 2, P3: 3};
const priorityRank = (row: Ranked): number => PRIORITY_RANK[row.priority as string] ?? 4;
/** Priority first (P0 first, none last), then blocked or stuck, then the oldest. */
export const byPriority = (a: Ranked, b: Ranked): number => priorityRank(a) - priorityRank(b) || stuckFirst(a, b);

/** Items grouped by a key, groups in the order their first item appears; empty groups dropped. */
export function groupBy<T extends Served>(items: Iterable<T>, key: string): Array<{name: unknown; items: T[]}> {
  const groups = new Map<unknown, T[]>();
  for (const item of items) { if (!groups.has(item[key])) groups.set(item[key], []); (groups.get(item[key]) as T[]).push(item); }
  return [...groups].map(([name, list]) => ({name, items: list}));
}

/**
 * The All tickets list: view rows that pass the page's filters ({owner, category, stage, area, goal, priority,
 * severity, query}; 'All' = no filter), open work first, stuck and oldest on top. `ids`: the board read's ?q= answer
 * (a Set) when the details were searched server side, else the row's own words are searched.
 */
export type BoardFilters = {owner: string; category: string; stage: string; area: string; goal: string; priority: string; severity: string; query?: string};
export function listRows(rows: readonly ViewRow[] | null | undefined, filters: BoardFilters, ids: Set<unknown> | null = null): ViewRow[] {
  return filterRows(rows, filters, ids).sort((a, b) => Number(a.stage === 'live') - Number(b.stage === 'live') || (Number(b.stuck) - Number(a.stuck)) || ((b.days ?? -1) - (a.days ?? -1)));
}

/** The page's filters over view rows, order kept (T-2589: a section list keeps the server's order). */
export function filterRows(rows: readonly ViewRow[] | null | undefined, filters: BoardFilters, ids: Set<unknown> | null = null): ViewRow[] {
  const {owner, category, stage, area, goal, priority, severity, query} = filters;
  return (rows || []).filter(row => {
    const r = row.raw;
    if (owner !== 'All' && !(r.owner || '').includes(owner)) return false;
    if (category === 'Tasks' && !['TASK', 'REVIEW'].includes(r.category)) return false;
    if (category === 'Decisions' && r.category !== 'DECISION') return false;
    if (category === 'Findings' && r.category !== 'FINDING') return false;
    if (category === 'Requirements' && r.category !== 'REQUIREMENT') return false;
    if (stage !== 'All' && row.stage !== stage) return false;
    if (area !== 'All' && row.area !== area) return false;
    if (goal !== 'All' && row.goal !== goal) return false;
    if (priority !== 'All' && row.priorityWord !== priority) return false;
    if (severity !== 'All' && row.severityWord !== severity) return false;
    return !query || (ids ? ids.has(r.id) : searchText(r).includes(query.toLowerCase()));
  });
}

const plural = (n: number, one: string, many: string): string => `${n} ${n === 1 ? one : many}`;

/**
 * The whole view of the board at `now` (epoch ms): the summary sentence and the four sections (needs you, being built
 * now, still to do, finished this week). `items` is GET /development/board items, or the few rows of the summary read
 * (GET /development/summary, T-2444): then `counts` ({needs_you, in_progress, todo, built}) carries the true numbers of
 * the whole board and the sentence says them, the rows being only the ones drawn.
 */
export function boardView(items: readonly BoardRow[] | null | undefined, now: number, counts: Served | null = null) {
  const rows = (items || []).map(row => viewRow(row, now));
  const tasks = rows.filter(r => isTask(r.raw) && r.stage);
  const decisions = rows.filter(r => r.raw.category === 'DECISION' && !/^(decided|superseded|dropped|done|withdrawn)\b/i.test(String(r.raw.reported_status || '').trim()));

  const waitingTasks = tasks.filter(r => r.stage !== 'live' && OPEN_STATES.has(r.state) && ownerWaits(r.raw));
  const waitingIds = new Set(waitingTasks.map(r => r.id));
  const waiting = [...decisions, ...waitingTasks].map(r => ({...r,
    title: capital(plainTitle(stripPrefixes(r.raw.title).replace(/^\s*decide\s*:\s*/i, ''))),
    recommendation: recommendation(r.raw),
  })).sort(byPriority);

  const building = tasks.filter(r => r.state === 'IN PROGRESS' && !waitingIds.has(r.id)).sort(byPriority);
  const todo = tasks.filter(r => (r.state === 'TODO' || r.state === 'BLOCKED') && !waitingIds.has(r.id)).sort(byPriority);
  const waitingCheck = tasks.filter(r => r.stage === 'built').length;
  const finished = tasks.filter(r => r.stage === 'live' && r.days !== null && r.days <= VIEW.recentDays).sort(byNewest);

  const n: Record<string, number> = {needs_you: waiting.length, in_progress: building.length, todo: todo.length, built: waitingCheck, finished: finished.length};
  if (counts) Object.assign(n, {needs_you: counts.needs_you, in_progress: counts.in_progress, todo: counts.todo, built: counts.built,
    finished: counts.finished_week ?? finished.length});
  const summary = [
    plural(n.needs_you, 'needs you', 'need you'),
    `${n.in_progress} being built`,
    `${n.todo} still to do`,
    `${n.built} waiting for a live check`,
    `${n.finished} finished this week`,
  ].join(' · ');

  return {rows, tasks, waiting, building, todo, finished, waitingCheck, summary, counts: n};
}

/**
 * T-2589 / T-2554 (owner 1 Nov 2026: "our board still doesn't feel dynamic"): the Releases section, one row per deploy,
 * rollback or hotfix from the host deploy log (the summary read's `releases`, newest first): when (IST, the shared
 * formatter), the commit, the outcome in plain words and what shipped (the tickets whose notes name its commits, else
 * the deploy row's own words).
 */
export function releaseRows(releases: readonly Served[] | null | undefined) {
  return (releases || []).map((r, i) => ({
    key: `${r.time}-${r.sha8}-${i}`,
    when: r.time ? `${istDateTime(r.time)} IST` : 'time unknown',
    commit: r.sha8, outcome: r.outcome || 'no outcome written', tone: r.tone || 'other',
    tickets: (r.tickets || []).map((t: Served) => ({id: t.id, title: plainTitle(t.title)})),
    note: r.note || '',
  }));
}

const MOVE_WORDS: Array<[string, string]> = [['done', 'finished'], ['built', 'built'], ['started', 'started'], ['created', 'added']];

/** The Today line: the releases today and the tickets whose status changed today (the summary read's today_activity,
 * from the deploy log and the board's recorded dates), in words. */
export function todayLine(today: Served | null | undefined): string {
  if (!today) return '';
  const releases = today.releases ? plural(today.releases, 'release', 'releases') : 'no release yet';
  const moves = MOVE_WORDS.filter(([key]) => (today.moves || {})[key] > 0).map(([key, word]) => `${today.moves[key]} ${word}`);
  const tickets = moves.length ? `${plural(today.changed_count || 0, 'ticket', 'tickets')} moved: ${moves.join(', ')}` : 'no ticket moved yet';
  return `Today: ${releases} · ${tickets}`;
}

/** The tickets that moved today, newest move first, with their move in a word (the Today line's fold). */
export function todayTickets(today: Served | null | undefined): Array<{id: unknown; title: string; move: string}> {
  const word: Record<string, string> = Object.fromEntries(MOVE_WORDS);
  return (today?.changed || []).map((c: Served) => ({id: c.id, title: plainTitle(c.title), move: word[c.change] || c.change}));
}

/** T-2476: "showing the newest N of M" when a section holds fewer rows than its true count (the summary read caps each
 * section); empty when every row is here. */
export function truncationNote(shown: number, total: unknown): string {
  return Number.isFinite(total) && (total as number) > shown ? `Showing the newest ${shown} of ${total}. Open the count for the full list.` : '';
}

/** T-2589: the board's sections; each count on the page opens its full list (server: development_workspace SECTIONS /
 * board_sections, the one rule behind both the count and the list). */
export const SECTIONS: ReadonlyArray<{id: string; label: string; words: (n: number) => string}> = Object.freeze([
  {id: 'needs_you', label: 'Needs you', words: n => plural(n, 'needs you', 'need you')},
  {id: 'in_progress', label: 'Being built now', words: n => `${n} being built`},
  {id: 'todo', label: 'Still to do', words: n => `${n} still to do`},
  {id: 'built', label: 'Waiting for a live check', words: n => `${n} waiting for a live check`},
  {id: 'finished_week', label: 'Finished this week', words: n => `${n} finished this week`},
]);

/** The URL of one page of a section's full list (the board read passes it to GET /development/summary?section=). */
export const sectionUrl = (base: string, id: string, offset: number = 0, limit: number = VIEW.sectionPage, query: string = ''): string =>
  `${base}&section=${encodeURIComponent(id)}&offset=${offset}&limit=${limit}${query ? `&q=${encodeURIComponent(query)}` : ''}`;

/** A row's state in plain words and its last recorded change ("Built · last change 31 Oct"). */
export function stateWords(row: {stage: string | null; blocked?: boolean; raw: BoardRow}): string {
  const stage = (STAGES.find(s => s.id === row.stage) || {label: undefined}).label;
  const state = row.raw.category === 'DECISION' ? 'Decision to make' : row.blocked ? 'Blocked' : stage || 'Reference';
  const days = (Object.values(row.raw.dates || {}) as string[]).filter(Boolean).sort();
  const last = days.length ? recordedDay(days[days.length - 1]) : null;
  return `${state} · ${last === null ? 'no change recorded' : `last change ${dayText(last)}`}`;
}
