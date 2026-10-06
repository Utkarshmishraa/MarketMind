// 6 Oct (UI review): Session control is the "control manager": one row per feature/service with its current state,
// who/what it affects and where it is changed. Pure helpers (tested without rendering).
//
// READ-ONLY. Every value comes from an EXISTING read endpoint:
//   GET /api/orchestrator/settings-overview  (settings registry rows: label, meaning, effective value, how_to_change)
//   GET /api/session/today (Athena)           (live checks: trading mode, forwarding, recorder, AI)
//   GET /api/orchestrator/test-mode           (replay/test mode active + reason)
//   GET /api/orchestrator/signal-engine       (engine health)
//   GET /api/orchestrator/batch-health        (after-close batch incidents)
// No write endpoint exists for any of these switches, and none is invented here: each row says where the change is
// made (Settings, a Windows Tools script, or the service environment). `writable` is false on every row.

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

const how = (row, fallback) => (row?.how_to_change ? String(row.how_to_change) : fallback);

/**
 * @param {{overview?: any, today?: any, testMode?: any, engine?: any, batch?: any, remoteViewer?: boolean|null}} input
 * @returns {Array<{id:string,name:string,state:'on'|'off'|'unknown',value:string,affects:string,change:string,detail:string,writable:false,link?:string}>}
 */
export function buildControls({overview = null, today = null, testMode = null, engine = null, batch = null, remoteViewer = null} = {}) {
  const s = byId(overview);
  const c = checkMap(today);
  const out = [];
  const add = (row) => out.push({writable: false, detail: '', ...row});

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

/** Rows that have no endpoint behind them (for the lead's list). */
export const NO_ENDPOINT = ['study', 'lan', 'learn'];
