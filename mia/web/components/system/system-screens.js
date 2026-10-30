// T-1403 P5 (T-1394 section 6.8): the System › Health KPI strip and cards on the one-layout template. Pure (unit-tested
// in tests/t1403-page-screens.test.js). Inputs are the read bodies as they arrive: the operations board
// (GET /api/operations/board: header + one card per service; its header.kite_usage is the same limiter count the old
// "Kite API use" block read from /api/operations/summary, so that second read is gone), the nightly jobs
// (GET /api/orchestrator/batch-health) and the Kite session (GET /broker/kite/status: only `connected` and
// `connectedSince`, never a token field). Formatting and colour rules only: every state comes from the server.
// Session, SHADOW, Kite OK and open risk are in the Market & status panel, so no KPI here repeats them.
import {mapSystemCard, fmtIst} from '@/components/ai/model';
import {KITE_DOC, sessionValidUntil} from '@/components/settings/model';
import {kiteUsageRows, kiteUsageSummary} from './kite-usage';
import {jobRow} from './model';
import {plainText} from '@/lib/plain-words';

const rec = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : {});
const list = v => (Array.isArray(v) ? v : []);
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);

/** The stale limit of System figures: the board is polled every 15 s; over 2 minutes old is stale. */
export const SYSTEM_STALE_AFTER_S = 120;
const OVERALL = {OK: ['Running', 'ok'], DEGRADED: ['Slow', 'act'], FAULT: ['Fault', 'crit']};
const KITE_USE = {OK: ['OK', 'ok'], NEAR_LIMIT: ['Near limit', 'act'], AT_LIMIT: ['At limit', 'crit']};
const DATA = {SYNCED: ['Synced', 'ok'], PARTIAL: ['Partial', 'act'], NOT_SYNCED: ['Not synced', 'crit']};
const isSuccess = s => /^(SUCCESS|OK|PASS)/i.test(String(s || ''));
const isFailure = s => /FAIL|ERROR/i.test(String(s || ''));

/** T-1623: the ONE colour of a service health answer (OK / WARN / FAULT); the KPI tiles and the cards both use it. */
export const HEALTH_TONE = Object.freeze({OK: 'ok', WARN: 'act', FAULT: 'crit'});
export const healthTone = health => HEALTH_TONE[String(health || '').toUpperCase()] || 'act';
/** T-1809 / T-1895: the ONE plain word of a service health answer; every health chip on System prints it (the Nightly
 *  jobs card and the service cards agree, no raw WARN / FAULT code on screen). */
export const HEALTH_WORDS = Object.freeze({OK: 'OK', WARN: 'Warning', FAULT: 'Error', UNAVAILABLE: 'Unavailable'});
export const healthWord = health => HEALTH_WORDS[String(health || '').toUpperCase()] || 'Unknown';

/**
 * T-1623 (live 23 Oct: the Nightly jobs tile was red while the Jobs card said WARN): the one answer for the nightly
 * jobs. The operations board's Jobs card health decides (the server judges it from the scheduler's own job records:
 * WARN when a job's latest round failed, otherwise OK); only when the board has no Jobs card is the same rule applied
 * to the batch-health rows. The tile and both job cards read this, so they never disagree.
 */
export function jobsHealth(board, batch) {
  const card = list(board?.cards).find(c => c?.id === 'jobs');
  if (card && HEALTH_TONE[String(card.health || '').toUpperCase()]) return String(card.health).toUpperCase();
  return list(batch?.jobs).some(j => isFailure(j.status)) ? 'WARN' : 'OK';
}

/**
 * T-1623: what the incidents tile shows: red only while an incident still needs you (the watchdog's restart budget
 * is used up); incidents the watchdog already handled are information (grey), not a warning; none is green.
 */
export function incidentsState(count, needsHuman) {
  if (needsHuman) return 'crit';
  return count ? 'info' : 'ok';
}

/**
 * T-1623 (live: "Overall Slow · 1 part slow" named no part): the parts the Overall tile names. The slowing cards
 * (header.degrading, as card labels) first; when the board is not OK but no card is slowing, the cards whose health is
 * not OK (the AI card is System › AI). The drawer lists them all.
 */
export function overallParts(board) {
  const cards = list(board?.cards);
  const labels = Object.fromEntries(cards.map(c => [c?.id, c?.label || c?.id]));
  // T-1623 (live 24 Oct: "Overall Fault · Market data" while the Market data card said OK; the FAULT came from the
  // expired Kite login, which no card shows): a FAULT names the parts that FAULT, from the server's header.causes
  // (system-status sources and faulting cards); a slowing card never explains a FAULT.
  if (String(rec(board?.header).overall || '').toUpperCase() === 'FAULT') {
    const causes = list(rec(board?.header).causes).filter(c => String(c?.status || '').toUpperCase() === 'FAULT');
    const faulting = cards.filter(c => c?.id !== 'ai' && String(c?.health || '').toUpperCase() === 'FAULT').map(c => c.label || c.id);
    const names = [...new Set([...causes.map(c => c.label || c.id), ...faulting])];
    if (names.length) return {names, word: 'fault', heading: 'Fault', reasons: causes.filter(c => c.reason).map(c => `${c.label || c.id}: ${c.reason}`), none: 'no part named'};
  }
  // T-2232: what the tile and the drawer say when nothing is named (one text for both)
  const none = String(rec(board?.header).overall || '').toUpperCase() === 'OK' ? 'all parts OK' : 'no part named';
  const slow = list(rec(board?.header).degrading).map(id => labels[id] || String(id));
  if (slow.length) return {names: slow, word: 'slow', heading: 'Slow', reasons: [], none};
  const failing = cards.filter(c => c?.id !== 'ai' && ['WARN', 'FAULT'].includes(String(c?.health || '').toUpperCase()));
  if (failing.length) return {names: failing.map(c => c.label || c.id), word: 'to check', heading: 'To check', reasons: [], none};
  // T-2232 (live 29 Oct: tile "Slow · no part named", drawer "No part is slow"): a board that is not OK while every card
  // is OK names the server's own causes (header.causes: server errors, slow pages and APIs) with their reasons
  const causes = list(rec(board?.header).causes).filter(c => ['WARN', 'FAULT'].includes(String(c?.status || '').toUpperCase()));
  return {names: [...new Set(causes.map(c => c.label || c.id))], word: 'to check', heading: 'To check',
    reasons: causes.filter(c => c.reason).map(c => `${c.label || c.id}: ${c.reason}`), none};
}

/** The Overall tile's change line: the part's name ("Market data"; more: "Market data +2"), fitting its 12 characters. */
export function overallChange(board) {
  const {names, none} = overallParts(board);
  if (!names.length) return none;
  return `${names[0]}${names.length > 1 ? ` +${names.length - 1}` : ''}`;
}

/** "06:00" + "tomorrow" / "today": when today's Kite login ends (Kite Connect: the token expires at 06:00 the next day). */
export function kiteGoodUntil(kite, now) {
  const until = sessionValidUntil(now);   // "06:00 tomorrow" | "06:00 today"
  const [time, ...rest] = String(until).split(' ');
  return {time, when: rest.join(' ')};
}

/**
 * The six Health KPIs in priority order (spec 6.8): Overall, Kite login good until, Nightly jobs, Incidents today,
 * Kite API use, Data. `board`, `batch`, `kite` are the bodies (undefined while not read, null when the read failed);
 * `errors` says which read failed; `dev` = the development PC (Kite is never read there).
 */
export function healthKpis({board, batch, kite, errors = {}, dev = false, now = Date.now(), kiteAt = null}) {
  const header = rec(board?.header);
  const boardAt = board?.computed_at || null;
  const batchAt = batch?.observed_at || batch?.as_of || null;
  const wait = (id, label, help, source, failed, why) => (failed
    ? {id, label, value: null, reason: why, help, source}
    : {id, label, value: null, loading: true, help, source});

  const overall = board ? OVERALL[header.overall] : null;
  const kpiOverall = board ? {
    id: 'overall', label: 'Overall', value: overall ? overall[0] : 'Unknown', state: overall ? overall[1] : 'act',
    change: overall ? overallChange(board) : 'not reported',
    asOf: boardAt, staleAfterS: SYSTEM_STALE_AFTER_S,
    help: 'Is every part of MarketMind running: the worst of the service cards below.', source: 'operations/board header.overall',
  } : wait('overall', 'Overall', 'Is every part of MarketMind running.', 'operations/board header.overall', errors.board, 'the operations board did not answer');

  let kpiKite;
  const kiteHelp = `When today's Kite login ends. Kite ends every login at ${KITE_DOC.sessionEndIst} the next day (${KITE_DOC.source}, read ${KITE_DOC.read}). Kite OK itself is in the Market panel.`;
  const kiteSource = 'broker/kite/status connectedSince (no token field is read)';
  if (dev) kpiKite = {id: 'kite', label: 'Kite login good until', value: null, reason: 'Development PC: never log in to Kite here', help: kiteHelp, source: kiteSource};
  else if (kite === undefined && !errors.kite) kpiKite = wait('kite', 'Kite login good until', kiteHelp, kiteSource, false);
  else if (!kite) kpiKite = {id: 'kite', label: 'Kite login good until', value: null, reason: 'the Kite status did not answer', help: kiteHelp, source: kiteSource};
  else if (kite.connected && !kite.tokenExpired) {
    const until = kiteGoodUntil(kite, now);
    kpiKite = {id: 'kite', label: 'Kite login good until', value: until.time, change: until.when, state: kite.tokenUnverified ? 'act' : 'ok',
      asOf: kiteAt, staleAfterS: 600, help: kiteHelp, source: kiteSource,
      reason: kite.connectedSince ? `logged in ${fmtIst(kite.connectedSince) || 'time not recorded'}` : undefined};
  } else {
    kpiKite = {id: 'kite', label: 'Kite login good until', value: 'Logged out', change: kite.hasApiKey === false ? 'save the key' : 'log in', state: 'crit',
      asOf: kiteAt, staleAfterS: 600, help: kiteHelp, source: kiteSource};
  }

  const jobs = list(batch?.jobs);
  const done = jobs.filter(j => isSuccess(j.status)).length;
  const failed = jobs.filter(j => isFailure(j.status)).length;
  const kpiJobs = batch ? {
    id: 'jobs', label: 'Nightly jobs', value: jobs.length ? `${done} / ${jobs.length}` : 'None', unit: jobs.length ? 'done' : undefined,
    change: failed ? `${failed} failed` : jobs.length - done ? `${jobs.length - done} not done` : jobs.length ? 'all done' : 'none recorded',
    state: healthTone(jobsHealth(board, batch)), asOf: batchAt, staleAfterS: 600,
    help: 'The nightly and morning jobs that finished with success, of all recorded jobs.', source: 'batch-health jobs[].status',
  } : wait('jobs', 'Nightly jobs', 'The nightly and morning jobs that finished with success.', 'batch-health jobs[].status', errors.batch, 'nightly job status did not answer');

  const inc = rec(header.incidents_today);
  const count = num(inc.count), human = num(inc.needs_human);
  const kpiIncidents = board ? {
    id: 'incidents', label: 'Incidents today', value: count === null ? null : String(count), reason: count === null ? 'the board has no incident count' : undefined,
    change: human ? `${human} need${human === 1 ? 's' : ''} you` : count ? 'none need you' : 'none',
    state: incidentsState(count, human), asOf: boardAt, staleAfterS: SYSTEM_STALE_AFTER_S,
    help: 'Incidents recorded today; those that need you are named in the drawer.', source: 'operations/board header.incidents_today',
    detail: list(inc.latest).length ? list(inc.latest).map(l => `${l.title || 'incident'}${fmtIst(l.at) ? ` · ${fmtIst(l.at)}` : ''}${l.needs_human ? ' · needs you' : ''}`).join('\n') : undefined,
  } : wait('incidents', 'Incidents today', 'Incidents recorded today.', 'operations/board header.incidents_today', errors.board, 'the operations board did not answer');

  const usage = header.kite_usage || null;
  const use = usage ? KITE_USE[usage.status] : null;
  const quote = rec(rec(usage?.families).quote);
  const perSecond = num(rec(quote.last_minute).per_second);
  const kpiUse = board ? {
    id: 'kiteuse', label: 'Kite API use', value: use ? use[0] : usage ? 'Unreadable' : null, state: use ? use[1] : 'act',
    reason: usage ? undefined : 'the limiter count is not reported',
    change: perSecond === null ? undefined : `quotes ${perSecond} / s`, asOf: boardAt, staleAfterS: SYSTEM_STALE_AFTER_S,
    help: kiteUsageSummary(usage).text, source: 'operations/board header.kite_usage (quote rate)',
  } : wait('kiteuse', 'Kite API use', 'Kite API calls against its limits.', 'operations/board header.kite_usage', errors.board, 'the operations board did not answer');

  const history = rec(batch?.minute_history_data), results = rec(batch?.backtest_results);
  const data = DATA[history.state];
  const kpiData = batch ? {
    id: 'data', label: 'Data', value: data ? data[0] : history.state ? 'Unavailable' : null, state: data ? data[1] : 'act',
    reason: history.state ? undefined : 'the candle archive was not checked',
    change: num(history.files_total) ? `${history.files_with_session ?? 0} of ${history.files_total} files` : undefined,
    asOf: batchAt, staleAfterS: 600,
    help: `Minute candles of the last session in the archive${results.state ? `; backtest results ${String(results.state).toLowerCase().replace(/_/g, ' ')}` : ''}.`,
    source: 'batch-health minute_history_data.state, backtest_results.state',
  } : wait('data', 'Data', 'Minute candles of the last session in the archive.', 'batch-health minute_history_data', errors.batch, 'nightly job status did not answer');

  return [kpiOverall, kpiKite, kpiJobs, kpiIncidents, kpiUse, kpiData];
}

/** One card per platform service (the AI card is System › AI): the answer first (Running / Check), then p95 and age. */
export function serviceCards(board) {
  return list(board?.cards).filter(c => c?.id !== 'ai').map(c => {
    const v = mapSystemCard(c);
    const word = v.health === 'OK' ? 'Running' : v.health === 'WARN' ? 'Check' : v.health === 'FAULT' ? 'Fault' : 'Unavailable';
    const p95 = v.stats.find(s => s.key === 'p95')?.value;
    return {
      id: `svc-${v.id}`, title: v.title, health: v.health, word, degrading: v.degrading, reasons: v.reasons, message: v.message,
      // T-1473 (live 24 Oct: 'SIGNAL_ENGINE', 'BATCH_SCHEDULER' on the cards): a card with no latency names its service in words
      line: [p95 ? `p95 ${p95}` : null, v.freshness?.detail || null].filter(Boolean).join(' · ') || plainText(v.service || ''),
      stats: v.stats, sparkline: v.sparkline, sparklineLabel: v.sparklineLabel, footer: v.footer, freshness: v.freshness, service: v.service,
    };
  });
}

/** The nightly jobs card: its health answer (the same as the tile's), rows and the stale-backtest warning. */
export function jobsCard(batch, board = null) {
  const stale = list(batch?.alerts).find(a => a.kind === 'BACKTEST_RESULTS_STALE');
  return {
    health: jobsHealth(board, batch),
    rows: list(batch?.jobs).map(job => jobRow(job, batch)),   // T-2390: a failed backtest job whose results are current says so
    staleBacktest: stale ? {text: stale.summary || 'Backtest results are stale.', title: stale.message || undefined} : null,
  };
}

/** The Kite API use rows from the board header's limiter counts (same shape the old summary read gave). */
export const kiteUseRows = board => kiteUsageRows(rec(board?.header).kite_usage || null);

// T-2163 (System Health CLS 0.06-0.25 live: the service cards jumped places about 1 s after load): the cards are ordered
// by urgency (lib/urgency orderedSections) and are as tall as their content (T-2115), so a read that lands after the grid
// is placed re-ranks the cards (the nightly jobs and data collection set their cards' urgency) or grows a card in place,
// and every card after it moves. The grid is placed once each read that decides a card's place or size has answered or
// failed. isFetched stays true once a read has answered or failed (a failed read that a card retries never unplaces the
// grid). The restart rules are not waited for: they only fill a drawer (T-1519).
const settledRead = q => Boolean(q && (q.isFetched || q.status !== 'pending'));
export function healthPlaced({board, kite, batch, collection, dev = false}) {
  return settledRead(board) && (dev || settledRead(kite)) && settledRead(batch) && settledRead(collection);
}
