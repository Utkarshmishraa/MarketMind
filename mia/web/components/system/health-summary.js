// T-2445 (owner 30 Oct: "one health screen first"): System › Health, the plain-word answers to the owner's questions,
// ranked act now / watch / info (T-1473): is market data live and how fresh, did tonight's jobs run (the after-close
// chain), are the backups current, is the AI ready, is Kite logged in and until when, is any service down or restarting,
// is any incident open. Each item that is not fine says what to do. Pure (unit-tested in
// tests/t2445-health-summary.test.js); every state comes from the reads the page already makes: the operations board
// (GET /api/operations/board: service cards, header incidents and watchdog, the AI section), batch-health (its `chain`
// summary), the Kite status, the storage view (`backups[]`) and the data collection view. Nothing here calls a market
// source. A read that did not answer is said plainly ("could not check"), never shown as fine.
import {aiStatus, fmtAge, fmtIst} from '@/components/ai/model';
import {sessionValidUntil} from '@/components/settings/model';
import {istStamp} from '@/lib/ist-format';
import {plainText} from '@/lib/plain-words';

const rec = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : {});
const list = v => (Array.isArray(v) ? v : []);
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const up = v => String(v || '').toUpperCase();

/** The items' reading order inside one urgency level. */
export const HEALTH_ITEMS = Object.freeze(['kite', 'market', 'services', 'incidents', 'jobs', 'backups', 'ai']);
/** The card id of the daily reliability numbers (T-2443, components/system/reliability-model.js). */
export const RELIABILITY_SLOT = 'reliability';
/** The chip word of each level (the same words on every item). */
export const LEVEL_WORDS = Object.freeze({act: 'Act now', watch: 'Watch', info: 'Fine', unknown: 'Could not check'});
/** Where each item's details live (the technical tabs one level down). */
export const DETAIL_LINKS = Object.freeze({
  kite: ['/system?view=settings', 'Kite details'],
  market: ['/system?view=services', 'Services and data collection'],
  services: ['/system?view=services', 'Every service'],
  incidents: ['/system?view=jobs', 'Incidents and job details'],
  jobs: ['/system?view=jobs', 'Every job'],
  backups: ['/system?view=storage', 'Storage and backups'],
  ai: ['/system?tab=ai', 'AI details'],
});

const item = (id, title, level, text, todo = null) => ({id, title, level, urgency: level === 'unknown' ? 'watch' : level,
  word: LEVEL_WORDS[level], text, todo, link: DETAIL_LINKS[id] || null});
/** A read that did not answer: watch, said plainly, with what to do. */
const notChecked = (id, title, what) => item(id, title, 'unknown', `Could not check: ${what} did not answer.`,
  'Reload the page in a minute. If it stays, open Every service: the service that answers it may be down.');

// ── Kite login ──────────────────────────────────────────────────────────────────────────────────────────────
export function kiteItem({kite, kiteFailed = false, dev = false, now = Date.now()}) {
  const title = 'Kite login';
  if (dev) return item('kite', title, 'info', 'This is the development PC: Kite is never logged in here (one login per key would log the live PC out).');
  if (kite === undefined && !kiteFailed) return item('kite', title, 'info', 'Reading the Kite status…');
  if (!kite) return notChecked('kite', title, 'the Kite status');
  if (kite.hasApiKey === false) return item('kite', title, 'act', 'No Kite key is saved on this machine, so there is no market data or account read.',
    'Open Kite details and save the key (step 1), then log in.');
  if (kite.connected && !kite.tokenExpired) {
    const since = kite.connectedSince ? istStamp(kite.connectedSince) : '';
    return item('kite', title, 'info', `Logged in${since ? ` since ${since}` : ''}. Good until ${sessionValidUntil(now)} (Kite ends every login then).`);
  }
  if (kite.tokenUnverified) return item('kite', title, 'watch', 'Kite could not be reached to check the login. This is not the same as logged out.',
    'Wait a minute and reload. If it stays, log in again below.');
  return item('kite', title, 'act', 'Logged out: no live prices, fills or positions until you log in.', 'Log in on Kite with the button in this card (live PC only).');
}

/** The Kite card also holds the morning's F&O ban-list load: a missing list makes the card act now. */
export function withBanList(kite, banMissing) {
  if (!banMissing) return kite;
  const todo = 'Load today’s F&O ban list with the button in this card.';
  return {...kite, level: 'act', urgency: 'act', word: LEVEL_WORDS.act, text: `${kite.text} Today’s F&O ban list is not loaded.`,
    todo: kite.todo ? `${kite.todo} ${todo}` : todo};
}

// ── market data ─────────────────────────────────────────────────────────────────────────────────────────────
const card = (board, id) => list(board?.cards).find(c => c?.id === id) || null;

export function marketItem({board, boardFailed = false, collection = null}) {
  const title = 'Market data';
  if (!board) return boardFailed ? notChecked('market', title, 'the operations board') : item('market', title, 'info', 'Reading the market data status…');
  const md = card(board, 'market-data');
  const fresh = rec(md?.freshness);
  const age = num(fresh.age_seconds);
  const budget = num(fresh.budget_seconds);
  const open = fresh.market_trading === true || (fresh.market_trading === undefined && rec(board.header).market_open === true);
  const ageText = age === null ? 'the last update time is not reported' : `last update ${fmtAge(age)} ago`;
  const gaps = rec(collection);
  const gapLine = gaps.level === 'act' || gaps.level === 'check' ? ` Data collection: ${plainText(gaps.headline || 'a dataset needs a look')}.` : '';
  if (!md) return item('market', title, 'watch', 'The market data service is not on the operations board.', 'Open Every service and check that market data is running.');
  if (up(md.health) === 'FAULT' || up(md.health) === 'UNAVAILABLE') {
    return item('market', title, 'act', `The market data service is not answering (${ageText}).${gapLine}`,
      'Check the Kite login first, then open Every service and restart market data if it stays down.');
  }
  if (open) {
    if (fresh.over_budget || age === null) {
      return item('market', title, 'act', `Late: ${ageText}${budget !== null ? `, it should be within ${fmtAge(budget)}` : ''}.${gapLine}`,
        'Check the Kite login first, then open Every service › Market data; restart it if it stays late.');
    }
    return item('market', title, gaps.level === 'act' ? 'watch' : 'info', `Live: ${ageText}.${gapLine}`,
      gapLine ? 'Open Services and data collection to see which dataset has a gap.' : null);
  }
  return item('market', title, gaps.level === 'act' ? 'watch' : 'info', `Market closed: ${ageText}; nothing new until the next session.${gapLine}`,
    gaps.level === 'act' ? 'Open Services and data collection to see which dataset has a gap.' : null);
}

// ── services ────────────────────────────────────────────────────────────────────────────────────────────────
export function servicesItem({board, boardFailed = false}) {
  const title = 'Services';
  if (!board) return boardFailed ? notChecked('services', title, 'the operations board') : item('services', title, 'info', 'Reading the services…');
  const cards = list(board.cards).filter(c => c?.id !== 'ai');   // the AI has its own item
  const name = c => c.label || c.id;
  // T-2474: a service the rest cycle stopped on purpose (the board marks it `resting` only off-market, by the server's
  // market_schedule reading) is information, never "Down"; in pre-open or session it is never marked, so down is act now
  const resting = cards.filter(c => c.resting === true);
  const restLine = resting.length ? ` ${resting.map(name).join(', ')}: resting until the morning start (stopped on purpose after the day’s work).` : '';
  const down = cards.filter(c => c.resting !== true && ['FAULT', 'UNAVAILABLE'].includes(up(c.health)));
  const warn = cards.filter(c => up(c.health) === 'WARN');
  const restarted = cards.filter(c => num(c.restarts_24h));
  const restartLine = restarted.length ? ` Restarted in the last 24 h: ${restarted.map(c => `${name(c)} ${c.restarts_24h}×`).join(', ')}.` : '';
  const dog = rec(rec(board.header).watchdog);
  const dogLine = dog.status && up(dog.status) !== 'OK' ? ' The watchdog that checks and restarts services is not reporting.' : '';
  if (down.length) {
    return item('services', title, 'act', `Down: ${down.map(name).join(', ')}.${restLine}${restartLine}${dogLine}`,
      'Open Every service: a down service has a Restart button; the watchdog restarts it under its own rules.');
  }
  if (warn.length || dogLine) {
    return item('services', title, 'watch', `${warn.length ? `Needs a look: ${warn.map(c => `${name(c)}${c.message ? ` (${plainText(c.message)})` : ''}`).join(', ')}.` : 'All services answer.'}${restLine}${restartLine}${dogLine}`,
      'Open Every service to see why; nothing is down.');
  }
  const running = cards.length - resting.length;
  return item('services', title, 'info', `${resting.length ? `${running} service${running === 1 ? ' is' : 's are'} running.` : `All ${cards.length} services are running.`}${restLine}${restartLine}`);
}

// ── incidents ───────────────────────────────────────────────────────────────────────────────────────────────
export function incidentsItem({board, boardFailed = false}) {
  const title = 'Incidents';
  if (!board) return boardFailed ? notChecked('incidents', title, 'the operations board') : item('incidents', title, 'info', 'Reading today’s incidents…');
  const inc = rec(rec(board.header).incidents_today);
  const count = num(inc.count);
  const human = num(inc.needs_human) || 0;
  if (count === null) return item('incidents', title, 'unknown', 'Could not check: the board has no incident count.', 'Open Incidents and job details.');
  const latest = list(inc.latest)[0];
  const last = latest ? ` Latest${fmtIst(latest.at) ? ` ${fmtIst(latest.at)}` : ''}: ${plainText(String(latest.title || 'incident'))}.` : '';
  if (human) return item('incidents', title, 'act', `${human} open incident${human === 1 ? ' needs' : 's need'} you (the watchdog stopped retrying).${last}`,
    'Open Incidents and job details, read what failed and fix it or restart the service.');
  if (count) return item('incidents', title, 'info', `${count} today, all handled by the watchdog; none needs you.${last}`);
  return item('incidents', title, 'info', 'None today.');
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
  if (!batch) return batchFailed ? notChecked('jobs', title, 'the nightly job status') : item('jobs', title, 'info', 'Reading the nightly jobs…');
  const chain = rec(batch.chain);
  const jobs = list(chain.jobs);
  if (!jobs.length) return item('jobs', title, 'info', 'The after-close chain has not run yet; it starts after the market closes.');
  const counts = rec(chain.counts);
  const day = dayWord(chain.session);
  const ok = num(counts.ok) ?? jobs.filter(j => /^(SUCCESS|OK)/.test(up(j.status))).length;
  const failed = list(chain.failed);
  const critical = list(chain.critical_not_ok);
  const ended = chain.finished_at ? ` Ended ${fmtIst(chain.finished_at) || istStamp(chain.finished_at)}.` : '';
  if (failed.length || critical.length) {
    const names = [...new Set([...failed, ...critical.map(c => c.job)])].map(jobName);
    return item('jobs', title, 'act', `After-close jobs for ${day}: ${ok} of ${jobs.length} succeeded; failed or held: ${names.join(', ')}.${ended}`,
      'Open Every job, read the failed job’s error and run it again there. The machine stays up until it succeeds.');
  }
  if (!chain.done) {
    const left = num(counts.not_run) || 0;
    const waiting = list(chain.waiting).map(jobName);
    return item('jobs', title, 'watch', `After-close jobs for ${day} still running: ${ok} of ${jobs.length} done${left ? `, ${left} not run yet` : ''}${waiting.length ? `, waiting: ${waiting.join(', ')}` : ''}.${chain.close_line ? ` ${plainText(chain.close_line)}` : ''}`,
      'Nothing to do while they run. If this still shows tomorrow morning, open Every job.');
  }
  return item('jobs', title, 'info', `All ${jobs.length} after-close jobs for ${day} succeeded.${ended}`);
}

// ── backups ─────────────────────────────────────────────────────────────────────────────────────────────────
export function backupsItem({storage, storageFailed = false}) {
  const title = 'Backups';
  if (!storage) return storageFailed ? notChecked('backups', title, 'the storage view') : item('backups', title, 'info', 'Reading the backups…');
  const backups = list(storage.backups);
  if (!backups.length) return item('backups', title, 'watch', 'No backup result was recorded.', 'Open Storage and backups to see which copy has never run.');
  const bad = backups.filter(b => b.level !== 'ok');
  const line = b => `${b.name}${b.word ? ` ${String(b.word).toLowerCase()}` : ''}${b.why ? ` (${plainText(b.why)})` : ''}`;
  if (bad.some(b => b.level === 'act')) {
    return item('backups', title, 'act', `${bad.map(line).join('; ')}.`, 'Open Storage and backups: it says which copy failed and the command that runs it again.');
  }
  if (bad.length) return item('backups', title, 'watch', `${bad.map(line).join('; ')}.`, 'Open Storage and backups to see why; the other copies are current.');
  return item('backups', title, 'info', `All ${backups.length} kinds of backup are current.`);
}

// ── AI ──────────────────────────────────────────────────────────────────────────────────────────────────────
export function aiItem({board, boardFailed = false}) {
  const title = 'AI';
  if (!board) return boardFailed ? notChecked('ai', title, 'the operations board') : item('ai', title, 'info', 'Reading the AI status…');
  const ai = board.ai || null;
  if (!ai) return item('ai', title, 'unknown', 'Could not check: the board has no AI section.', 'Open AI details.');
  const view = aiStatus(ai, ai.fetched_at || null);
  const runtime = rec(ai.runtime);
  // T-2474 (live 30 Oct 21:17: 'Ready' while the night rest had stopped the local model runtime): Ready only when the
  // AI service answers AND its model runtime is reachable AND a text model would run; the night rest (the board's
  // night_rest, timed by the server through market_schedule) is information, any other not-ready is watch
  const overnight = rec(rec(board.header).night_rest).stack === true;
  const offOvernight = () => item('ai', title, 'info', 'AI model off overnight; it starts with the morning start.');
  if (view.kind === 'on') {
    const ready = up(runtime.state) === 'READY' && runtime.runtime_reachable === true && runtime.text_ready !== false;
    if (ready) {
      const loaded = list(runtime.loaded).length;
      return item('ai', title, 'info', loaded ? 'Ready: the local model is loaded.' : 'Ready: the AI service answers; the model loads on the first question (or in the morning warm-up).');
    }
    if (runtime.runtime_reachable !== true) {
      if (overnight) return offOvernight();
      return item('ai', title, 'watch', 'The AI service answers but its local model runtime (Ollama) is not running, so questions get no answer. Trading never waits on it.',
        'Start Ollama on this PC (the morning start does it on a trading day), then press Start AI in AI details.');
    }
    return item('ai', title, 'watch', 'No local model can answer questions now (none installed that handles text, or not enough free memory). Trading never waits on it.',
      'Open AI details to see which model is installed and why it cannot run.');
  }
  if (view.kind === 'busy') return item('ai', title, 'info', `${view.text}. It answers slowly while it works.`);
  if (overnight) return offOvernight();
  // AI is never a trading gate: off is watch, never act now
  const said = plainText(view.text).replace(/\.$/, '');
  return item('ai', title, 'watch', `${said}.${/never waits/i.test(said) ? '' : ' Trading never waits on it.'}`, 'Open AI details and press Start AI if you want AI answers today.');
}

// ── the screen ──────────────────────────────────────────────────────────────────────────────────────────────
const RANK = {act: 0, watch: 1, info: 2};

/**
 * Every item, ranked act now, watch, info (within a level HEALTH_ITEMS order), and the counts line.
 * Inputs are the read bodies: undefined/null while not read; the `failed` flags say a read did not answer.
 */
export function healthSummary({board, batch, kite, storage, collection, failed = {}, dev = false, banMissing = false, now = Date.now()}) {
  const items = [
    withBanList(kiteItem({kite, kiteFailed: failed.kite, dev, now}), banMissing),
    marketItem({board, boardFailed: failed.board, collection}),
    servicesItem({board, boardFailed: failed.board}),
    incidentsItem({board, boardFailed: failed.board}),
    jobsItem({batch, batchFailed: failed.batch}),
    backupsItem({storage, storageFailed: failed.storage}),
    aiItem({board, boardFailed: failed.board}),
  ];
  const at = x => HEALTH_ITEMS.indexOf(x.id);
  const ranked = [...items].sort((a, b) => RANK[a.urgency] - RANK[b.urgency] || at(a) - at(b));
  const act = items.filter(x => x.urgency === 'act').length;
  const watch = items.filter(x => x.urgency === 'watch').length;
  const headline = act ? `${act} thing${act === 1 ? ' needs' : 's need'} you now${watch ? `, ${watch} to watch` : ''}.`
    : watch ? `Nothing needs you now; ${watch} to watch.` : 'Everything is fine.';
  return {items: ranked, act, watch, headline, tone: act ? 'crit' : watch ? 'act' : 'ok'};
}

/** The KPI strip: how many items need you now, are to watch, are fine (the names are the tile's help). Loading until
 *  the page has placed its cards (`ready`). */
export function summaryKpis(summary, ready = true) {
  const of = level => summary.items.filter(x => x.urgency === level);
  const tile = (id, label, items, tone, help) => (ready
    ? {id, label, value: String(items.length), state: items.length ? tone : 'ok',
      help: `${help}${items.length ? `: ${items.map(x => x.title).join(', ')}` : ': none'}.`, source: 'System › Health items'}
    : {id, label, value: null, loading: true, help, source: 'System › Health items'});
  return [
    tile('act', 'Act now', of('act'), 'crit', 'Items that need you now'),
    tile('watch', 'Watch', of('watch'), 'act', 'Items to keep an eye on, including any that could not be checked'),
    tile('fine', 'Fine', of('info'), 'ok', 'Items that need nothing from you'),
  ];
}
