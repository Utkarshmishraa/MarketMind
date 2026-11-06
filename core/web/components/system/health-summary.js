// T-2445 / T-2492 (owner 30 Oct night: "user should look at the screen and understand what has to be done ... club them,
// show similar details in the same places"); T-2507 / T-2509 W (design 8.1: one readiness answer, computed on the server):
// System › Health, the answers to the owner's questions grouped by what the trader cares about (HEALTH_AREAS): Trading
// readiness (Kite login, F&O ban list, session calendar, today's data, market data, the start-of-day cash read),
// Automation (nightly jobs, services, the session recorder; T-2514 restored the checks T-2509 W had dropped), Safety
// (backups, incidents) and AI. The readiness items are the server's (core/ideas/header_facts.py, served on the operations
// board as header.readiness, read through lib/readiness.js): their level and words are shown as served, never re-judged
// here; a board without them (an older decisions service during a deploy) gives one "Not checked" item. Backups,
// incidents and AI are not readiness checks and come from the storage view and the board's own sections. Every item has
// a level (act now / watch / info, T-1473), a short `state` for the glance row (T-2532: the server's `glance`), the full
// sentence `text` for the drawer, and - only when it is not fine - one `todo` line with its `action` (log in, load the ban list, or the tab where
// it is fixed). Details live one level down (Kite and accounts, Services and jobs, Storage and settings, AI); Health
// links there and never repeats them. Pure (unit-tested in tests/t2445-health-summary.test.js,
// tests/t2492-health-areas.test.js). A read that did not answer is said plainly ("could not check"), never shown as fine.
import {aiStatus} from '@/components/ai/model';
import {istClock, istClockLabel} from '@/lib/ist-format';
import {readinessWords} from '@/lib/readiness';
import {plainText} from '@/lib/plain-words';
import {sessionDayEra, sessionDayLine} from '@/lib/session-phase';

const rec = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : {});
const list = v => (Array.isArray(v) ? v : []);
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const up = v => String(v || '').toUpperCase();

/** The items' reading order inside one urgency level ('readiness' = the one "Not checked" item of an older board). */
export const HEALTH_ITEMS = Object.freeze(['readiness', 'kite', 'ban', 'cal', 'data', 'market', 'cash', 'jobs', 'services', 'rec', 'backups',
  'incidents', 'ai']);
/** The chip word of each level (the same words on every item). */
export const LEVEL_WORDS = Object.freeze({act: 'Act now', watch: 'Watch', info: 'Fine', unknown: 'Could not check'});
/** Where each item's details live (the technical tabs one level down); Health links there instead of repeating them. */
export const DETAIL_LINKS = Object.freeze({
  readiness: ['/system?view=services', 'Services and jobs'],
  kite: ['/system?view=kite', 'Kite and accounts'],
  ban: ['/system?view=services', 'Services and jobs'],
  cal: ['/dashboard', 'Dashboard events'],
  data: ['/system?view=services', 'Services and jobs'],
  market: ['/system?view=services', 'Services and jobs'],
  cash: ['/system?view=kite', 'Kite and accounts'],
  rec: ['/system?view=services', 'Services and jobs'],
  services: ['/system?view=services', 'Services and jobs'],
  incidents: ['/system?view=services', 'Services and jobs'],
  jobs: ['/system?view=services', 'Services and jobs'],
  backups: ['/system?view=storage', 'Storage and settings'],
  ai: ['/system?tab=ai', 'AI'],
});
/**
 * T-2492 / T-2507 (design 8.2): the areas of the Health screen, in reading order (watch: Trading readiness, Automation;
 * info: Safety, AI). An item that needs fixing is drawn in the Needs fixing card instead of its area. `kpi` is the area's
 * word when everything in it is fine; `links` are the technical tabs of the area (the card's foot).
 */
export const HEALTH_AREAS = Object.freeze([
  {id: 'trading', title: 'Trading readiness', items: ['readiness', 'kite', 'ban', 'cal', 'data', 'market', 'cash'], kpi: 'Ready',
    links: [['/system?view=kite', 'Kite and accounts'], ['/system?view=services', 'Services and jobs']]},
  {id: 'automation', title: 'Automation', items: ['jobs', 'services', 'rec'], kpi: 'Running',
    links: [['/system?view=services', 'Services and jobs']]},
  {id: 'safety', title: 'Safety', items: ['backups', 'incidents'], kpi: 'Safe',
    links: [['/system?view=storage', 'Storage and settings'], ['/system?view=services', 'Services and jobs']]},
  {id: 'ai', title: 'AI', items: ['ai'], kpi: null, links: [['/system?tab=ai', 'AI']]},
]);
/** The short name of each item (the KPI's change line names the item that is not fine; <= 12 characters). */
export const SHORT = Object.freeze({readiness: 'Readiness', kite: 'Kite login', ban: 'Ban list', cal: 'Calendar', data: 'Data',
  market: 'Market data', cash: 'Cash read', rec: 'Recorder', jobs: 'Jobs', services: 'Services', backups: 'Backups', incidents: 'Incidents', ai: 'AI'});

/** An action: `login` (Kite's login page), `ban` (the ban-list fixes in the drawer) or `link` (the tab that fixes it). */
const go = id => ({kind: 'link', href: DETAIL_LINKS[id][0], label: `Open ${DETAIL_LINKS[id][1]}`});
// `hint` = the row's tooltip (T-2532): the sentence, except where the sentence carries raw text (an incident's watchdog title)
const item = (id, title, level, state, text, {todo = null, meta = '', action = null, sub = '', lines = [], figure = null, hint = null} = {}) => ({id, title, level,
  urgency: level === 'unknown' ? 'watch' : level, word: LEVEL_WORDS[level], state, meta, text, hint: hint || text, sub, lines, figure, short: SHORT[id],
  todo: level === 'info' ? null : todo, action: level === 'info' ? null : action, link: DETAIL_LINKS[id] || null});
/** A read that did not answer: watch, said plainly, with what to do. */
const notChecked = (id, title, what) => item(id, title, 'unknown', 'Could not check', `Could not check: ${what} did not answer.`,
  {todo: 'Reload the page in a minute; if it stays, open Services and jobs.', action: go('services')});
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
  cash: {todo: 'Log in to Kite; the cash is read on the next request.', action: {kind: 'login', label: 'Log in on Kite'}},
  rec: {todo: 'Start it by hand (docs/OPERATIONS.md section 7a).', action: {kind: 'link', href: '/system?view=services', label: 'Open Services and jobs'}},
});
const TAB_NAMES = Object.freeze({'/system?view=kite': 'Kite and accounts', '/system?view=services': 'Services and jobs',
  '/system?view=storage': 'Storage and settings', '/system?tab=ai': 'AI'});

/** One served readiness item (lib/readiness.js readinessItems) as a Health item: its level, glance (the row's short
 *  state, T-2532) and words (the drawer's sentence) as served; a server without a glance gives the level word, never the
 *  sentence on the card face. */
export function readinessItem(x, figure = null) {
  const until = x.valid_until ? istClock(x.valid_until) : '';
  const tab = TAB_NAMES[x.fix_href] || 'the page that fixes it';
  const fix = FIXES[x.id] || {todo: `Open ${tab}: it says what to fix.`, action: {kind: 'link', href: x.fix_href, label: `Open ${tab}`}};
  // the Kite tile follows the server's Kite state (T-2514): a dev PC is never "OK", a login is OK with its end time
  const kite = x.id === 'kite' && x.level === 'info' && !figure ? {dev: {value: 'Dev PC', change: 'no login, by design'},
    connected: {value: until ? `OK until ${until}` : 'OK', change: ''}}[x.state] || null : null;
  return item(x.id, x.title, x.level, x.glance || LEVEL_WORDS[x.level], x.words, { figure: figure || kite, lines: x.lines || [], ...fix});
}

/** The Health KPI "Services n of m up" from the board's service cards (the AI has its own item; a resting or starting
 *  one is not up, and a starting one is not down: "6 of 7 · 1 starting"). */
export function servicesFigure(board) {
  const cards = list(board?.cards).filter(c => c?.id !== 'ai');
  if (!cards.length) return null;
  const resting = cards.filter(c => c.resting === true).length;
  // T-2521: the board marks a service that does not answer yet inside its start window after a restart `starting`
  const starting = cards.filter(c => c.resting !== true && c.starting === true).length;
  const down = cards.filter(c => c.resting !== true && c.starting !== true && ['FAULT', 'UNAVAILABLE'].includes(up(c.health))).length;
  const change = [down && `${down} down`, starting && `${starting} starting`].filter(Boolean).join(' · ');
  return {value: `${cards.length - resting - starting - down} of ${cards.length}`, change: change || (resting ? `${resting} resting` : 'all up')};
}

/** The Health KPI "Tonight's jobs n of m" from the after-close chain (batch-health `chain`); null before it ran. */
export function jobsFigure(batch) {
  const chain = rec(batch?.chain);
  const jobs = list(chain.jobs);
  if (!jobs.length) return batch ? {value: 'Not run', change: 'after close'} : null;
  const ok = num(rec(chain.counts).ok) ?? jobs.filter(j => /^(SUCCESS|OK)/.test(up(j.status))).length;
  return {value: `${ok} of ${jobs.length}`, change: dayWord(chain.session)};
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
      {todo: 'Reload the page in a minute; if it stays, open Services and jobs.', action: go('readiness')})];
  }
  const figures = {services: servicesFigure(board), jobs: jobsFigure(batch)};
  return words.items.map(x => readinessItem(x, figures[x.id] || null));
}

// ── incidents ───────────────────────────────────────────────────────────────────────────────────────────────
/**
 * T-2492: one incident title in plain words for the main view. The watchdog's title is technical ("ai: recreated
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
  if (count === null) return item('incidents', title, 'unknown', 'Could not check', 'Could not check: the board has no incident count.', {todo: 'Open Services and jobs.', action: go('incidents')});
  const latest = list(inc.latest)[0];
  const labels = Object.fromEntries(list(board.cards).map(c => [c?.id, c?.label || c?.id]));
  const at = latest ? istClock(latest.at) : '';
  const sub = latest ? `${at ? `${at} ` : ''}${plainIncident(latest.title, labels)}` : '';
  const last = latest ? ` Latest${istClockLabel(latest.at) ? ` ${istClockLabel(latest.at)}` : ''}: ${plainText(String(latest.title || 'incident'))}.` : '';
  const meta = at ? `newest ${at}` : '';
  if (human) {
    return item('incidents', title, 'act', `${human} need${human === 1 ? 's' : ''} you`, `${human} open incident${human === 1 ? ' needs' : 's need'} you (the watchdog stopped retrying).${last}`,
      {meta, sub, hint: `${human} open incident${human === 1 ? ' needs' : 's need'} you · ${sub}`, todo: 'Read what failed, then restart the service on Services and jobs.', action: go('incidents')});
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
  if (!backups.length) return item('backups', title, 'watch', 'None recorded', 'No backup result was recorded.', {todo: 'Open Storage and settings to see which copy has never run.', action: go('backups')});
  const bad = backups.filter(b => b.level !== 'ok');
  const meta = `${backups.length - bad.length} of ${backups.length} current`;
  const figure = {value: `${backups.length - bad.length} of ${backups.length}`, change: bad.length ? `${bad.length} to check` : 'all current'};
  const line = b => `${b.name}${b.word ? ` ${String(b.word).toLowerCase()}` : ''}${b.why ? ` (${plainText(b.why)})` : ''}`;
  const short = b => `${b.name}${b.word ? ` ${String(b.word).toLowerCase()}` : ''}`;
  const acts = bad.filter(b => b.level === 'act');
  if (acts.length) {
    return item('backups', title, 'act', `${acts.length} failed`, `${bad.map(line).join('; ')}.`,
      {meta, figure, sub: bad.map(short).join(', '), todo: 'Storage and settings names the copy that failed and the command that runs it again.', action: go('backups')});
  }
  if (bad.length) {
    return item('backups', title, 'watch', `${bad.length} to check`, `${bad.map(line).join('; ')}.`,
      {meta, figure, sub: bad.map(short).join(', '), todo: 'Open Storage and settings to see why; the other copies are current.', action: go('backups')});
  }
  return item('backups', title, 'info', 'All current', `All ${backups.length} kinds of backup are current.`, {meta, figure});
}

// ── AI ──────────────────────────────────────────────────────────────────────────────────────────────────────
export function aiItem({board, boardFailed = false}) {
  const title = 'AI';
  if (!board) return boardFailed ? notChecked('ai', title, 'the operations board') : reading('ai', title, 'the AI status');
  const ai = board.ai || null;
  if (!ai) return item('ai', title, 'unknown', 'Could not check', 'Could not check: the board has no AI section.', {todo: 'Open the AI tab.', action: go('ai')});
  const view = aiStatus(ai, ai.fetched_at || null);
  const runtime = rec(ai.runtime);
  // T-2474 (live 30 Oct 21:17: 'Ready' while the night rest had stopped the local model runtime): Ready only when the
  // AI service answers AND its model runtime is reachable AND a text model would run; the night rest (the board's
  // night_rest, timed by the server through market_schedule) is information, any other not-ready is watch
  const overnight = rec(rec(board.header).night_rest).stack === true;
  const offOvernight = () => item('ai', title, 'info', 'Off overnight', 'AI model off overnight; it starts with the morning start.', {meta: 'starts in the morning'});
  const startTodo = {todo: 'Open the AI tab and press Start AI if you want AI answers today.', action: {kind: 'link', href: DETAIL_LINKS.ai[0], label: 'Start AI'}};
  if (view.kind === 'on') {
    const ready = up(runtime.state) === 'READY' && runtime.runtime_reachable === true && runtime.text_ready !== false;
    if (ready) {
      const loaded = list(runtime.loaded).length;
      return item('ai', title, 'info', 'Ready', loaded ? 'Ready: the local model is loaded.' : 'Ready: the AI service answers; the model loads on the first question (or in the morning warm-up).',
        {meta: loaded ? 'model loaded' : 'loads on first question'});
    }
    if (runtime.runtime_reachable !== true) {
      if (overnight) return offOvernight();
      return item('ai', title, 'watch', 'Model not running', 'The AI service answers but its local model runtime (Ollama) is not running, so questions get no answer. Trading never waits on it.',
        {todo: 'Start Ollama on this PC (the morning start does it on a trading day), then press Start AI on the AI tab.', action: startTodo.action});
    }
    return item('ai', title, 'watch', 'No model can run', 'No local model can answer questions now (none installed that handles text, or not enough free memory). Trading never waits on it.',
      {todo: 'Open the AI tab to see which model is installed and why it cannot run.', action: go('ai')});
  }
  if (view.kind === 'busy') return item('ai', title, 'info', 'Busy', `${view.text}. It answers slowly while it works.`);
  if (overnight) return offOvernight();
  // AI is never a trading gate: off is watch, never act now
  const said = plainText(view.text).replace(/\.$/, '');
  return item('ai', title, 'watch', 'Off', `${said}.${/never waits/i.test(said) ? '' : ' Trading never waits on it.'}`, startTodo);
}

// ── the screen ──────────────────────────────────────────────────────────────────────────────────────────────
const RANK = {act: 0, watch: 1, info: 2};

/**
 * Every item, ranked act now, watch, info (within a level HEALTH_ITEMS order), and the counts.
 * Inputs are the read bodies: undefined/null while not read; the `failed` flags say a read did not answer. The readiness
 * items are the board's header.readiness as served; `batch` (batch-health) only adds the jobs KPI figure.
 */
export function healthSummary({board, batch, storage, failed = {}, session = null, schedule = null}) {
  // T-2867: the session calendar item says today's session times first, from the session answer's schedule
  const times = sessionDayLine(sessionDayEra(session?.schedule, schedule));
  const items = [
    ...readinessHealthItems({board, boardFailed: failed.board, batch}).map(x => (x.id === 'cal' && times ? {...x, lines: [times, ...(x.lines || [])]} : x)),
    backupsItem({storage, storageFailed: failed.storage}),
    incidentsItem({board, boardFailed: failed.board}),
    aiItem({board, boardFailed: failed.board}),
  ];
  const at = x => HEALTH_ITEMS.indexOf(x.id);
  const ranked = [...items].sort((a, b) => RANK[a.urgency] - RANK[b.urgency] || at(a) - at(b));
  const act = items.filter(x => x.urgency === 'act').length;
  const watch = items.filter(x => x.urgency === 'watch').length;
  return {items: ranked, act, watch, fine: items.length - act - watch, tone: act ? 'crit' : watch ? 'act' : 'ok', board: board || null};
}

const levelOf = items => (items.some(x => x.urgency === 'act') ? 'act' : items.some(x => x.urgency === 'watch') ? 'watch' : 'info');

/**
 * T-2492 / T-2507: the items grouped into HEALTH_AREAS, in the design's fixed order (Trading readiness, Automation,
 * Safety, AI). An item that needs fixing (act now) is drawn in the Needs fixing card, not in its area (`moved` = how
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

/** T-2507: the Needs fixing card's items (every act-now item, HEALTH_ITEMS order), each with its fix in the drawer. */
export const needsFixing = summary => summary.items.filter(x => x.urgency === 'act');

/**
 * T-2507 (design 8.2): the Health KPI strip: Ready to trade (the server's verdict, lib/readiness.js readinessWords: the
 * header chip's) · Kite (good until) · Services (n of m up) · Tonight's jobs (n of m) · Backups. Loading until the page
 * has placed its cards.
 */
export function healthKpis(summary, ready = true) {
  const source = 'System › Health items';
  const TONE = {act: 'crit', watch: 'act', unknown: 'act', info: 'ok'};
  const ids = [['ready', 'Ready to trade'], ['kite', 'Kite'], ['services', 'Services'], ['jobs', 'Tonight’s jobs'], ['backups', 'Backups']];
  if (!ready) return ids.map(([id, label]) => ({id, label, value: null, loading: true, source}));
  const verdict = readinessWords(rec(summary.board?.header).readiness);
  const byId = Object.fromEntries(summary.items.map(x => [x.id, x]));
  const worst = verdict.worst ? SHORT[verdict.worst.id] || verdict.worst.title : '';
  const readyKpi = {id: 'ready', label: 'Ready to trade', state: verdict.tone === 'info' ? 'info' : verdict.tone,
    value: verdict.state === 'fix' ? `${verdict.count} to fix` : verdict.state === 'ready' ? 'Ready' : 'Not checked',
    change: verdict.state === 'fix' ? worst + (verdict.count > 1 ? ` +${verdict.count - 1}` : '') : verdict.state === 'ready' ? (verdict.watch ? `${verdict.watch} to watch` : 'all fine') : '',
    help: verdict.title.replace(/ Opens System › Health\.$/, ''), source};
  const tile = (id, label) => {
    const x = byId[id];
    if (!x) return {id, label, value: null, loading: !summary.board, reason: summary.board ? 'not in the server\'s readiness answer' : undefined, source};
    const fig = x.figure;
    const value = fig ? fig.value : x.word;
    const change = fig ? fig.change : '';
    return {id, label, value, change: String(change || '').length <= 20 ? change : '', state: TONE[x.level] || 'info', help: x.text, source};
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
