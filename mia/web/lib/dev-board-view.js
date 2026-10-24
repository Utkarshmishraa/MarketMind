// T-1612 (owner 24 Oct 2026: "see if you can redesign the dev board to make it more meaningful than to just look like
// jira"): the ONE place that turns task-database rows (GET /development/board, parsed from docs/BOARD.md, which
// scripts/tasks.py generates) into what the owner reads: what changed for them, what waits on them, what is in the next
// release, what is being built, the flow Idea -> Building -> Built -> Live-checked with ages, and tickets grouped by goal
// and by area of the app. Pure functions (no DOM, no fetch), unit-tested in tests/t1612-dev-board-view.test.js.
// Display only: it never changes a ticket; the task database stays the one source (no second goal store: the goal and
// area are derived from the ticket's own words by the rules below, first match wins).
// T-1625: ages come from the day the task database recorded for the ticket's stage (row.dates: created, started,
// built, done, from scripts/tasks.py); only when that day is unknown is the latest date in the ticket's text used, and
// the row says so in words ("date unknown").
import {plainText} from './plain-words.js';

/** Tunable numbers of the view in one place (the UI tests read behaviour, not these values). */
export const VIEW = Object.freeze({
  recentDays: 7,           // "What changed for you": live-checked within this many days
  stuckDays: Object.freeze({idea: 21, building: 3, built: 5}),   // older than this in a stage = stuck
  preview: 5,              // items shown per group before "Show n more"
});

/** The flow, left to right. Board states (development_workspace.task_state) map onto four plain stages. */
export const STAGES = Object.freeze([
  {id: 'idea', label: 'Idea', help: 'Written down, not started yet', states: ['TODO', 'UNKNOWN']},
  {id: 'building', label: 'Building', help: 'Someone is working on it now (or it is blocked)', states: ['IN PROGRESS', 'BLOCKED']},
  {id: 'built', label: 'Built', help: 'Built and tested; waiting for the next release or a live check', states: ['IN REVIEW', 'READY TO DEPLOY']},
  {id: 'live', label: 'Live-checked', help: 'Checked on the live machine and closed', states: ['DONE']},
]);
const STAGE_OF = Object.fromEntries(STAGES.flatMap(s => s.states.map(state => [state, s.id])));
/** The recorded date (row.dates key, T-1625) that says since when a ticket is in each stage. */
export const STAGE_DATE = Object.freeze({idea: 'created', building: 'started', built: 'built', live: 'done'});

/** The app area a ticket changes (first match on the title, then on the details). */
export const AREAS = Object.freeze([
  ['Backtest', /\bback-?test|\breplay|paper[- ]?(ledger|cost|trad|p&l)|\bholdout|\bstud(y|ies)\b|idea famil|\bcalibrat|\bpre-?regist/i],
  ['Charts', /\bcharts?\b|candle|supertrend|vwap|indicator/i],
  ['Trades', /\btrades?\b(?! idea)|journal|holding|portfolio|p&l|broker fill|positions?\b/i],
  ['Options', /\boptions?\b|\binsight\b|\bstrikes?\b|\bexpiry|banknifty|\boi\b|f&o|\bfno\b/i],
  ['Desk', /\bdesk\b|\bideas?\b|approv|\balerts?\b|\bsignals?\b|orchestrator|case card|approaching/i],
  ['Data', /market[- ]data|\bkite\b|\bquotes?\b|\bfeed\b|\bnews\b|\bdata(base)?s?\b|sqlite|\bcache|redis|\btokens?\b|\bticks?\b/i],
  ['System', /deploy|docker|gate|smoke|ai|ollama|services?|server|backup|wsl|tests?|release|machine/i],
  ['System', /./],
]);

/** The outcome a ticket serves (first match on the title, then on the details); the owner's goals first. */
export const GOALS = Object.freeze([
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

const MONTHS = {jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5, jul: 6, aug: 7, sep: 8, oct: 9, nov: 10, dec: 11};
const DAY_MS = 86_400_000;
const IST_MS = 5.5 * 3_600_000;
const istDay = ms => Math.floor((ms + IST_MS) / DAY_MS) * DAY_MS;   // midnight (UTC epoch) of the IST calendar day

/**
 * The latest calendar day a ticket's text mentions ("Owner 24 Oct", "verified 17 Oct", "2026-10-23"), never in the
 * future. A day without a year is in the current year. Returns epoch ms of that day (UTC midnight) or null.
 */
export function latestDate(text, now) {
  const today = istDay(now), year = new Date(today).getUTCFullYear();
  let best = null;
  const take = ms => { if (Number.isFinite(ms) && ms <= today && (best === null || ms > best)) best = ms; };
  const s = String(text || '');
  for (const m of s.matchAll(/\b(20\d\d)-(\d\d)-(\d\d)\b/g)) take(Date.UTC(+m[1], +m[2] - 1, +m[3]));
  for (const m of s.matchAll(/\b(\d{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?(?:\s+(20\d\d))?\b/gi)) {
    const day = +m[1];
    if (day >= 1 && day <= 31) take(Date.UTC(m[3] ? +m[3] : year, MONTHS[m[2].toLowerCase()], day));
  }
  return best;
}

/** Whole days between a day and today (IST). */
export const daysSince = (day, now) => (day === null ? null : Math.round((istDay(now) - day) / DAY_MS));

/** "today", "yesterday", "3 days", "date unknown"; a day guessed from the ticket text reads "about 3 days". */
export function ageText(days, guessed = false) {
  if (days === null || days === undefined) return 'date unknown';
  if (days <= 0) return 'today';
  if (days === 1) return 'yesterday';
  return guessed ? `about ${days} days` : `${days} days`;
}

/** A recorded YYYY-MM-DD day (an IST calendar day) as epoch ms of its UTC midnight, like latestDate; else null. */
export function recordedDay(value) {
  const m = /^(20\d\d)-(\d\d)-(\d\d)$/.exec(String(value || ''));
  return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) : null;
}

/** "24 Oct" for a day from latestDate. */
export function dayText(day) {
  if (day === null) return '';
  const d = new Date(day);
  return `${d.getUTCDate()} ${'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ')[d.getUTCMonth()]}`;
}

const CODE_RX = /\(?\b(?:T|R|RV|F|FT|D|C|MF|ADR-C)-?\d+[a-z]?(?:\s*(?:\/|,|and|\.\.)\s*(?:T|R|RV|F|FT|D|C)?-?\d+)*\b\)?/g;
const SHA_RX = /\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b/g;

/** A ticket's words as the owner reads them: no ticket codes, commit ids or code names; who/when prefix dropped. */
export function plainTitle(title) {
  const raw = String(title || '');
  let s = raw.replace(/\*\*/g, '');
  const before = s;
  s = s.replace(/^(?:owner|user)(?:,)?\s+\d{1,2}\s+[a-z]{3,9}(?:\s+20\d\d)?(?:\s+~?[\d:]+(?:\s*(?:ist|am|pm))?)?\s*(?:night|evening|morning)?\s*[:,-]\s*/i, '');
  const prefixed = s !== before;
  s = s.replace(CODE_RX, '').replace(SHA_RX, '');
  s = plainText(s);
  s = s.replace(/`/g, '').replace(/\(\s*[,;/]?\s*\)/g, '').replace(/\s+([,.;:)])/g, '$1').replace(/\(\s+/g, '(')
    .replace(/\s{2,}/g, ' ').replace(/^[\s,.;:/-]+|[\s,;:/-]+$/g, '').trim();
  // a sentence whose who/when prefix was cut starts with a capital; otherwise the ticket's own first word is kept
  return s ? (prefixed ? s.charAt(0).toUpperCase() + s.slice(1) : s) : raw;
}

const capital = s => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);

function firstMatch(rules, title, details, pick) {
  for (const text of [title, details]) for (const rule of rules) if (rule[rule.length - 1].test(String(text || ''))) {
    if (rule[rule.length - 1].source !== '.') return pick(rule);
  }
  return pick(rules[rules.length - 1]);
}
// T-1283: a lean row (leanItem below) carries what the details decided, computed once from the full row
export const areaOf = row => row.derived ? row.derived.area : firstMatch(AREAS, row.title, row.scope, r => r[0]);
export const goalOf = row => row.derived ? row.derived.goal : firstMatch(GOALS, row.title, row.scope, r => r[0]);

/** The lead's recommendation written in the ticket ("Recommend: renew now"), or its options; '' when none. */
export function recommendation(row) {
  if (row.derived) return row.derived.recommendation;
  const text = [row.title, row.scope, row.reported_status].filter(Boolean).join(' \n ');
  const rec = text.match(/\brecommend(?:ation|ed|s)?\b\s*[:,-]?\s*([^.;|\n]+)/i);
  if (rec) return capital(plainTitle(rec[1]));
  const opts = text.match(/\boptions?\s*:\s*([^|\n]+?)(?:\.\s|\.?$)/i);
  return opts ? `Options: ${capital(plainTitle(opts[1]))}` : '';
}

const OPEN_STATES = new Set(['TODO', 'UNKNOWN', 'IN PROGRESS', 'BLOCKED', 'IN REVIEW', 'READY TO DEPLOY']);
const isTask = row => row.category === 'TASK' || row.category === 'REVIEW';
const ownerIsUser = row => /^user\b/i.test(String(row.owner || '').trim());
const waitsOnOwner = row => /\b(owner|user)\s+(decides|decision|call|to decide|approval|approves|to approve|action)\b|\bneeds (the )?(owner|user)\b|\bawaiting (the )?(owner|user)\b/i.test(String(row.reported_status || ''));
const looksLive = row => /\b(deployed|live)\b/i.test(row.reported_status || '') && !/next release|not (yet )?deployed|undeployed|before deploy/i.test(row.reported_status || '');

/** The latest day a ticket's own words name (the age fallback when no stage date is recorded). */
const textDay = (row, now) => latestDate([row.title, row.reported_status, row.scope].join(' \n '), now);

/** The words the All tickets search looks in (one rule for the page's own filter and the board read's ?q= search). */
export const searchText = row => `${row.id} ${row.title} ${plainTitle(row.title)} ${row.scope || ''} ${row.reported_status}`.toLowerCase();

/**
 * T-1283 (the Development page moved 463 KB in its first 10 s, 1.1 of the board's 1.7 MB being the tickets' details):
 * the list row without its `scope`. What the view derives from the details (area, goal, the lead's recommendation and
 * the latest day the text names) is computed here from the FULL row and carried in `derived`, so boardView reads the
 * same panels, groups and ages from a lean row; the ticket drawer and the search read the details on demand
 * (app/api/development/board: ?ticket=, ?q=). `now` is the reading time (the day cap of latestDate).
 */
export function leanItem(row, now) {
  const {scope, ...rest} = row;
  return {...rest, has_details: Boolean(scope), derived: {area: areaOf(row), goal: goalOf(row), recommendation: recommendation(row), text_day: textDay(row, now)}};
}

/** One row with everything the view shows (stage, ages, area, goal, plain words). */
export function viewRow(row, now) {
  const stage = STAGE_OF[row.state] || null;
  const recorded = stage ? recordedDay((row.dates || {})[STAGE_DATE[stage]]) : null;
  const day = recorded ?? (row.derived ? row.derived.text_day : textDay(row, now));
  const dateSource = recorded !== null ? 'recorded' : day !== null ? 'ticket text' : null;
  const days = daysSince(day, now);
  const stageLabel = (STAGES.find(s => s.id === stage) || {}).label;
  const limit = stage ? VIEW.stuckDays[stage] : undefined;
  return {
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

const byAgeDesc = (a, b) => (b.days ?? -1) - (a.days ?? -1);
const byNewest = (a, b) => (a.days ?? 1e9) - (b.days ?? 1e9);
const stuckFirst = (a, b) => Number(b.stuck) - Number(a.stuck) || byAgeDesc(a, b);

/** Items grouped by a key in a fixed order; empty groups dropped. */
function groupBy(items, key, order) {
  const groups = order.map(name => ({name, items: items.filter(item => item[key] === name)}));
  return groups.filter(g => g.items.length);
}
const AREA_ORDER = ['Desk', 'Charts', 'Options', 'Backtest', 'Trades', 'System', 'Data'];

/**
 * The whole view of the board at `now` (epoch ms): the four "for you" panels, the flow and the goal groups.
 * `items` is GET /development/board items.
 */
export function boardView(items, now) {
  const rows = (items || []).map(row => viewRow(row, now));
  const tasks = rows.filter(r => isTask(r.raw) && r.stage);
  const decisions = rows.filter(r => r.raw.category === 'DECISION' && !/^(decided|superseded|dropped|done|withdrawn)\b/i.test(String(r.raw.reported_status || '').trim()));

  const waitingTasks = tasks.filter(r => r.stage !== 'live' && OPEN_STATES.has(r.state) && (ownerIsUser(r.raw) || waitsOnOwner(r.raw)));
  const waiting = [...decisions, ...waitingTasks].map(r => ({...r,
    title: capital(plainTitle(String(r.raw.title || '').replace(/^\s*decide\s*:\s*/i, ''))),
    kind: r.raw.category === 'DECISION' || /^\s*decide\b|\bdecid|\bowner call\b|\bapprov/i.test(`${r.raw.title} ${r.raw.reported_status}`) ? 'Decision'
      : /\b(verify|check|look|test|try)\b/i.test(r.raw.title || '') ? 'Check' : 'Action',
    recommendation: recommendation(r.raw),
  })).sort((a, b) => Number(b.kind === 'Decision') - Number(a.kind === 'Decision') || byAgeDesc(a, b));

  const changed = tasks.filter(r => r.stage === 'live' && r.days !== null && r.days <= VIEW.recentDays).sort(byNewest);
  const release = tasks.filter(r => r.stage === 'built').sort((a, b) => Number(a.live) - Number(b.live) || byAgeDesc(a, b));
  const building = tasks.filter(r => r.stage === 'building').sort(stuckFirst);

  const flow = STAGES.map(stage => {
    const inStage = tasks.filter(r => r.stage === stage.id);
    const dated = inStage.filter(r => r.days !== null).sort(byAgeDesc);
    return {...stage, count: inStage.length, stuck: inStage.filter(r => r.stuck).length,
      oldest: dated[0] ? dated[0].days : null, oldestTitle: dated[0] ? dated[0].title : '',
      stuckAfter: VIEW.stuckDays[stage.id] ?? null};
  });

  const goals = GOALS.map(([name, about]) => {
    const all = tasks.filter(r => r.goal === name);
    const open = all.filter(r => r.stage !== 'live').sort(stuckFirst);
    return {name, about, total: all.length, open, stuck: open.filter(r => r.stuck).length,
      counts: Object.fromEntries(STAGES.map(s => [s.id, all.filter(r => r.stage === s.id).length])),
      recent: all.filter(r => r.stage === 'live' && r.days !== null && r.days <= VIEW.recentDays).length};
  }).filter(g => g.total).sort((a, b) => b.stuck - a.stuck || b.open.length - a.open.length);

  return {
    rows, tasks, flow, goals, waiting,
    changed: groupBy(changed, 'area', AREA_ORDER),
    changedCount: changed.length,
    release: groupBy(release, 'area', AREA_ORDER),
    releaseCount: release.length, releaseLive: release.filter(r => r.live).length,
    building,
  };
}
