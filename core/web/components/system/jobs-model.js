// follow-up (live check 30 Oct night: System › Jobs kept the old table): the jobs' cards (System › Health since T-3409)
// on the one-layout template. Pure (unit-tested in tests/t2492-jobs-view.test.js): the reads the old page made
// (Orchestrator batch-health, AIAD /operations/batches) -> one row per job in plain words, the next run and the card
// plan. Every word and level is decided here; JobsCards.jsx only lays it out. (Tonight's jobs is Health's KPI; failed
// and warning jobs are the Needs a look rows; the chain's end and the next run are After-close rows.)
//   next run    from the served session calendar: today after the close, or the next session
//   rows        state dot (level), name in plain words, state word, last run, duration, next run; a failed job carries
//               ONE "what to do" line; failures first, then warnings, then the rest in the services' own order
// The next after-close run is the next session's close from the server's schedule (lib/market-calendar.js
// phaseAt / nearestSession, the served market_schedule answer): no clock rule of its own; an unverified calendar says so.
import {batchAlertLines, schedulerJobCards} from '@/lib/batch-health';
import {banListState} from '@/lib/ban-list';
import {istDateTime, istClock, istStamp} from '@/lib/ist-format';
import {jobName, plainText} from '@/lib/plain-words';
import {dayLabel, istNow, nearestSession} from '@/lib/market-calendar';
import {phaseAt} from '@/lib/session-phase';

// epoch 0 / any date before 2001 is "no time recorded"; a duration only counts with a run time
export const recorded = value => {
  const n = typeof value === 'number' ? (value < 1e11 ? value * 1000 : value) : Date.parse(value);
  return Number.isFinite(n) && n > Date.UTC(2001, 0, 1) ? n : null;
};
export const when = value => (recorded(value) === null ? 'Not recorded' : (istStamp(recorded(value)) || 'Not recorded'));
const short = value => (recorded(value) === null ? '—' : (istDateTime(recorded(value)) || '—'));
export function durationOf(job) {
  const ms = job.duration_ms;
  if (typeof ms !== 'number' || ms <= 0 || recorded(job.last_run_at) === null) return '—';
  return ms < 1000 ? `${ms} ms` : ms < 60000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms / 60000)} min`;
}

const BAD = /^(FAILED|TIMEOUT|ERROR|CRITICAL|INCIDENT)$/i;
const WARN = /^(WARNING|WARN|DEGRADED|STALE|PARTIAL|CONFIG_VERSION_MISMATCH)$/i;
const WORDS = {SUCCESS: 'Succeeded', OK: 'Succeeded', FAILED: 'Failed', TIMEOUT: 'Timed out', ERROR: 'Failed', RUNNING: 'Running',
  NEVER_RUN: 'Not run yet', NO_RUNS: 'Not run yet', SKIPPED: 'Skipped', DEFERRED: 'Waiting', STALE: 'Old results', PARTIAL: 'Partial'};
const isAi = job => /aiad|^ai[-_ ]|\bAI\b/i.test(`${job.owner || ''} ${job.id || ''}`);
const isChain = job => String(job.id || '').startsWith('scheduler-');
export const LEVEL_RANK = Object.freeze({act: 0, watch: 1, info: 2});

/**
 * When the after-close chain runs next, from the served calendar: {day, today, word} or {day: null, word} when the
 * calendar cannot say. `chain` = batch-health chain (its session and whether it is done).
 */
export function nextChainRun(schedule, now, chain = null) {
  const phase = phaseAt({schedule}, now);
  const today = istNow(now)?.date || null;
  const later = day => (day ? {day, today: false, word: `${dayLabel(day)}, after the close`, short: dayLabel(day)} : null);
  const unknown = {day: null, today: false, word: 'Not known: the session calendar cannot say', short: null};
  if (!phase.date || phase.id === 'UNVERIFIED' || phase.id === 'UNAVAILABLE') return unknown;
  if (phase.status === 'WEEKEND' || phase.status === 'HOLIDAY') return later(phase.next) || unknown;
  const doneToday = chain?.session === today && chain?.done;
  if (phase.id !== 'CLOSED' || !doneToday) {
    const running = phase.id === 'CLOSED' && chain?.session === today && !chain?.done && (chain?.jobs || []).length > 0;
    return {day: phase.date, today: true, word: running ? 'Running now (today’s close)' : 'Today, after the close', short: 'Today'};
  }
  return later(nearestSession(schedule, phase.date, 1)) || unknown;
}

function stateWord(job, alert, stopped) {
  if (stopped) return 'AI stopped';
  const s = String(job.status || '').toUpperCase();
  if (WORDS[s]) return WORDS[s];
  if (alert && !s) return alert.severity === 'INCIDENT' ? 'Failed' : 'Warning';
  return plainText(String(job.status || 'Not reported'));
}

const DONE = /^(SUCCESS|OK)$/i;
function levelOf(job, alert, stopped) {
  if (stopped) return 'info';
  // UI refinement S2 (review of 16 Nov 2026: Needs a look listed "After-close: backtest run Succeeded"): a job whose last
  // run succeeded needs nothing, whatever alert an earlier run left
  if (alert && !DONE.test(String(job.status || ''))) return alert.severity === 'INCIDENT' ? 'act' : 'watch';
  const s = String(job.status || '');
  return BAD.test(s) ? 'act' : WARN.test(s) ? 'watch' : 'info';
}

/** The one thing to do about a failed job (null when it is fine), and the link that does it. */
function todoOf(job, level, next) {
  if (level !== 'act') return {todo: null, action: null};
  if (job.failure_class === 'LOGIN_NEEDED') {
    return {todo: 'Log in to Kite; the job runs again by itself after the login.', action: {href: '/system?view=kite', label: 'Kite and accounts'}};
  }
  if (isChain(job)) {
    if (job.next_attempt_at && !job.retry_stopped) {
      return {todo: `Nothing to do yet: it tries again at ${istClock(job.next_attempt_at) || 'its next pass'}. If that fails too, open its record for the error.`, action: null};
    }
    return {todo: 'Open its record for the error and fix the cause; the chain runs it again on its next pass. The machine stays up until it succeeds.', action: null};
  }
  if (next && next !== '—') return {todo: `It runs again by itself at ${next}; if it fails again, open its record for the error.`, action: null};
  return {todo: 'Open its record for the error.', action: null};
}

/**
 * Every job as one row, failures first. `health` = batch-health, `overview` = /operations/batches, `next` =
 * nextChainRun(...) for the after-close jobs. Alerts that name no listed job become rows of their own (kind 'notice').
 */
export function jobRows({health, overview, next}) {
  const ban = banListState(health).hint;   // audit the one ban-list state
  const alerts = batchAlertLines(health).filter(a => !(ban && a.kind === 'FO_BAN_LIST_NOT_LOADED'));
  const base = [...schedulerJobCards(health), ...(Array.isArray(overview?.jobs) ? overview.jobs : [])];
  const alertFor = item => alerts.find(a => item.id === `scheduler-${a.job}` || item.id === a.job || item.name === a.job
    || String(item.id).replace(/^scheduler-/, '') === a.job);
  const used = new Set();
  const rows = base.map((job, i) => {
    const alert = alertFor(job) || null;
    if (alert) used.add(alert);
    const stopped = isAi(job) && /^UNAVAILABLE$/i.test(job.status || '');
    const level = levelOf(job, alert, stopped);
    const last = recorded(job.last_run_at);
    const nextRun = isChain(job)
      ? (level === 'act' && job.next_attempt_at && !job.retry_stopped ? `${istClock(job.next_attempt_at)} (retry)` : next?.word || '—')
      : last !== null && job.interval_seconds > 0 ? short(last + job.interval_seconds * 1000) : '—';
    // UI refinement S1: the job's plain name from the one display-name map (lib/plain-words.js jobName)
    return {key: String(job.id ?? i), kind: isChain(job) ? 'chain' : 'other', job, alert, level, name: jobName(String(job.name || job.id || 'Job')),
      state: stateWord(job, alert, stopped), lastRun: short(job.last_run_at), duration: durationOf(job), nextRun,
      sub: alert ? alert.summary : level !== 'info' && job.error ? plainText(String(job.error)) : null, ...todoOf(job, level, nextRun), order: i};
  });
  const notices = alerts.filter(a => !used.has(a)).map((a, i) => ({key: `notice-${a.kind}-${i}`, kind: 'notice', job: null, alert: a,
    level: a.severity === 'INCIDENT' ? 'act' : 'watch', name: a.jobLabel, state: a.severity === 'INCIDENT' ? 'Needs you' : 'Warning',
    lastRun: '—', duration: '—', nextRun: '—', sub: a.summary, todo: null, action: null, order: base.length + i}));
  const banRow = ban ? [{key: 'ban-list', kind: 'ban', job: null, alert: null, level: 'act', name: 'F&O ban list', state: 'Not loaded',
    lastRun: '—', duration: '—', nextRun: '—', sub: ban, todo: 'Paste today’s NSE list into the F&O ban list card on this page.', action: null, order: -1}] : [];
  return [...banRow, ...rows, ...notices].sort((a, b) => LEVEL_RANK[a.level] - LEVEL_RANK[b.level] || a.order - b.order);
}

/** The after-close card's "Next run" glance row (from the served session calendar; T-3409: it was a KPI tile of the
 *  Jobs tab), or null when the calendar cannot say. */
export function nextRunRow(next) {
  if (!next?.short) return next?.word ? {key: 'next-run', label: 'Next run', value: 'Not known', level: 'watch', sentence: next.word} : null;
  return {key: 'next-run', label: 'Next run', value: `${next.short}${next.today && /^Running/.test(next.word) ? ' · running' : ''}`,
    sentence: `The after-close chain runs next: ${next.word}.`};
}

/** The cards in reading order: what needs a look (only when something does), the after-close chain, the jobs that run
 *  through the day, the F&O ban-list loader. Each row appears once. */
export function jobsCardPlan(rows, {health, overviewFailed = false, healthFailed = false} = {}) {
  const needs = rows.filter(r => r.level !== 'info');
  const chain = rows.filter(r => r.level === 'info' && r.kind === 'chain');
  const other = rows.filter(r => r.level === 'info' && r.kind === 'other');
  const c = health?.chain && typeof health.chain === 'object' ? health.chain : {};
  const out = [];
  // UI refinement S1 (review of 16 Nov 2026: 58 rows "After-close: <job> Succeeded" on the face): the after-close card's
  // face is one count line ("57 of 58 done · 1 timed out") and its failures; every job is in its fold-out
  const allChain = rows.filter(r => r.kind === 'chain');
  const doneCount = allChain.filter(r => r.state === 'Succeeded').length;
  const byState = {};
  allChain.filter(r => r.state !== 'Succeeded').forEach((r) => { byState[r.state] = (byState[r.state] || 0) + 1; });
  const summary = allChain.length ? {done: doneCount, total: allChain.length,
    text: [`${doneCount} of ${allChain.length} done`, ...Object.entries(byState).map(([state, n]) => `${n} ${state.toLowerCase()}`)].join(' · '),
    level: allChain.some(r => r.level === 'act') ? 'act' : allChain.some(r => r.level === 'watch') ? 'watch' : 'info'} : null;
  if (needs.length) out.push({id: 'needs', title: 'Needs a look', urgency: needs.some(r => r.level === 'act') ? 'act' : 'watch', rows: needs});
  out.push({id: 'chain', title: 'After-close jobs', urgency: 'info', rows: chain, summary, failures: allChain.filter(r => r.level !== 'info'),
    state: healthFailed ? 'na' : undefined,
    reason: healthFailed ? 'the ideas service’s nightly job status did not answer' : undefined,
    empty: rows.some(r => r.kind === 'chain') ? 'All in Needs a look' : 'No recorded run yet',
    // when the chain ended is a glance row (its time); the full line (and when the machine can close) is its sentence
    ended: c.finished_at || c.close_line ? {at: c.finished_at ? istClock(c.finished_at) || 'Ended' : 'Not ended',
      text: [c.finished_at ? `Chain ended ${when(c.finished_at)}` : null, c.close_line ? plainText(String(c.close_line)) : null].filter(Boolean).join(' · ')} : null});
  out.push({id: 'other', title: 'Through the day', urgency: 'info', rows: other, state: overviewFailed ? 'na' : undefined,
    reason: overviewFailed ? 'the MarketMind server’s job status did not answer' : undefined,
    empty: rows.some(r => r.kind === 'other') ? 'All in Needs a look' : 'No other job'});
  out.push({id: 'ban', title: 'F&O ban list', urgency: 'info', missing: banListState(health).state === 'missing'});
  return out;
}
