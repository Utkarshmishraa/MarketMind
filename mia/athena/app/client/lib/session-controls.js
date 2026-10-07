// 6 Oct (UI review): Session control is the "control manager": one row per feature/service with its current state,
// who/what it affects and where it is changed. Pure helpers (tested without rendering).
//
// READ-ONLY. Every value comes from an EXISTING read endpoint:
//   GET /api/orchestrator/settings-overview  (settings registry rows: label, meaning, effective value, how_to_change)
//   GET /api/session/today (Athena)           (live checks: trading mode, forwarding, recorder, AI)
//   GET /api/orchestrator/test-mode           (replay/test mode active + reason)
//   GET /api/orchestrator/signal-engine       (engine health)
//   GET /api/orchestrator/batch-health        (after-close batch incidents)
// No write endpoint exists for these switches, and none is invented here: each row says where the change is made
// (Settings, a Windows Tools script, or the service environment) and WHY it is read-only (`readOnly`):
//   'safety'      - a safe default from CLAUDE.md (SHADOW mode, forwarding OFF, observe-only engine): deliberately not
//                   switchable from a browser, even if an endpoint existed;
//   'no-endpoint' - no safe write endpoint exists yet.
// T-385 (user 7 Oct): the ONE real control is the alerts-per-day display cap, backed by the EXISTING
//   GET/POST /api/orchestrator/ui-prefs/alert-cap (orchestrator/alert_history_router.py, also used by the Orchestrator
//   dashboard's "Alerts/day" selector). It only collapses extra new-idea ACTION / INFO alerts in the feed (they stay in
//   the alert history); alerts about your own taken trades are never capped. It approves, sends and orders nothing.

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
export const READ_ONLY_TEXT = {
  safety: 'Read-only on purpose: a safe default that is changed only on the machine, never from a browser.',
  'no-endpoint': 'Read-only: no safe write endpoint exists for this yet.',
};
const SAFETY_ROWS = new Set(['engine', 'forwarding', 'trading-mode']);

/** Choices for the alert-cap select: '' (no cap) first, then the server's choices, plus the stored value if odd. */
export function alertCapChoices(cap) {
  const list = Array.isArray(cap?.choices) && cap.choices.length ? cap.choices.map(Number).filter(Number.isFinite) : [];
  if (cap?.value != null && !list.includes(Number(cap.value))) list.push(Number(cap.value));
  return ['', ...list.sort((a, b) => a - b).map(String)];
}

/** Body for POST ui-prefs/alert-cap from a select value ('' = no cap). Rejects anything that is not a whole number. */
export function alertCapBody(selected, source = 'athena') {
  if (selected === '' || selected == null) return {value: null, source};
  const value = Number(selected);
  if (!Number.isInteger(value) || value <= 0) throw new Error('Alerts per day must be a whole number or "No cap"');
  return {value, source};
}

const how = (row, fallback) => (row?.how_to_change ? String(row.how_to_change) : fallback);

/**
 * @param {{overview?: any, today?: any, testMode?: any, engine?: any, batch?: any, remoteViewer?: boolean|null, alertCap?: any}} input
 * @returns {Array<{id:string,name:string,state:'on'|'off'|'unknown',value:string,affects:string,change:string,detail:string,writable:boolean,readOnly:'safety'|'no-endpoint'|null,link?:string,choices?:string[],selected?:string}>}
 */
export function buildControls({overview = null, today = null, testMode = null, engine = null, batch = null, remoteViewer = null, alertCap = undefined} = {}) {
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
    affects: 'Orchestrator approval inbox: observe records signals only; submit turns each into an approvable UNPROVEN idea.',
    change: how(s['engine.mode'], 'Signal Engine Mode icon or `marketmind engine mode observe|submit` (Tools).'),
    detail: s['engine.mode']?.meaning || '',
  });

  // Telegram forwarding (core safety rule: stays OFF).
  const fwdCheck = c['Telegram forwarding OFF'];
  const fwd = s['alerts.forwarding'];
  const fwdState = fwdCheck ? (fwdCheck.status === 'PASS' ? 'off' : fwdCheck.status === 'FAIL' ? 'on' : 'unknown') : switchState(fwd?.value ?? fwd?.display);
  add({
    id: 'forwarding', name: 'Alert forwarding (Telegram)', state: fwdState,
    value: fwdState === 'on' ? 'ON' : fwdState === 'off' ? 'OFF' : (fwd?.display || 'not reported'),
    affects: 'Notifier / Telegram: whether approved alerts leave this machine. Stays OFF until you decide otherwise.',
    change: how(fwd, 'Service environment on the machine; restart outside market hours.'),
    detail: fwdCheck?.detail || fwd?.meaning || '',
  });

  // Alert budget (the daily/session cap of alerts entering the approval queue).
  const budget = s['alerts.budget'];
  add({
    id: 'alert-budget', name: 'Alerts per session (cap)', state: budget ? 'on' : 'unknown',
    value: budget?.value && typeof budget.value === 'object' && !Array.isArray(budget.value)
      ? Object.entries(budget.value).map(([k, v]) => `${k.replace(/_per_session$/, '').replace(/_/g, ' ')} ${v}`).join(' · ')
      : budget?.display || 'not reported',
    affects: 'Approval queue: how many stock/option ideas per session reach you; the rest are tracked, never shown.',
    change: how(budget, 'mia/config/ideas.yaml (notifications), through the validated settings route.'),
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

  // Personal trade alerts (your own Kite positions).
  const personal = s['alerts.personal_enabled'];
  add({
    id: 'personal-alerts', name: 'Personal trade alerts', state: switchState(personal?.value ?? personal?.display),
    value: personal?.display || 'not reported',
    affects: 'Trade Tracker: alerts about your own Kite positions (stop near, daily limit). Information only.',
    change: how(personal, 'Service environment on the machine; restart outside market hours.'),
    detail: personal?.meaning || '',
  });

  // Trading mode (SHADOW / PAPER / ALERT).
  const tmCheck = c['Trading mode SHADOW'];
  const tm = s['rules.trading_mode'];
  add({
    id: 'trading-mode', name: 'Trading mode', state: tmCheck?.status === 'PASS' ? 'off' : tmCheck?.status === 'FAIL' ? 'on' : 'unknown',
    value: tm?.display || (tmCheck?.status === 'PASS' ? 'SHADOW' : tmCheck?.detail || 'not reported'),
    affects: 'Orchestrator: SHADOW calculates and sends nothing; PAPER labels alerts; ALERT sends decision-support alerts. Never places orders.',
    change: how(tm, 'Service environment on the machine; restart outside market hours.'),
    detail: tmCheck?.detail || tm?.meaning || '',
  });

  // Replay / test mode.
  const tst = s['safety.test_mode'];
  add({
    id: 'test-mode', name: 'Replay / test mode',
    state: testMode ? (testMode.active ? 'on' : 'off') : switchState(tst?.value ?? tst?.display),
    value: testMode ? `${testMode.enabled ? 'enabled' : 'disabled'}${testMode.active ? ' · active' : ` · inactive (${String(testMode.reason || '').toLowerCase().replace(/_/g, ' ')})`}` : (tst?.display || 'not reported'),
    affects: 'Replay lab: marks everything TEST / HISTORICAL REPLAY and keeps replay data out of the live database.',
    change: how(tst, 'mia/replay_lab/settings.yaml (test_mode.enabled); MIA_TEST_MODE=0 forces it off.'),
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
    change: 'Schedule in Settings → Rules and limits (ops.batch_jobs); details on Batch jobs.',
    link: '/batches',
  });

  // Study schedule: a Windows scheduled task; no endpoint reports it.
  add({
    id: 'study', name: 'Study schedule', state: 'unknown', value: 'not visible here',
    affects: 'Nightly study/report run on this PC (Windows task).',
    change: 'Tools: scripts/Install-StudySchedule.ps1.',
  });

  // LAN / phone access: the switch is the Windows script; we only report what this browser shows.
  const phone = s['safety.phone_access'];
  add({
    id: 'lan', name: 'LAN / phone access', state: remoteViewer === true ? 'on' : 'unknown',
    value: remoteViewer === true ? 'ON (this page is open over the home Wi-Fi)' : remoteViewer === false ? 'not visible from this PC' : 'checking…',
    affects: 'Whether a phone on the home Wi-Fi can open MIA (passcode login).',
    change: how(phone, 'Tools: Enable/Disable Phone Access (scripts/Set-PhoneAccess.ps1).'),
  });

  // Phone / remote writes.
  const writes = s['safety.phone_writes'];
  add({
    id: 'phone-writes', name: 'Phone / remote changes', state: !writes?.display || String(writes.display).startsWith('not visible') ? 'unknown' : String(writes.display).startsWith('allow') ? 'on' : 'off',
    value: writes?.display || 'not reported',
    affects: 'Phone sessions: read-only (changes refused) until HTTPS is set up. Remote access: scripts/Set-RemoteAccess.ps1.',
    change: how(writes, 'Service environment on the machine.'),
    detail: writes?.meaning || '',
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
    change: 'AIAD app (AI & Data, this PC only).',
  });

  return out;
}

/** Rows that have no endpoint behind them (for the lead's list). The alert cap is the only writable row (T-385). */
export const NO_ENDPOINT = ['study', 'lan', 'learn'];
