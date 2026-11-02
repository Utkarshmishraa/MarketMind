// T-1519: what a failing service card on System › Health says about restarting it. Pure; the Playwright spec
// tests/e2e/t1519-service-restart.spec.ts drives it through the page. Inputs: one service card (system-screens
// serviceCards) and the restart state (GET /api/ideas/system/restart: the host watchdog's allow-list, rules, results and the
// waiting request). Every rule is decided by the watchdog; this file only words what it published.
import {istClockLabel} from '@/lib/ist-format';

const list = v => (Array.isArray(v) ? v : []);
const HOUR_MS = 3600_000;

// The card's health in plain words (the board's verdict, core/orchestrator/ops_board.py)
const HEALTH_WORDS = {
  FAULT: 'is not answering its health check',
  WARN: 'answers, but reports a problem (WARN)',
  UNAVAILABLE: 'sends no health data to the board',
};
const OUTCOME = {
  done: ['ok', 'Restarted'],
  refused: ['act', 'Refused'],
  failed: ['crit', 'Restart failed'],
};

/** The latest decided request of this service (the watchdog's results, oldest first). */
function latestResult(state, name) {
  return [...list(state?.results)].reverse().find(r => r?.service === name) || null;
}

/**
 * null when the card needs nothing (healthy, nothing waiting, no result in the last hour); otherwise
 * {name, cause[], cost, command, guarded, inSession, freeze, available, unavailable, pending, result, budget}.
 */
export function restartPanel(svc, state, {now = Date.now(), stateError = false} = {}) {
  const name = String(svc?.id || '').replace(/^svc-/, '');
  if (!name) return null;
  const row = list(state?.services).find(s => s?.name === name) || null;
  const failing = svc.health !== 'OK';
  const pending = state?.pending?.service === name ? state.pending : null;
  const last = latestResult(state, name);
  const decided = last ? Date.parse(last.decided_at || '') : NaN;
  const recent = last && Number.isFinite(decided) && now - decided < HOUR_MS ? last : null;
  if (!failing && !pending && !recent) return null;

  const cause = [];
  if (failing) cause.push(`${svc.title || name} ${HEALTH_WORDS[svc.health] || HEALTH_WORDS.UNAVAILABLE}.`);
  for (const reason of list(svc.reasons)) cause.push(reason);
  if (failing && svc.message) cause.push(svc.message);
  if (row?.watchdog_saw) cause.push(`Watchdog: ${row.watchdog_saw}.`);

  const rules = state?.rules || {};
  const busy = state?.pending && state.pending.service !== name ? state.pending.service : null;
  let unavailable = null;
  if (stateError) unavailable = 'The restart service did not answer (decisions may be the one that is down): run the command below.';
  else if (!state) unavailable = 'Reading the restart rules…';
  else if (!state.available) unavailable = `${state.unavailable_reason || 'Restarts are not available'}.`;
  else if (!row) unavailable = `${name} is not in the watchdog's restart list.`;
  else if (busy) unavailable = `One restart at a time: ${busy} is waiting for the watchdog.`;

  let result = null;
  if (pending) {
    result = {tone: 'act', outcome: 'pending',
      text: `Waiting for the host watchdog (asked ${istClockLabel(pending.requested_at) || 'just now'}; it checks every ${state?.interval_seconds || 60} s).`};
  } else if (recent) {
    const [tone, word] = OUTCOME[recent.outcome] || ['act', recent.outcome];
    result = {tone, outcome: recent.outcome, text: `${word} ${istClockLabel(recent.decided_at) || ''}: ${recent.reason}`.replace(/\s+:/, ':')};
  }
  return {
    name, cause,
    cost: row?.cost || 'The restart cost is not published (the watchdog has not reported this service).',
    command: row?.command || `docker restart marketmind-prod-${name}`,
    guarded: Boolean(row?.session_guarded), inSession: Boolean(rules.in_session_now), freeze: rules.freeze_ist || 'no freeze today',
    budget: rules.budget_per_hour ?? null,
    available: !unavailable && !pending, unavailable: pending ? null : unavailable, pending: Boolean(pending), result,
  };
}

/** The confirm dialog's words: the cost, and in session for a capture service or decisions the explicit tick. */
export function confirmText(panel) {
  const needsTick = panel.guarded && panel.inSession;
  return {
    title: `Restart ${panel.name}?`,
    cost: panel.cost,
    needsTick,
    tick: needsTick ? `It is market hours (${panel.freeze} IST, trading day). I accept the cost above and want ${panel.name} restarted now.` : null,
    budget: panel.budget ? `At most ${panel.budget} restarts of ${panel.name} per hour from this page.` : null,
  };
}
