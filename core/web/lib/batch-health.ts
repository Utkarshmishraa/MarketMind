// T-216: after-close batch health (Orchestrator /api/ideas/batch-health) for the Batch page.
// Pure helpers so the wording is tested without rendering; the page only lays them out.

import {istClock, istDateTimeLong} from './ist-format';
import {plainCode} from './plain-words';

// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
const istTime = (value: unknown): string => {
  if (!value) return 'time not recorded';
  const parsed = new Date(value as string | number);
  return Number.isNaN(parsed.getTime()) ? String(value) : `${istDateTimeLong(parsed)} IST`;
};

const JOB_LABELS: Record<string, string> = {
  market_events: 'Market-data archive',
  ban_list: 'F&O ban-list import',
  scoreboard: 'Replay scoreboard',
  nse_fo_ban: 'NSE F&O ban list',
};

function jobLabel(value: unknown): string {
  if (!value) return 'Background job';
  if (JOB_LABELS[String(value)]) return JOB_LABELS[String(value)];
  return String(value).replace(/[_-]+/g, ' ').replace(/\b\w/g, letter => letter.toUpperCase());
}

function incidentReason(alert: Served, health: Served | null | undefined): string {
  // T-1659: the service's plain cause when it knows one (a service that was not running, a missing study file, the
  // backtest rebuild's progress or the files that changed), before any exit code or alert kind
  const plain = String(alert.plain_reason || '').trim();
  if (plain) return plain;
  const raw = String(alert.reason || alert.message || '').trim();
  if (/reported no result/i.test(raw)) return 'finished without a result record';
  const exitCode = raw.match(/exit code\s+(\d+)/i);
  if (exitCode) return `failed with exit code ${exitCode[1]}`;
  if (alert.failure_class === 'PERMANENT') return 'stopped after a permanent error';
  if (alert.kind === 'SOURCE_UNAVAILABLE') return `data source ${jobLabel(alert.source || alert.job)} is unavailable`;
  if (alert.kind === 'FO_BAN_LIST_NOT_LOADED') return 'was not loaded';
  // the same facts the job list shows: stale backtest results after deploys; otherwise the alert kind in words, never a bare "needs attention"
  if (/stale/i.test(String(alert.kind || '')) || (/backtest/i.test(String(alert.job || alert.source || '')) && health?.backtest_results?.stale)) {
    return 'results are from the previous build (built before the last deploy); no rebuild is running';
  }
  if (alert.kind) return `${String(alert.kind).replace(/[_-]+/g, ' ').toLowerCase()} (no further reason recorded)`;
  return 'needs attention (no reason recorded)';
}

// One plain sentence per incident, with retry timing when the service provides it.
export function batchAlertLines(health: Served | null | undefined) {
  return (health?.alerts || []).map((alert: Served) => {
    const name = jobLabel(alert.job || alert.source || alert.kind);
    const parts = [`${name}: ${incidentReason(alert, health)}`];
    if (alert.sources_unavailable?.length && !/source unavailable/i.test(parts[0])) {
      parts.push(`data source ${alert.sources_unavailable.map(jobLabel).join(', ')} unavailable`);
    }
    const reportedAt = istTime(alert.at);
    if (reportedAt !== 'time not recorded') parts.push(`reported ${reportedAt}`);
    if (alert.next_attempt_at && !alert.retry_stopped) parts.push(`next try ${istClock(alert.next_attempt_at)}`);
    else if (alert.retry_stopped && /will try again next session/i.test(String(alert.retry_status || ''))) parts.push('next try next session');
    return {severity: alert.severity === 'INCIDENT' ? 'INCIDENT' : 'WARNING', kind: alert.kind,
      job: alert.job || alert.source || alert.kind, jobLabel: name, summary: `${parts.join('; ')}.`, message: ''};
  });
}

// Scheduler jobs in the Batch page's job-card shape.
export function schedulerJobCards(health: Served | null | undefined) {
  // T-4164: the chain's closing summary row is the chain's record, not one of its jobs (the server's '61 of 61' leaves it out)
  return (health?.jobs || []).filter((job: Served) => !(job.job === 'chain_summary' && job.status === 'SUCCESS')).map((job: Served) => {
    const started = job.started_at ? Date.parse(job.started_at) : NaN;
    const finished = job.finished_at ? Date.parse(job.finished_at) : NaN;
    const failed = job.status === 'FAILED' || job.status === 'TIMEOUT';
    return {
      id: `scheduler-${job.job}`, name: `After-close: ${plainCode(job.job)}`, owner: 'After-close batch scheduler',
      status: job.status, last_run_at: job.started_at, interval_seconds: null,
      duration_ms: Number.isFinite(started) && Number.isFinite(finished) ? finished - started : null,
      error: failed ? `${job.status} for session ${job.session} after ${job.attempts} attempt(s): ${job.reason || 'no reason recorded'}` : null,
      result: {session: job.session, attempts: job.attempts, exit_code: job.exit_code, reason: job.reason,
        last_success_session: job.last_success_session, module: job.module},
      // T-2492: the retry round (what the scheduler does next), so System › Jobs says when it tries again
      next_attempt_at: job.next_attempt_at || null, retry_stopped: Boolean(job.retry_stopped), failure_class: job.failure_class || null,
      history: [],
      coverage: 'Latest recorded session of this after-close job. A failed job is retried on the next scheduler run.',
      source: 'ideas service /api/ideas/batch-health', href: '/system#jobs-chain',
    };
  });
}
