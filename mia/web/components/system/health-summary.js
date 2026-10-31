// T-2445 / T-2492 (owner 30 Oct night: "user should look at the screen and understand what has to be done ... club them,
// show similar details in the same places"): System › Health, the answers to the owner's questions grouped by what the
// trader cares about (HEALTH_AREAS): Trading readiness (Kite login, F&O ban list, market data), Automation (tonight's
// jobs, services incl. the collector's night rest), Safety (backups, incidents) and AI. Every item has a level (act now /
// watch / info, T-1473), a 2-4 word `state` and a short `meta` (age or count) for the glance, the full sentence `text`
// for the drawer, and - only when it is not fine - one `todo` line with its `action` (log in, load the ban list, or the
// tab where it is fixed). Details live one level down (Kite tab, Services, Jobs, Storage, AI); Health links there and
// never repeats them. Pure (unit-tested in tests/t2445-health-summary.test.js, tests/t2492-health-areas.test.js); every
// state comes from the reads the page already makes: the operations board (GET /api/operations/board: service cards,
// header incidents and watchdog, the AI section), batch-health (its `chain` summary and `ban_list`), the Kite status,
// the storage view (`backups[]`) and the data collection view. Nothing here calls a market source. A read that did not
// answer is said plainly ("could not check"), never shown as fine.
import {aiStatus} from '@/components/ai/model';
import {durationOrNull} from '@/lib/ui-core/age.js';
import {kiteState} from '@/lib/kite-state';
import {istClock, istClockLabel, istStamp} from '@/lib/ist-format';
import {banListState} from '@/lib/ban-list';
import {plainText} from '@/lib/plain-words';

const rec = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : {});
const list = v => (Array.isArray(v) ? v : []);
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const up = v => String(v || '').toUpperCase();

/** The items' reading order inside one urgency level. */
export const HEALTH_ITEMS = Object.freeze(['kite', 'ban', 'market', 'jobs', 'services', 'backups', 'incidents', 'ai']);
/** The card id of the daily reliability numbers (T-2443, components/system/reliability-model.js). */
export const RELIABILITY_SLOT = 'reliability';
/** The chip word of each level (the same words on every item). */
export const LEVEL_WORDS = Object.freeze({act: 'Act now', watch: 'Watch', info: 'Fine', unknown: 'Could not check'});
/** Where each item's details live (the technical tabs one level down); Health links there instead of repeating them. */
export const DETAIL_LINKS = Object.freeze({
  kite: ['/system?view=settings', 'Kite tab'],
  ban: ['/system?view=jobs', 'Jobs tab'],
  market: ['/system?view=services', 'Services tab'],
  services: ['/system?view=services', 'Services tab'],
  incidents: ['/system?view=services', 'Services tab'],
  jobs: ['/system?view=jobs', 'Jobs tab'],
  backups: ['/system?view=storage', 'Storage tab'],
  ai: ['/system?tab=ai', 'AI tab'],
});
/**
 * T-2492: the four areas of the Health screen, in reading order (an area holding an act item moves ahead). `kpi` is the
 * area's word when everything in it is fine; `links` are the technical tabs of the area (the card's foot).
 */
export const HEALTH_AREAS = Object.freeze([
  {id: 'trading', title: 'Trading readiness', items: ['kite', 'ban', 'market'], kpi: 'Ready',
    links: [['/system?view=settings', 'Kite'], ['/system?view=checks', 'Checks']]},
  {id: 'automation', title: 'Automation', items: ['jobs', 'services'], kpi: 'Running',
    links: [['/system?view=jobs', 'Jobs'], ['/system?view=services', 'Services']]},
  {id: 'safety', title: 'Safety', items: ['backups', 'incidents'], kpi: 'Safe',
    links: [['/system?view=storage', 'Storage'], ['/system?view=services', 'Services']]},
  {id: 'ai', title: 'AI', items: ['ai'], kpi: null, links: [['/system?tab=ai', 'AI']]},
]);
/** The short name of each item (the KPI's change line names the item that is not fine; <= 12 characters). */
export const SHORT = Object.freeze({kite: 'Kite login', ban: 'Ban list', market: 'Market data', jobs: 'Jobs', services: 'Services',
  backups: 'Backups', incidents: 'Incidents', ai: 'AI'});

/** An action: `login` (Kite's login page), `ban` (the ban-list form in the drawer) or `link` (the tab that fixes it). */
const go = id => ({kind: 'link', href: DETAIL_LINKS[id][0], label: `Open ${DETAIL_LINKS[id][1].replace(/ tab$/, '')}`});
const item = (id, title, level, state, text, {todo = null, meta = '', action = null, sub = ''} = {}) => ({id, title, level,
  urgency: level === 'unknown' ? 'watch' : level, word: LEVEL_WORDS[level], state, meta, text, sub,
  todo: level === 'info' ? null : todo, action: level === 'info' ? null : action, link: DETAIL_LINKS[id] || null});
/** A read that did not answer: watch, said plainly, with what to do. */
const notChecked = (id, title, what) => item(id, title, 'unknown', 'Could not check', `Could not check: ${what} did not answer.`,
  {todo: 'Reload the page in a minute; if it stays, open Services.', action: go('services')});
const reading = (id, title, what) => item(id, title, 'info', 'Checking…', `Reading ${what}…`);

// ── Kite login ──────────────────────────────────────────────────────────────────────────────────────────────
export function kiteItem({kite, kiteFailed = false, dev = false, now = Date.now()}) {
  const title = 'Kite login';
  // T-2507 audit M1: the one Kite state (lib/kite-state.js); Health words it and shows it only when it is not fine
  const k = kiteState({kite: kite === undefined && kiteFailed ? null : kite, machine: dev ? 'dev' : null, now});
  if (k.state === 'dev') return item('kite', title, 'info', k.word, 'This is the development PC: Kite is never logged in here (one login per key would log the live PC out).');
  if (k.state === 'checking') return reading('kite', title, 'the Kite status');
  if (k.state === 'unreadable') return notChecked('kite', title, 'the Kite status');
  if (k.state === 'no-key') {
    return item('kite', title, 'act', 'No key saved', 'No Kite key is saved on this machine, so there is no market data or account read.',
      {todo: 'Save the Kite key on the Kite tab (step 1), then log in.', action: {kind: 'link', href: DETAIL_LINKS.kite[0], label: 'Save the key'}});
  }
  if (k.state === 'connected') {
    const since = k.since ? istStamp(k.since) : '';
    const until = k.validUntil;
    return item('kite', title, 'info', 'Logged in', `Logged in${since ? ` since ${since}` : ''}. Good until ${until} (Kite ends every login then).`,
      {meta: `until ${until}`});
  }
  if (k.state === 'unverified') {
    return item('kite', title, 'watch', 'Not verified', 'Kite could not be reached to check the login. This is not the same as logged out.',
      {todo: 'Wait a minute and reload; if it stays, log in again.', action: {kind: 'login', label: 'Log in again'}});
  }
  return item('kite', title, 'act', 'Logged out', 'Logged out: no live prices, fills or positions until you log in.',
    {todo: 'Log in now (live PC only).', action: {kind: 'login', label: 'Log in on Kite'}});
}

// ── the morning F&O ban list ────────────────────────────────────────────────────────────────────────────────
export function banItem({batch, batchFailed = false}) {
  const title = 'F&O ban list';
  if (!batch) return batchFailed ? notChecked('ban', title, 'the nightly job status') : reading('ban', title, 'the ban-list status');
  const ban = batch.ban_list;
  const st = banListState(batch).state;   // T-2507 audit M12: the one ban-list state
  if (st === 'missing') {
    return item('ban', title, 'act', 'Not loaded', `Today’s (${ban.session}) F&O ban list was not loaded by the nightly job, so ban status is unknown.`,
      {todo: 'Paste NSE’s list for today and load it.', action: {kind: 'ban', label: 'Load ban list'}});
  }
  if (st === 'not-reported') return item('ban', title, 'info', 'Not reported', 'The nightly jobs did not report the ban list.');
  if (st === 'no-session') return item('ban', title, 'info', 'No session today', 'No market session today, so no ban list is needed.');
  return item('ban', title, 'info', 'Loaded', `Today’s F&O ban list is loaded${ban.session ? ` (${ban.session})` : ''}.`);
}

// ── market data ─────────────────────────────────────────────────────────────────────────────────────────────
const card = (board, id) => list(board?.cards).find(c => c?.id === id) || null;

export function marketItem({board, boardFailed = false, collection = null}) {
  const title = 'Market data';
  if (!board) return boardFailed ? notChecked('market', title, 'the operations board') : reading('market', title, 'the market data status');
  const md = card(board, 'market-data');
  const fresh = rec(md?.freshness);
  const age = num(fresh.age_seconds);
  const budget = num(fresh.budget_seconds);
  const open = fresh.market_trading === true || (fresh.market_trading === undefined && rec(board.header).market_open === true);
  const ageText = age === null ? 'the last update time is not reported' : `last update ${durationOrNull(age)} ago`;
  const gaps = rec(collection);
  const gapLine = gaps.level === 'act' || gaps.level === 'check' ? ` Data collection: ${plainText(gaps.headline || 'a dataset needs a look')}.` : '';
  const sub = gaps.level === 'act' ? plainText(gaps.headline || 'a dataset has a gap') : '';
  const gapTodo = {todo: 'Open Services: data collection shows which dataset has a gap.', action: go('market')};
  const meta = age === null ? '' : `${durationOrNull(age)} ago`;
  if (!md) return item('market', title, 'watch', 'Not on the board', 'The market data service is not on the operations board.', {todo: 'Open Services and check that market data is running.', action: go('market')});
  if (up(md.health) === 'FAULT' || up(md.health) === 'UNAVAILABLE') {
    return item('market', title, 'act', 'Not answering', `The market data service is not answering (${ageText}).${gapLine}`,
      {meta, todo: 'Check the Kite login first, then restart market data on Services.', action: go('market')});
  }
  if (open) {
    if (fresh.over_budget || age === null) {
      return item('market', title, 'act', 'Late', `Late: ${ageText}${budget !== null ? `, it should be within ${durationOrNull(budget)}` : ''}.${gapLine}`,
        {meta, todo: 'Check the Kite login first, then restart market data on Services if it stays late.', action: go('market')});
    }
    return item('market', title, gaps.level === 'act' ? 'watch' : 'info', gaps.level === 'act' ? 'Live · data gap' : 'Live', `Live: ${ageText}.${gapLine}`, {meta, sub, ...gapTodo});
  }
  return item('market', title, gaps.level === 'act' ? 'watch' : 'info', gaps.level === 'act' ? 'Closed · data gap' : 'Market closed',
    `Market closed: ${ageText}; nothing new until the next session.${gapLine}`, {meta, sub, ...gapTodo});
}

// ── services ────────────────────────────────────────────────────────────────────────────────────────────────
export function servicesItem({board, boardFailed = false}) {
  const title = 'Services';
  if (!board) return boardFailed ? notChecked('services', title, 'the operations board') : reading('services', title, 'the services');
  const cards = list(board.cards).filter(c => c?.id !== 'ai');   // the AI has its own item
  const name = c => c.label || c.id;
  // T-2474: a service the rest cycle stopped on purpose (the board marks it `resting` only off-market, by the server's
  // market_schedule reading) is information, never "Down"; in pre-open or session it is never marked, so down is act now
  const resting = cards.filter(c => c.resting === true);
  const restLine = resting.length ? ` ${resting.map(name).join(', ')}: resting until the morning start (stopped on purpose after the day’s work).` : '';
  const down = cards.filter(c => c.resting !== true && ['FAULT', 'UNAVAILABLE'].includes(up(c.health)));
  const warn = cards.filter(c => up(c.health) === 'WARN');
  const restarted = cards.filter(c => num(c.restarts_24h));
  const restarts = restarted.reduce((n, c) => n + c.restarts_24h, 0);
  const restartLine = restarted.length ? ` Restarted in the last 24 h: ${restarted.map(c => `${name(c)} ${c.restarts_24h}×`).join(', ')}.` : '';
  const meta = restarts ? `${restarts} restart${restarts === 1 ? '' : 's'} in 24 h` : `${cards.length - resting.length} of ${cards.length} up`;
  const dog = rec(rec(board.header).watchdog);
  const dogLine = dog.status && up(dog.status) !== 'OK' ? ' The watchdog that checks and restarts services is not reporting.' : '';
  if (down.length) {
    return item('services', title, 'act', `${down.length} down`, `Down: ${down.map(name).join(', ')}.${restLine}${restartLine}${dogLine}`,
      {meta, sub: down.map(name).join(', '), todo: 'Restart it on Services (the watchdog also restarts it under its own rules).', action: go('services')});
  }
  if (warn.length || dogLine) {
    return item('services', title, 'watch', warn.length ? `${warn.length} to check` : 'Watchdog silent',
      `${warn.length ? `Needs a look: ${warn.map(c => `${name(c)}${c.message ? ` (${plainText(c.message)})` : ''}`).join(', ')}.` : 'All services answer.'}${restLine}${restartLine}${dogLine}`,
      {meta, sub: warn.map(name).join(', '), todo: 'Nothing is down; Services says why it needs a look.', action: go('services')});
  }
  const running = cards.length - resting.length;
  return item('services', title, 'info', resting.length ? `Running · ${resting.length} resting` : 'All running',
    `${resting.length ? `${running} service${running === 1 ? ' is' : 's are'} running.` : `All ${cards.length} services are running.`}${restLine}${restartLine}`, {meta});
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
  if (count === null) return item('incidents', title, 'unknown', 'Could not check', 'Could not check: the board has no incident count.', {todo: 'Open Services.', action: go('incidents')});
  const latest = list(inc.latest)[0];
  const labels = Object.fromEntries(list(board.cards).map(c => [c?.id, c?.label || c?.id]));
  const at = latest ? istClock(latest.at) : '';
  const sub = latest ? `${at ? `${at} ` : ''}${plainIncident(latest.title, labels)}` : '';
  const last = latest ? ` Latest${istClockLabel(latest.at) ? ` ${istClockLabel(latest.at)}` : ''}: ${plainText(String(latest.title || 'incident'))}.` : '';
  const meta = at ? `newest ${at}` : '';
  if (human) {
    return item('incidents', title, 'act', `${human} need${human === 1 ? 's' : ''} you`, `${human} open incident${human === 1 ? ' needs' : 's need'} you (the watchdog stopped retrying).${last}`,
      {meta, sub, todo: 'Read what failed, then restart the service on Services.', action: go('incidents')});
  }
  if (count) return item('incidents', title, 'info', `${count} handled`, `${count} today, all handled by the watchdog; none needs you.${last}`, {meta, sub});
  return item('incidents', title, 'info', 'None today', 'None today.');
}

// ── tonight's jobs (the after-close chain) ──────────────────────────────────────────────────────────────────
const dayWord = iso => {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso || ''));
  if (!m) return 'the last session';
  const d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3], 12));
  return d.toLocaleDateString('en-GB', {weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC'});
};
const jobName = j => plainText(String(j || 'job').replace(/_/g, ' '));

export function jobsItem({batch, batchFailed = false}) {
  const title = 'Tonight’s jobs';
  if (!batch) return batchFailed ? notChecked('jobs', title, 'the nightly job status') : reading('jobs', title, 'the nightly jobs');
  const chain = rec(batch.chain);
  const jobs = list(chain.jobs);
  if (!jobs.length) return item('jobs', title, 'info', 'Not run yet', 'The after-close chain has not run yet; it starts after the market closes.', {meta: 'after the close'});
  const counts = rec(chain.counts);
  const day = dayWord(chain.session);
  const ok = num(counts.ok) ?? jobs.filter(j => /^(SUCCESS|OK)/.test(up(j.status))).length;
  const failed = list(chain.failed);
  const critical = list(chain.critical_not_ok);
  const ended = chain.finished_at ? ` Ended ${istClockLabel(chain.finished_at) || istStamp(chain.finished_at)}.` : '';
  const done = `${ok} of ${jobs.length}`;
  if (failed.length || critical.length) {
    const names = [...new Set([...failed, ...critical.map(c => c.job)])].map(jobName);
    return item('jobs', title, 'act', `${names.length} failed`, `After-close jobs for ${day}: ${ok} of ${jobs.length} succeeded; failed or held: ${names.join(', ')}.${ended}`,
      {meta: `${done} done`, sub: names.join(', '), todo: 'Read the failed job’s error on Jobs and run it again. The machine stays up until it succeeds.', action: go('jobs')});
  }
  if (!chain.done) {
    const left = num(counts.not_run) || 0;
    const waiting = list(chain.waiting).map(jobName);
    return item('jobs', title, 'watch', 'Still running', `After-close jobs for ${day} still running: ${ok} of ${jobs.length} done${left ? `, ${left} not run yet` : ''}${waiting.length ? `, waiting: ${waiting.join(', ')}` : ''}.${chain.close_line ? ` ${plainText(chain.close_line)}` : ''}`,
      {meta: `${done} done`, todo: 'Nothing to do while they run; if this still shows in the morning, open Jobs.', action: go('jobs')});
  }
  return item('jobs', title, 'info', 'All succeeded', `All ${jobs.length} after-close jobs for ${day} succeeded.${ended}`,
    {meta: `${jobs.length} jobs${chain.finished_at ? ` · ${istClock(chain.finished_at)}` : ''}`});
}

// ── backups ─────────────────────────────────────────────────────────────────────────────────────────────────
export function backupsItem({storage, storageFailed = false}) {
  const title = 'Backups';
  if (!storage) return storageFailed ? notChecked('backups', title, 'the storage view') : reading('backups', title, 'the backups');
  const backups = list(storage.backups);
  if (!backups.length) return item('backups', title, 'watch', 'None recorded', 'No backup result was recorded.', {todo: 'Open Storage to see which copy has never run.', action: go('backups')});
  const bad = backups.filter(b => b.level !== 'ok');
  const meta = `${backups.length - bad.length} of ${backups.length} current`;
  const line = b => `${b.name}${b.word ? ` ${String(b.word).toLowerCase()}` : ''}${b.why ? ` (${plainText(b.why)})` : ''}`;
  const short = b => `${b.name}${b.word ? ` ${String(b.word).toLowerCase()}` : ''}`;
  const acts = bad.filter(b => b.level === 'act');
  if (acts.length) {
    return item('backups', title, 'act', `${acts.length} failed`, `${bad.map(line).join('; ')}.`,
      {meta, sub: bad.map(short).join(', '), todo: 'Storage names the copy that failed and the command that runs it again.', action: go('backups')});
  }
  if (bad.length) {
    return item('backups', title, 'watch', `${bad.length} to check`, `${bad.map(line).join('; ')}.`,
      {meta, sub: bad.map(short).join(', '), todo: 'Open Storage to see why; the other copies are current.', action: go('backups')});
  }
  return item('backups', title, 'info', 'All current', `All ${backups.length} kinds of backup are current.`, {meta});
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
 * Inputs are the read bodies: undefined/null while not read; the `failed` flags say a read did not answer.
 */
export function healthSummary({board, batch, kite, storage, collection, failed = {}, dev = false, now = Date.now()}) {
  const items = [
    kiteItem({kite, kiteFailed: failed.kite, dev, now}),
    banItem({batch, batchFailed: failed.batch}),
    marketItem({board, boardFailed: failed.board, collection}),
    jobsItem({batch, batchFailed: failed.batch}),
    servicesItem({board, boardFailed: failed.board}),
    backupsItem({storage, storageFailed: failed.storage}),
    incidentsItem({board, boardFailed: failed.board}),
    aiItem({board, boardFailed: failed.board}),
  ];
  const at = x => HEALTH_ITEMS.indexOf(x.id);
  const ranked = [...items].sort((a, b) => RANK[a.urgency] - RANK[b.urgency] || at(a) - at(b));
  const act = items.filter(x => x.urgency === 'act').length;
  const watch = items.filter(x => x.urgency === 'watch').length;
  return {items: ranked, act, watch, fine: items.length - act - watch, tone: act ? 'crit' : watch ? 'act' : 'ok'};
}

const levelOf = items => (items.some(x => x.urgency === 'act') ? 'act' : items.some(x => x.urgency === 'watch') ? 'watch' : 'info');

/**
 * T-2492: the items grouped into HEALTH_AREAS. Each area: its level (the worst item), the items not fine first (each
 * with its what-to-do line and action), then the fine ones (one compact row each, `fine` = how many). Areas ranked act
 * now, watch, info; within a level the HEALTH_AREAS order.
 */
export function healthAreas(summary) {
  const byId = Object.fromEntries(summary.items.map(x => [x.id, x]));
  const areas = HEALTH_AREAS.map((a, i) => {
    const items = a.items.map(id => byId[id]).filter(Boolean);
    const level = levelOf(items);
    const needs = items.filter(x => x.urgency !== 'info').sort((x, y) => RANK[x.urgency] - RANK[y.urgency]);
    const fine = items.filter(x => x.urgency === 'info');
    return {id: a.id, title: a.title, level, items: [...needs, ...fine], needs, fine: fine.length, links: a.links, kpi: a.kpi, order: i};
  });
  return areas.sort((x, y) => RANK[x.level] - RANK[y.level] || x.order - y.order);
}

/**
 * T-2492: the KPI strip answers "is anything broken that I must act on" in one tile, then one tile per area: its state
 * word (the area's own word when fine; AI says its state) and, when not fine, the item to look at. Loading until the
 * page has placed its cards (`ready`).
 */
export function healthKpis(summary, areas, ready = true) {
  const source = 'System › Health items';
  const TONE = {act: 'crit', watch: 'act', info: 'ok'};
  if (!ready) {
    return [{id: 'needs', label: 'Needs you now', value: null, loading: true, source},
      ...HEALTH_AREAS.map(a => ({id: a.id, label: a.title, value: null, loading: true, source}))];
  }
  const act = summary.items.filter(x => x.urgency === 'act');
  const watch = summary.items.filter(x => x.urgency === 'watch');
  const needs = {id: 'needs', label: 'Needs you now', value: String(act.length), state: act.length ? 'crit' : watch.length ? 'act' : 'ok',
    change: act.length ? SHORT[act[0].id] + (act.length > 1 ? ` +${act.length - 1}` : '') : watch.length ? `${watch.length} to watch` : 'all fine',
    help: `Items that need you now${act.length ? `: ${act.map(x => x.title).join(', ')}` : ': none'}. To watch${watch.length ? `: ${watch.map(x => x.title).join(', ')}` : ': none'}.`, source};
  const tiles = HEALTH_AREAS.map(def => {
    const area = areas.find(a => a.id === def.id);
    const worst = area.needs[0] || null;
    const solo = area.items.length === 1 ? area.items[0] : null;
    const value = solo && solo.state.length <= 10 ? solo.state : worst ? LEVEL_WORDS[worst.level] : def.kpi || 'Fine';
    const change = worst ? (solo ? solo.meta || '' : SHORT[worst.id] + (area.needs.length > 1 ? ` +${area.needs.length - 1}` : ''))
      : solo ? solo.meta || '' : `${area.items.length} of ${area.items.length} fine`;
    return {id: def.id, label: def.title, value, change: change.length <= 12 ? change : '', state: TONE[area.level],
      help: area.items.map(x => `${x.title}: ${x.state}`).join(' · '), source};
  });
  return [needs, ...tiles];
}

/** The login notice the Kite flow leaves on return (/system?kite_error=..., set by the broker controller). */
export function loginNotice(search) {
  const code = new URLSearchParams(search || '').get('kite_error');
  if (code === 'no_saved_key') return 'Saved API key not found: save the key and secret on the Kite tab (step 1), then log in.';
  if (code) return 'Could not open Kite login. Check that the MarketMind server is running, then try again.';
  return '';
}
