// T-216: after-close batch health (Orchestrator /api/orchestrator/batch-health) for the Batch page.
// Pure helpers so the wording is tested without rendering; the page only lays them out.

const istTime = value => {
  if (!value) return 'time not recorded';
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? String(value) : `${parsed.toLocaleString('en-IN', {timeZone: 'Asia/Kolkata', hour12: false})} IST`;
};

// One line per alert: severity, job, time, reason, attempts (and the manual ban-list route when relevant).
export function batchAlertLines(health) {
  return (health?.alerts || []).map(alert => {
    const parts = [alert.job || alert.source || alert.kind, istTime(alert.at)];
    if (alert.attempts != null) parts.push(`${alert.attempts} attempt(s)`);
    if (alert.reason) parts.push(alert.reason);
    if (alert.sources_unavailable?.length) parts.push(`unavailable: ${alert.sources_unavailable.join(', ')}`);
    return {severity: alert.severity === 'INCIDENT' ? 'INCIDENT' : 'WARNING', kind: alert.kind,
      summary: parts.join(' · '), message: alert.message || ''};
  });
}

// Manual-load hint when today's F&O ban list is missing (null otherwise).
export function banListHint(health) {
  const ban = health?.ban_list;
  if (!ban || !ban.trading_day || ban.loaded) return null;
  const route = ban.manual_load?.path ? `POST ${ban.manual_load.path}` : 'the Orchestrator ban-list API';
  return `Today's (${ban.session}) F&O ban list was not loaded by the nightly job, so ban status is unknown. `
    + `Load it manually: ${route} with {"symbols": [...], "as_of": "${ban.session}", "source": "MANUAL"}.`;
}

// Scheduler jobs in the Batch page's job-card shape.
export function schedulerJobCards(health) {
  return (health?.jobs || []).map(job => {
    const started = job.started_at ? Date.parse(job.started_at) : NaN;
    const finished = job.finished_at ? Date.parse(job.finished_at) : NaN;
    const failed = job.status === 'FAILED' || job.status === 'TIMEOUT';
    return {
      id: `scheduler-${job.job}`, name: `After-close: ${job.job}`, owner: 'MIA batch scheduler',
      status: job.status, last_run_at: job.started_at, interval_seconds: null,
      duration_ms: Number.isFinite(started) && Number.isFinite(finished) ? finished - started : null,
      error: failed ? `${job.status} for session ${job.session} after ${job.attempts} attempt(s): ${job.reason || 'no reason recorded'}` : null,
      result: {session: job.session, attempts: job.attempts, exit_code: job.exit_code, reason: job.reason,
        last_success_session: job.last_success_session, module: job.module},
      history: [],
      coverage: 'Latest recorded session of this after-close job (config/batches.yaml). A failed job is retried on the next scheduler run.',
      source: 'Orchestrator /api/orchestrator/batch-health', href: '/batches',
    };
  });
}
