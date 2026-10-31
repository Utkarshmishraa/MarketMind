// 6 Oct (UI review): Session control is the "control manager": one row per feature/service with its current state,
// who/what it affects and where it is changed. Pure helpers (tested without rendering).
//
// READ-ONLY. Every value comes from an EXISTING read endpoint:
//   GET /api/orchestrator/settings-overview  (settings registry rows: label, meaning, effective value, how_to_change)
//   GET /api/session/today                    (live checks: services, recorder, AI)
//   GET /api/orchestrator/test-mode           (replay/test mode active + reason)
//   GET /api/orchestrator/signal-engine       (engine health)
//   GET /api/orchestrator/batch-health        (after-close batch incidents)
// No write endpoint exists for these switches, and none is invented here: each row says where the change is made
// (Settings, a Windows Tools script, or the service environment) and WHY it is read-only (`readOnly`):
//   'safety'      - a safe default from CLAUDE.md (the observe-only engine): deliberately not
//                   switchable from a browser, even if an endpoint existed;
//   'no-endpoint' - no safe write endpoint exists yet.
// T-385 (user 7 Oct): the ONE real control is the alerts-per-day display cap, backed by the EXISTING
//   GET/POST /api/orchestrator/ui-prefs/alert-cap (orchestrator/alert_history_router.py, also used by the Orchestrator
//   dashboard's "Alerts/day" selector). It only collapses extra new-idea ACTION / INFO alerts in the feed (they stay in
//   the alert history); alerts about your own taken trades are never capped. It approves, sends and orders nothing.
// T-2509 W (owner 31 Oct 2026): the second control, your own daily-loss limit (GET/POST /api/orchestrator/ui-prefs/day-loss,
//   ideas/room_today.py; stored like the alerts-per-day cap, shared by every device; empty clears it). It only colours the
//   Desk's Room today (amber near it, red past it); it never blocks, gates or sizes a trade (D-006).

import {sentenceMoney} from './ui-core/money.js';

const yes = (v) => ['true', 'yes', 'on', '1', 'enabled'].includes(String(v ?? '').trim().toLowerCase());
const no = (v) => ['false', 'no', 'off', '0', 'disabled'].includes(String(v ?? '').trim().toLowerCase());

function byId(overview) {
  const rows = Array.isArray(overview?.settings) ? overview.settings : [];
  return Object.fromEntries(rows.map((r) => [r.id, r]));
}

function checkMap(today) {
  return Object.fromEntries((today?.checks || []).map((c) => [c.name, c]));
}

/** on | off | unknown from a yes/no-like value. */
export function switchState(value) {
  if (yes(value)) return 'on';
  if (no(value)) return 'off';
  return 'unknown';
}

export const ALERT_CAP_PATH = '/api/orchestrator/ui-prefs/alert-cap';
const SAFETY_ROWS = new Set(['engine']);

/** Choices for the alert-cap select: '' (no cap) first, then the server's choices, plus the stored value if odd. */
export function alertCapChoices(cap) {
  const list = Array.isArray(cap?.choices) && cap.choices.length ? cap.choices.map(Number).filter(Number.isFinite) : [];
  if (cap?.value != null && !list.includes(Number(cap.value))) list.push(Number(cap.value));
  return ['', ...list.sort((a, b) => a - b).map(String)];
}

/** Body for POST ui-prefs/alert-cap from a select value ('' = no cap). Rejects anything that is not a whole number. */
export function alertCapBody(selected, source = 'web') {
  if (selected === '' || selected == null) return {value: null, source};
  const value = Number(selected);
  if (!Number.isInteger(value) || value <= 0) throw new Error('Alerts per day must be a whole number or "No cap"');
  return {value, source};
}

export const DAY_LOSS_PATH = '/api/orchestrator/ui-prefs/day-loss';

/** Body for POST ui-prefs/day-loss from the typed rupees ('' = no limit). Rejects anything that is not more than 0. */
export function dayLossBody(text, source = 'web') {
  const raw = String(text ?? '').replace(/[₹,\s]/g, '');
  if (raw === '') return {value: null, source};
  const value = Number(raw);
  if (!Number.isFinite(value) || value <= 0) throw new Error('The daily loss limit must be rupees more than 0, or empty for no limit');
  return {value, source};
}

const how = (row, fallback) => (row?.how_to_change ? String(row.how_to_change) : fallback);

/**
 * @param {{overview?: any, today?: any, testMode?: any, engine?: any, batch?: any, alertCap?: any}} input
 * @returns {Array<{id:string,name:string,state:'on'|'off'|'unknown',value:string,affects:string,change:string,detail:string,writable:boolean,readOnly:'safety'|'no-endpoint'|null,link?:string,choices?:string[],selected?:string}>}
 */
export function buildControls({overview = null, today = null, testMode = null, engine = null, batch = null, alertCap = undefined, dayLoss = undefined} = {}) {
  const s = byId(overview);
  const c = checkMap(today);
  const out = [];
  const add = (row) => out.push({writable: false, detail: '', readOnly: SAFETY_ROWS.has(row.id) ? 'safety' : 'no-endpoint', ...row});

  // Signal engine mode: observe = record only, submit = approvable ideas. "off" when the engine is not running.
  const mode = s['engine.mode']?.display || s['engine.mode']?.value;
  const health = engine?.health?.status;
  add({
    id: 'engine', name: 'Signal engine',
    state: !mode ? 'unknown' : String(mode).startsWith('submit') ? 'on' : 'off',
    value: `${mode ? `mode ${mode}` : 'mode not reported'}${health ? ` · engine ${String(health).toLowerCase()}` : ''}`,
    affects: 'Orchestrator approval inbox: observe records signals only; submit turns each into an approvable idea that is not proven yet.',
    change: how(s['engine.mode'], 'Signal Engine Mode icon or `marketmind engine mode observe|submit` (Tools).'),
    detail: s['engine.mode']?.meaning || '',
  });

  // Alert budget (the daily/session cap of alerts entering the approval queue).
  const budget = s['alerts.budget'];
  add({
    id: 'alert-budget', name: 'Alerts per session (cap)', state: budget ? 'on' : 'unknown',
    value: budget?.value && typeof budget.value === 'object' && !Array.isArray(budget.value)
      ? Object.entries(budget.value).map(([k, v]) => `${k.replace(/_per_session$/, '').replace(/_/g, ' ')} ${v}`).join(' · ')
      : budget?.display || 'not reported',
    affects: 'Approval queue: how many stock/option ideas per session reach you; the rest are tracked, never shown.',
    change: how(budget, 'core/config/ideas.yaml (notifications), through the validated settings route.'),
    detail: budget?.meaning || '',
  });

  // T-385: alerts shown per day (display cap). The only writable row: existing endpoint, display state only.
  // alertCap: undefined = still loading, null = endpoint unreadable (then read-only, never a guessed value).
  const capKnown = Boolean(alertCap) && typeof alertCap === 'object';
  out.push({
    id: 'alert-cap', name: 'Alerts shown per day (display cap)',
    state: capKnown ? (alertCap.value == null ? 'off' : 'on') : 'unknown',
    value: capKnown ? (alertCap.value == null ? 'No cap' : `${alertCap.value} per day`) + (alertCap.set_at ? ` · set ${String(alertCap.set_at).slice(0, 16).replace('T', ' ')} UTC${alertCap.source ? ` from ${alertCap.source}` : ''}` : '')
      : alertCap === null ? 'not reported (Orchestrator unreachable)' : 'checking…',
    affects: 'Alert feed only: after this many new-idea ACTION / INFO alerts today the rest collapse into one line and stay in the alert history. Alerts about your own taken trades are never capped. Nothing is approved, sent or ordered.',
    change: 'Here, or the Alerts/day selector on the Orchestrator dashboard (same saved value for every device).',
    detail: capKnown && alertCap.rule ? String(alertCap.rule) : '',
    writable: capKnown, readOnly: capKnown ? null : 'no-endpoint',
    choices: capKnown ? alertCapChoices(alertCap) : [],
    selected: capKnown && alertCap.value != null ? String(alertCap.value) : '',
  });

  // T-2509 W: your own daily-loss limit (warning only). dayLoss: undefined = still loading, null = endpoint unreadable.
  const lossKnown = Boolean(dayLoss) && typeof dayLoss === 'object';
  const limit = lossKnown && typeof dayLoss.value === 'number' && dayLoss.value > 0 ? dayLoss.value : null;
  out.push({
    id: 'day-loss', name: 'Daily loss limit (warning only)',
    state: lossKnown ? (limit === null ? 'off' : 'on') : 'unknown',
    value: lossKnown ? (limit === null ? 'No limit' : `${sentenceMoney(limit)} per day`) + (dayLoss.set_at ? ` · set ${String(dayLoss.set_at).slice(0, 16).replace('T', ' ')} UTC${dayLoss.source ? ` from ${dayLoss.source}` : ''}` : '')
      : dayLoss === null ? 'not reported (Orchestrator unreachable)' : 'checking…',
    affects: 'Desk Room today only: amber near this limit, red past it. It only warns: it never blocks, gates or sizes a trade, and nothing is approved, sent or ordered.',
    change: 'Here (one saved value for every device); leave it empty for no limit.',
    detail: '', input: 'rupees',
    writable: lossKnown, readOnly: lossKnown ? null : 'no-endpoint',
    choices: [], selected: limit === null ? '' : String(limit),
  });

  // Replay / test mode.
  const tst = s['safety.test_mode'];
  add({
    id: 'test-mode', name: 'Replay / test mode',
    state: testMode ? (testMode.active ? 'on' : 'off') : switchState(tst?.value ?? tst?.display),
    value: testMode ? `${testMode.enabled ? 'enabled' : 'disabled'}${testMode.active ? ' · active' : ` · inactive (${String(testMode.reason || '').toLowerCase().replace(/_/g, ' ')})`}` : (tst?.display || 'not reported'),
    affects: 'Replay lab: marks everything TEST / HISTORICAL REPLAY and keeps replay data out of the live database.',
    change: how(tst, 'core/replay_lab/settings.yaml (test_mode.enabled); MIA_TEST_MODE=0 forces it off.'),
    detail: tst?.meaning || '',
  });

  // Session recorder.
  const rec = c['Session recorder'];
  add({
    id: 'recorder', name: 'Session recorder', state: rec?.status === 'PASS' ? 'on' : rec?.status === 'FAIL' ? 'off' : 'unknown',
    value: rec?.detail || (today ? 'not reported' : 'checking…'),
    affects: 'Timing evidence for the after-market review (reads the Orchestrator inbox only). Starts itself at 08:50.',
    change: 'Starts automatically; manual start in docs/MONDAY_RUNBOOK.md §12 (Tools).',
  });

  // After-close batch jobs.
  const incidents = (batch?.alerts || []).length;
  add({
    id: 'batches', name: 'Batch jobs', state: batch ? 'on' : 'unknown',
    value: batch ? (incidents ? `${incidents} incident(s) or warning(s)` : 'no incidents') : 'not reported',
    affects: 'After-close data (candles, ban list, calendars) used by the next session.',
    change: 'Schedule in System → Kite, rules and data (ops.batch_jobs); details in System → Job details.',
    link: '/system?view=services',
  });

  // Study schedule: a Windows scheduled task; no endpoint reports it.
  add({
    id: 'study', name: 'Study schedule', state: 'unknown', value: 'not visible here',
    affects: 'Nightly study/report run on this PC (Windows task).',
    change: 'Tools: scripts/Install-StudySchedule.ps1.',
  });

  // Learn mode default (Orchestrator dashboard coach, per browser).
  add({
    id: 'learn', name: 'Learn mode (default)', state: 'on', value: 'ON by default · per browser',
    affects: 'Orchestrator dashboard: plain-words explanations next to each card. Display only.',
    change: 'The Learn ON/OFF switch on the Orchestrator dashboard (remembered in that browser).',
  });

  // AI explanation service (AIAD).
  const ai = c['AI analysis (AIAD)'];
  add({
    id: 'ai', name: 'AI analysis (AIAD)', state: ai?.status === 'PASS' ? 'on' : ai?.status === 'FAIL' ? 'off' : 'unknown',
    value: ai?.detail || 'not reported',
    affects: 'Explanations only (local model). AI never approves a trade.',
    change: 'AI page in this app (top tab AI); start or stop it with scripts\\mm.ps1 ai on|off.',
  });

  return out;
}

