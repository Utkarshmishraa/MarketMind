// (owner 30 Oct night: "user should look at the screen and understand what has to be done ... club them,
// show similar details in the same places"); 
// System › Health, the answers to the owner's questions grouped by what the trader cares about (HEALTH_AREAS): Trading
// readiness (Kite login, F&O ban list, session calendar, today's data, market data, the start-of-day cash read),
// Automation (nightly jobs, services, the session recorder; restored the checks had dropped), Safety
// (backups, incidents). The AI is its own page (/ai, T-3409). The readiness items are the server's (core/ideas/header_facts.py, served on the operations
// board as header.readiness, read through lib/readiness.ts): their level and words are shown as served, never re-judged
// here; a board without them (an older decisions service during a deploy) gives one "Not checked" item. Backups and
// incidents are not readiness checks and come from the storage view and the board's own sections. Every item has
// a level (act now / watch / info), a short `state` for the glance row, the full
// sentence `text` for the drawer, and - only when it is not fine - one `todo` line with its `action` (log in, load the ban list, or the tab where
// it is fixed). Details live on Kite and accounts, Setup (the stores) or a card of this page (the jobs); Health
// links there and never repeats them. Pure (unit-tested in tests/t2445-health-summary.test.js,
// tests/t2492-health-areas.test.js). A read that did not answer is said plainly ("could not check"), never shown as fine.
import {istClock, istClockLabel} from '@/lib/ist-format';
import {readinessWords} from '@/lib/readiness';
import {sessionVerdict} from './readiness-stages';
import {plainText} from '@/lib/plain-words';
import {overallParts, serviceCards, serviceFine} from './system-screens';
import {sessionDayEra, sessionDayLine} from '@/lib/session-phase';

const rec = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : {});
const list = v => (Array.isArray(v) ? v : []);
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const up = v => String(v || '').toUpperCase();

/** The items' reading order inside one urgency level ('readiness' = the one "Not checked" item of an older board). */
export const HEALTH_ITEMS = Object.freeze(['readiness', 'kite', 'ban', 'cal', 'data', 'market', 'cash', 'jobs', 'services', 'rec', 'machine', 'backups',
  'incidents']);
/** The chip word of each level (the same words on every item). */
export const LEVEL_WORDS = Object.freeze({act: 'Act now', watch: 'Watch', info: 'Fine', unknown: 'Could not check'});
/** Where each item's details live (Kite and accounts, Setup, or a card of this page: #card-id); Health links there
 *  instead of repeating them. */
export const DETAIL_LINKS = Object.freeze({
  kite: ['/system?view=kite', 'Kite and accounts'],
  ban: ['/system#ban', 'F&O ban list'],
  cal: ['/home', 'Home events'],
  cash: ['/system?view=kite', 'Kite and accounts'],
  jobs: ['/system#jobs-chain', 'Jobs'],
  backups: ['/system#storage-act', 'Storage'],
});
/**
 * The readiness areas of the Health page, in reading order (watch: Trading readiness, Automation; info: Safety). An
 * item that needs fixing is drawn in the Needs fixing card instead of its area. `links` are where the details are.
 */
export const HEALTH_AREAS = Object.freeze([
  {id: 'trading', title: 'Trading readiness', items: ['readiness', 'kite', 'ban', 'cal', 'data', 'market', 'cash'], kpi: 'Ready',
    links: [['/system?view=kite', 'Kite and accounts'], ['/system#jobs-chain', 'Jobs']]},
  {id: 'automation', title: 'Automation', items: ['jobs', 'services', 'rec', 'machine'], kpi: 'Running',
    links: [['/system#jobs-chain', 'Jobs']]},
  {id: 'safety', title: 'Safety', items: ['backups', 'incidents'], kpi: 'Safe',
    links: [['/system#storage-act', 'Storage']]},
]);
/** The short name of each item (the KPI's change line names the item that is not fine; <= 12 characters). */
export const SHORT = Object.freeze({readiness: 'Readiness', kite: 'Kite login', ban: 'Ban list', cal: 'Calendar', data: 'Data',
  market: 'Market data', cash: 'Cash read', rec: 'Recorder', machine: 'Memory', jobs: 'Jobs', services: 'Services', backups: 'Backups', incidents: 'Incidents'});

/** An action: `login` (Kite's login page), `ban` (the ban-list fixes in the drawer) or `link` (the tab that fixes it). */
const go = id => (DETAIL_LINKS[id] ? {kind: 'link', href: DETAIL_LINKS[id][0], label: `Open ${DETAIL_LINKS[id][1]}`} : null);
const ON_HEALTH = 'the service cards on this tab say which part is down';
// `hint` = the row's tooltip: the sentence, except where the sentence carries raw text (an incident's watchdog title)
const item = (id, title, level, state, text, {todo = null, meta = '', action = null, sub = '', lines = [], figure = null, hint = null} = {}) => ({id, title, level,
  urgency: level === 'unknown' ? 'watch' : level, word: LEVEL_WORDS[level], state, meta, text, hint: hint || text, sub, lines, figure, short: SHORT[id],
  todo: level === 'info' ? null : todo, action: level === 'info' ? null : action, link: DETAIL_LINKS[id] || null});
/** A read that did not answer: watch, said plainly, with what to do. */
const notChecked = (id, title, what) => item(id, title, 'unknown', 'Could not check', `Could not check: ${what} did not answer.`,
  {todo: `Reload the page in a minute; if it stays, ${ON_HEALTH}.`, action: null});
const reading = (id, title, what) => item(id, title, 'info', 'Checking…', `Reading ${what}…`);

const dayWord = iso => {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso || ''));
  if (!m) return 'the last session';
  const d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3], 12));
  return d.toLocaleDateString('en-GB', {weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC'});
};

// ── the readiness items (the server's answer, header.readiness) ────────────────────────────────────────────────────
/** The fix of a served item that is not fine: the Kite login, the ban-list fixes, else the tab of its fix_href. */
const FIXES = Object.freeze({
  kite: {todo: 'Log in now (live PC only).', action: {kind: 'login', label: 'Log in on Kite'}},
  ban: {todo: 'Retry the NSE fetch, or paste NSE’s list for today.', action: {kind: 'ban', label: 'Fix the ban list'}},
  cal: {todo: 'Check holiday calendar coverage in Jobs.', action: {kind: 'link', href: '/system#jobs-chain', label: 'Open Jobs'}},
  data: {todo: 'Check Data collection for missing ticks or bars.', action: null},
  market: {todo: 'Check Data collection for stale or missing market data.', action: null},
  cash: {todo: 'Log in to Kite; the cash is read on the next request.', action: {kind: 'login', label: 'Log in on Kite'}},
  rec: {todo: 'Start the session recorder by hand (the operations guide says how).', action: null},
});
const TAB_NAMES = Object.freeze({'/system?view=kite': 'Kite and accounts', '/system#jobs-chain': 'Jobs', '/system#ban': 'F&O ban list',
  '/system?view=setup': 'Settings', '/system#storage-act': 'Storage', '/system': 'Health'});

/** One served readiness item (lib/readiness.ts readinessItems) as a Health item: its level, glance (the row's short
 *  state) and words (the drawer's sentence) as served; a server without a glance gives the level word, never the
 *  sentence on the card face. */
export function readinessItem(x, figure = null) {
  const until = x.valid_until ? istClock(x.valid_until) : '';
  const tab = TAB_NAMES[x.fix_href] || 'the page that fixes it';
  const here = !x.fix_href || x.fix_href === '/system';
  const fix = FIXES[x.id] || (here ? {todo: 'Check the service cards below for details.', action: null}
    : {todo: `Open ${tab} for details.`, action: {kind: 'link', href: x.fix_href, label: `Open ${tab}`}});
  // the Kite tile follows the server's Kite state: a dev PC is never "OK", a login is OK with its end time
  const kite = x.id === 'kite' && x.level === 'info' && !figure ? {dev: {value: 'Dev PC', change: 'no login, by design'},
    connected: {value: until ? `OK until ${until}` : 'OK', change: ''}}[x.state] || null : null;
  return item(x.id, x.title, x.level, x.glance || LEVEL_WORDS[x.level], x.words, { figure: figure || kite, lines: x.lines || [], ...fix});
}

/** Picks the board cards that answer but are not fine, by the Services card's own rule (serviceFine). */
function toCheck(board) {
  const odd = new Set(serviceCards(board).filter(s => !serviceFine(s)).map(s => s.id.replace(/^svc-/, '')));
  return c => c.resting !== true && c.starting !== true && !['FAULT', 'UNAVAILABLE'].includes(up(c.health)) && odd.has(String(c.id));
}

/** The Health KPI "Services n of m up" from the board's service cards (the AI is its own page; a resting or starting
 *  one is not up, and a starting one is not down: "6 of 7 · 1 starting"). */
export function servicesFigure(board) {
  const cards = list(board?.cards).filter(c => c?.id !== 'ai');
  if (!cards.length) return null;
  const resting = cards.filter(c => c.resting === true).length;
  // the board marks a service that does not answer yet inside its start window after a restart `starting`
  const starting = cards.filter(c => c.resting !== true && c.starting === true).length;
  const down = cards.filter(c => c.resting !== true && c.starting !== true && ['FAULT', 'UNAVAILABLE'].includes(up(c.health))).length;
  // T-3961 / T-4227: a service that answers but is not fine is up, so the tile says how many to check instead of 'all up'
  const warn = cards.filter(toCheck(board)).length;
  const change = [down && `${down} down`, starting && `${starting} starting`, warn && `${warn} to check`].filter(Boolean).join(' · ');
  return {value: `${cards.length - resting - starting - down} of ${cards.length}`, change: change || (resting ? `${resting} resting` : 'all up')};
}

/**
 * T-4164 (live 19 Nov 2026: the Services tile said '6 of 7' and its popup 'All services answering'): the tile's own
 * count in a sentence, naming the services that are not answering and why (servicesFigure's groups). '' when every
 * service answers with no warning: then the readiness item's sentence stands. The readiness item counts differently (a
 * resting service is fine there), so its sentence is not said beside a count it does not match.
 */
export function servicesSentence(board) {
  const cards = list(board?.cards).filter(c => c?.id !== 'ai');
  const live = c => c.resting !== true && c.starting !== true;
  const groups = [['not answering', c => live(c) && ['FAULT', 'UNAVAILABLE'].includes(up(c.health))], ['starting after a restart', c => c.resting !== true && c.starting === true],
    ['resting, by design', c => c.resting === true], ['answering, but to check', toCheck(board)]];
  const parts = groups.map(([words, pick]) => [words, cards.filter(pick).map(c => String(c.label || c.id))]).filter(([, names]) => names.length)
    .map(([words, names]) => `${words}: ${names.join(', ')}`);
  const fig = servicesFigure(board);
  return fig && parts.length ? `${fig.value} services are answering; ${parts.join('; ')}.` : '';
}

/** The Health KPI "Tonight's jobs n of m" from the after-close chain (batch-health `chain`); null before it ran. */
export function jobsFigure(batch) {
  const chain = rec(batch?.chain);
  const jobs = list(chain.jobs);
  if (!jobs.length) return batch ? {value: 'Not run', change: 'after close'} : null;
  const counts = rec(chain.counts);
  const ok = num(counts.ok) ?? jobs.filter(j => /^(SUCCESS|OK)/.test(up(j.status))).length;
  // System 14 Nov ("50 of 50" beside "51 done" and a failed job): a failed job is named, with succeeded / failed / done
  const failedNames = jobs.filter(j => ['FAILED', 'TIMEOUT'].includes(up(j.status))).map(j => String(j.job || j.name || 'a job'));
  const failed = num(counts.failed) ?? failedNames.length;
  if (!failed) return {value: `${ok} of ${jobs.length}`, change: dayWord(chain.session)};
  const done = jobs.length - (num(counts.not_run) ?? 0) - (num(counts.waiting) ?? 0);
  return {value: `${failed} failed`, change: failedNames.length === 1 ? failedNames[0] : `${ok} succeeded`,
    help: `${ok} succeeded · ${failed} failed${failedNames.length ? ` (${failedNames.join(', ')})` : ''} · ${done} of ${jobs.length} done · ${dayWord(chain.session)}`};
}

/**
 * The readiness items of the board (board.header.readiness) as Health items; one "Not checked" item when the board has
 * none (never a verdict of our own). `batch` only adds the jobs KPI figure.
 */
export function readinessHealthItems({board, boardFailed = false, batch = null}) {
  if (!board) return [boardFailed ? notChecked('readiness', 'Readiness checks', 'the operations board') : reading('readiness', 'Readiness checks', 'the readiness checks')];
  const words = readinessWords(rec(board.header).readiness);
  if (words.state === 'unknown') {
    return [item('readiness', 'Readiness checks', 'unknown', 'Not checked', words.title.replace(/ Opens System › Health\.$/, ''),
      {todo: `Reload the page in a minute; if it stays, ${ON_HEALTH}.`, action: null})];
  }
  const said = servicesSentence(board);   // T-4164: the Services tile's popup says the tile's own count
  const figures = {services: said ? {...servicesFigure(board), own: true, help: said} : servicesFigure(board), jobs: jobsFigure(batch)};
  return words.items.map(x => readinessItem(x, figures[x.id] || null));
}

// ── incidents ───────────────────────────────────────────────────────────────────────────────────────────────
/**
 * one incident title in plain words for the main view. The watchdog's title is technical ("ai: recreated
 * (container recreated by a deploy or compose up: image marketmind/ai:prod, new container 999626a0cd53, ...)"; parts
 * joined by "; "): the first part's service by its board label and the first clause of its reason, then "+n more".
 * The full title stays in the drawer.
 */
export function plainIncident(title, labels = {}) {
  const parts = String(title || '').split(/;\s+/).map(s => s.trim()).filter(Boolean);
  if (!parts.length) return 'Incident';
  const m = /^([\w.-]+):\s*([^()]*?)\s*(?:\((.*))?$/.exec(parts[0]);
  let head = parts[0];
  if (m) {
    const svc = labels[m[1]] || m[1].replace(/[-_]/g, ' ').replace(/^\w/, c => c.toUpperCase());
    const why = String(m[3] || '').split(/[:,(]/)[0].replace(/\)+\s*$/, '').replace(/^container\s+/i, '').trim();
    head = `${svc}: ${why || m[2] || 'incident'}`;
  }
  const more = parts.length > 1 ? ` · +${parts.length - 1} more` : '';
  return `${plainText(head)}${more}`;
}

export function incidentsItem({board, boardFailed = false}) {
  const title = 'Incidents';
  if (!board) return boardFailed ? notChecked('incidents', title, 'the operations board') : reading('incidents', title, 'today’s incidents');
  const inc = rec(rec(board.header).incidents_today);
  const count = num(inc.count);
  const human = num(inc.needs_human) || 0;
  if (count === null) return item('incidents', title, 'unknown', 'Could not check', 'Could not check: the board has no incident count.', {todo: `Reload the page in a minute; if it stays, ${ON_HEALTH}.`, action: null});
  const latest = list(inc.latest)[0];
  const labels = Object.fromEntries(list(board.cards).map(c => [c?.id, c?.label || c?.id]));
  const at = latest ? istClock(latest.at) : '';
  const sub = latest ? `${at ? `${at} ` : ''}${plainIncident(latest.title, labels)}` : '';
  const last = latest ? ` Latest${istClockLabel(latest.at) ? ` ${istClockLabel(latest.at)}` : ''}: ${plainText(String(latest.title || 'incident'))}.` : '';
  const meta = at ? `newest ${at}` : '';
  if (human) {
    return item('incidents', title, 'act', `${human} need${human === 1 ? 's' : ''} you`, `${human} open incident${human === 1 ? ' needs' : 's need'} you (the watchdog stopped retrying).${last}`,
      {meta, sub, hint: `${human} open incident${human === 1 ? ' needs' : 's need'} you · ${sub}`, todo: 'Read what failed, then restart the service from its card on this tab.', action: null});
  }
  if (count) return item('incidents', title, 'info', `${count} handled`, `${count} today, all handled by the watchdog; none needs you.${last}`,
    {meta, sub, hint: `${count} today, all handled by the watchdog · ${sub}`});
  return item('incidents', title, 'info', 'None today', 'None today.');
}

// ── backups ─────────────────────────────────────────────────────────────────────────────────────────────────
export function backupsItem({storage, storageFailed = false}) {
  const title = 'Backups';
  if (!storage) return storageFailed ? notChecked('backups', title, 'the storage view') : reading('backups', title, 'the backups');
  const backups = list(storage.backups);
  if (!backups.length) return item('backups', title, 'watch', 'None recorded', 'No backup result was recorded.', {todo: 'Open Storage to see which copy has never run.', action: go('backups')});
  const bad = backups.filter(b => b.level !== 'ok');
  const meta = `${backups.length - bad.length} of ${backups.length} current`;
  // UI refinement S8: one plain figure, "1 of 4 OK"; what to check is the tile's tooltip and the Backups card
  const figure = {value: `${backups.length - bad.length} of ${backups.length} OK`, change: '', help: bad.length ? `${bad.length} to check.` : 'All current.'};
  const line = b => `${b.name}${b.word ? ` ${String(b.word).toLowerCase()}` : ''}${b.why ? ` (${plainText(b.why)})` : ''}`;
  const short = b => `${b.name}${b.word ? ` ${String(b.word).toLowerCase()}` : ''}`;
  const acts = bad.filter(b => b.level === 'act');
  if (acts.length) {
    return item('backups', title, 'act', `${acts.length} failed`, `${bad.map(line).join('; ')}.`,
      {meta, figure, sub: bad.map(short).join(', '), todo: 'Storage names the copy that failed and the command that runs it again.', action: go('backups')});
  }
  if (bad.length) {
    return item('backups', title, 'watch', `${bad.length} to check`, `${bad.map(line).join('; ')}.`,
      {meta, figure, sub: bad.map(short).join(', '), todo: 'Open Storage to see why; the other copies are current.', action: go('backups')});
  }
  return item('backups', title, 'info', 'All current', `All ${backups.length} kinds of backup are current.`, {meta, figure});
}

// ── the screen ──────────────────────────────────────────────────────────────────────────────────────────────
const RANK = {act: 0, watch: 1, info: 2};

/**
 * Every item, ranked act now, watch, info (within a level HEALTH_ITEMS order), and the counts.
 * Inputs are the read bodies: undefined/null while not read; the `failed` flags say a read did not answer. The readiness
 * items are the board's header.readiness as served; `batch` (batch-health) only adds the jobs KPI figure.
 */
export function healthSummary({board, batch, storage, failed = {}, session = null, schedule = null}) {
  // the session calendar item says today's session times first, from the session answer's schedule
  const times = sessionDayLine(sessionDayEra(session?.schedule, schedule));
  const items = [
    ...readinessHealthItems({board, boardFailed: failed.board, batch}).map(x => (x.id === 'cal' && times ? {...x, lines: [times, ...(x.lines || [])]} : x)),
    backupsItem({storage, storageFailed: failed.storage}),
    incidentsItem({board, boardFailed: failed.board}),
  ];
  const at = x => HEALTH_ITEMS.indexOf(x.id);
  const ranked = [...items].sort((a, b) => RANK[a.urgency] - RANK[b.urgency] || at(a) - at(b));
  const act = items.filter(x => x.urgency === 'act').length;
  const watch = items.filter(x => x.urgency === 'watch').length;
  return {items: ranked, act, watch, fine: items.length - act - watch, tone: act ? 'crit' : watch ? 'act' : 'ok', board: board || null,
    storageAt: storage?.measured_at || null};   // T-4139: the Backups tile's read time
}

const levelOf = items => (items.some(x => x.urgency === 'act') ? 'act' : items.some(x => x.urgency === 'watch') ? 'watch' : 'info');

/**
 * the items grouped into HEALTH_AREAS, in the design's fixed order (Trading readiness, Automation,
 * Safety). An item that needs fixing (act now) is drawn in the Needs fixing card, not in its area (`moved` = how
 * many); each area lists its watch items first (with what to do), then the fine ones.
 */
export function healthAreas(summary) {
  const byId = Object.fromEntries(summary.items.map(x => [x.id, x]));
  return HEALTH_AREAS.map(a => {
    const all = a.items.map(id => byId[id]).filter(Boolean);
    const shown = all.filter(x => x.urgency !== 'act');
    const needs = shown.filter(x => x.urgency === 'watch');
    const fine = shown.filter(x => x.urgency === 'info');
    return {id: a.id, title: a.title, level: levelOf(all), items: [...needs, ...fine], all, needs, fine: fine.length,
      moved: all.length - shown.length, links: a.links, kpi: a.kpi};
  });
}

const TRADING = new Set(HEALTH_AREAS.find(a => a.id === 'trading').items);

/** The staged readiness's stop (T-3509, the server's `readiness` part body): the stage that is not ready, or null. */
function stageStop(stages) {
  const o = stages?.overall;
  if (!o || o.ready || !o.blocked_by) return null;
  const s = list(stages.stages).find(x => x.id === o.blocked_by);
  return s ? {id: 'stages', title: s.title, state: s.glance || '', text: `${s.title}: ${s.glance}`, todo: s.words || null, act: s.level === 'act'} : null;
}

/** The stages that are not fine while the staged readiness is ready overall (to watch, never a stop), as reasons. */
function stagesToWatch(stages) {
  if (stages?.overall?.ready !== true) return [];
  return list(stages.stages).filter(s => s && s.ok === false).map(s => ({id: `stage-${s.id}`, title: s.title, state: s.glance || '',
    text: [s.title, s.glance].filter(Boolean).join(': '), todo: s.words || null}));
}

/**
 * T-4227 (live 19 Nov 2026: 'Ready to trade: every stage ready' beside the Overall tile 'Slow'): a board that is not OK
 * (slow or faulting parts) is a reason to trade with care, named like any other: {id, title, state, text}; null when the
 * board says OK or says nothing.
 */
function overallReason(board) {
  const overall = String(board?.header?.overall || '').toUpperCase();
  if (!['DEGRADED', 'FAULT'].includes(overall)) return null;
  const {names} = overallParts(board);
  const word = overall === 'FAULT' ? 'Fault' : 'Slow';
  const state = names.length ? `${word}: ${names.join(', ')}` : word;
  return {id: 'overall', title: 'Overall', state, short: 'Overall', text: `Overall: ${state}`,
    todo: 'The Overall tile and the Services card name the parts and what is slow.'};
}

/**
 * T-3961 (live 19 Nov 2026: the tile 'Ready · every stage ready' beside the card 'Safe to trade? Yes, with care' and
 * 'Needs fixing: Backups 1 failed'): THE one verdict of System › Health. The Safe to trade card (safe-verdict.js), the
 * Ready to trade tile and the Session stages card (readiness-stages.js sessionVerdict) all word this one object, so they
 * cannot disagree. Nothing is re-judged: the server's readiness verdict (header.readiness), the staged readiness's stop
 * (`stages` = the readiness part body, null when not read) and the Health items' own levels, in this order:
 *   no       a stage needs fixing now, the readiness verdict says fix, or a Trading readiness item needs fixing
 *   unknown  the readiness verdict was not served
 *   care     anything else needs fixing (a failed backup), a Trading readiness item is to watch, a stage is not ready
 *            yet, or a stage is to watch while the stages are ready overall
 *   yes      none of these
 * -> {state, list (what makes it so: the stopping stage first, then act-now, then watch, then the stages to watch),
 *     names: [{name, state}]}. Pure.
 */
export function healthVerdict(summary, stages = null) {
  const items = list(summary?.items);
  const served = readinessWords(summary?.board?.header?.readiness);
  const act = items.filter(x => x.urgency === 'act');
  const watch = items.filter(x => x.urgency === 'watch' && TRADING.has(x.id));
  const stop = stageStop(stages);
  const slowOverall = overallReason(summary?.board);
  const reasons = [...(stop ? [stop] : []), ...act, ...watch, ...stagesToWatch(stages), ...(slowOverall ? [slowOverall] : [])];
  const state = stop?.act ? 'no' : served.state === 'unknown' ? 'unknown'
    : served.state === 'fix' || act.some(x => TRADING.has(x.id)) ? 'no' : reasons.length ? 'care' : 'yes';
  return {state, list: reasons, names: reasons.map(x => ({name: x.short || x.title, state: x.state || ''}))};
}

/** the Needs fixing card's items (every act-now item, HEALTH_ITEMS order), each with its fix in the drawer. */
export const needsFixing = summary => summary.items.filter(x => x.urgency === 'act');

/**
 * the Health KPI strip: Ready to trade · Kite (good until) · Services (n of m up) · Tonight's jobs (n of m) · Backups.
 * Loading until the page has placed its cards. Spec row S5 (owner 16 Nov 2026): the Ready to trade tile computes no
 * verdict of its own: it shows readiness-stages.js sessionVerdict over the server's staged readiness (`stages` = the
 * readiness part {body, reason}), the same object the Session stages card shows, with the failing stage named.
 */
export function healthKpis(summary, ready = true, stages = null) {
  const source = 'System › Health items';
  const TONE = {act: 'crit', watch: 'act', unknown: 'act', info: 'ok'};
  const ids = [['ready', 'Ready to trade'], ['kite', 'Kite'], ['services', 'Services'], ['jobs', 'Tonight’s jobs'], ['backups', 'Backups']];
  if (!ready) return ids.map(([id, label]) => ({id, label, value: null, loading: true, source}));
  const byId = Object.fromEntries(summary.items.map(x => [x.id, x]));
  // T-3961: the one verdict (healthVerdict), in the tile's words
  const verdict = sessionVerdict(stages?.body || null, {reason: stages?.reason || '', verdict: healthVerdict(summary, stages?.body || null)});
  // T-3961: the tile's popup said 'As of: Time not known'; the staged readiness carries its own time
  // T-4139: every tile carries the time its read was computed (the status board's, the storage measure's for Backups),
  // so no popup says 'As of: time not known'. A state of the system, not a market value: no closed-market age.
  const at = time => (time ? {asOf: time, closed: false} : {});
  const boardAt = summary.board?.computed_at || null;
  const readyKpi = {id: 'ready', label: 'Ready to trade', state: verdict.tone, value: verdict.value, change: verdict.change,
    help: verdict.help, source: 'System › Health › Session stages', ...at(stages?.body?.as_of || boardAt)};
  const SOURCES = {kite: 'The status board: the Kite login reading', services: 'The status board: each service’s health check',
    jobs: 'The job scheduler’s record of tonight’s jobs', backups: 'The storage measure: each backup’s last result'};
  const tile = (id, label) => {
    const x = byId[id];
    if (!x) return {id, label, value: null, loading: !summary.board, reason: summary.board ? 'not in the server\'s readiness answer' : undefined, source};
    const fig = x.figure;
    const value = fig ? fig.value : x.word;
    const change = fig ? fig.change : '';
    return {id, label, value, change: String(change || '').length <= 20 ? change : '', state: TONE[x.level] || 'info',
      help: [fig?.own ? null : x.text, fig?.help].filter(Boolean).join(' '), source: SOURCES[id] || source, ...at(id === 'backups' ? summary.storageAt || null : boardAt)};
  };
  return [readyKpi, tile('kite', 'Kite'), tile('services', 'Services'), tile('jobs', 'Tonight’s jobs'), tile('backups', 'Backups')];
}

/** The login notice the Kite flow leaves on return (/system?kite_error=..., set by the broker controller). */
export function loginNotice(search) {
  const code = new URLSearchParams(search || '').get('kite_error');
  if (code === 'no_saved_key') return 'Saved API key not found: save the key and secret on Kite and accounts (step 1), then log in.';
  if (code) return 'Could not open Kite login. Check that the MarketMind server is running, then try again.';
  return '';
}
