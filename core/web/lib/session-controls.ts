// 6 Oct (UI review): Session control is the "control manager": one row per feature/service with its current state,
// who/what it affects and where it is changed. Pure helpers (tested without rendering).
//
// READ-ONLY. Every value comes from an EXISTING read endpoint:
//   GET /api/ideas/settings-overview  (settings registry rows: label, meaning, effective value, how_to_change)
//   GET /api/session/today                    (live checks: services, recorder, AI)
//   GET /api/ideas/test-mode           (replay/test mode active + reason)
//   GET /api/ideas/signal-engine       (engine health)
//   GET /api/ideas/batch-health        (after-close batch incidents)
// No write endpoint exists for these switches, and none is invented here: each row says where the change is made
// (Settings, a Windows Tools script, or the service environment) and WHY it is read-only (`readOnly`):
//   'safety'      - a safe default from CLAUDE.md (the observe-only engine): deliberately not
//                   switchable from a browser, even if an endpoint existed;
//   'no-endpoint' - no safe write endpoint exists yet.
// T-385 (user 7 Oct): the ONE real control is the alerts-per-day display cap, backed by the EXISTING
//   GET/POST /api/ideas/ui-prefs/alert-cap (orchestrator/alert_history_router.py, also used by the Orchestrator
//   dashboard's "Alerts/day" selector). It only collapses extra new-idea ACTION / INFO alerts in the feed (they stay in
//   the alert history); alerts about your own taken trades are never capped. It approves, sends and orders nothing.
// T-2509 W (owner 31 Oct 2026): the second control, your own daily-loss limit (GET/POST /api/ideas/ui-prefs/day-loss,
//   ideas/room_today.py; stored like the alerts-per-day cap, shared by every device; empty clears it). It only colours the
//   Desk's Room today (amber near it, red past it); it never blocks, gates or sizes a trade (D-006).
// T-2430 (owner 31 Oct 2026): beside it, the two live option-bar switches (SWITCH_CONTROLS below), flipped in session
//   with no deploy; they change where option prices come from, never an approval, a size or an order.

import {sentenceMoney} from './ui-core/money.js';

// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
/** One row of System › Settings' controls list (components/settings). */
export type ControlRow = Served;
type SwitchSpec = {name: string; id: string; title: string; labels: Record<string, string>; affects: string};
const yes = (v: unknown): boolean => ['true', 'yes', 'on', '1', 'enabled'].includes(String(v ?? '').trim().toLowerCase());
const no = (v: unknown): boolean => ['false', 'no', 'off', '0', 'disabled'].includes(String(v ?? '').trim().toLowerCase());

function byId(overview: Served | null | undefined): Record<string, Served> {
  const rows = Array.isArray(overview?.settings) ? overview.settings : [];
  return Object.fromEntries(rows.map((r: Served) => [r.id, r]));
}

function checkMap(today: Served | null | undefined): Record<string, Served> {
  return Object.fromEntries((today?.checks || []).map((c: Served) => [c.name, c]));
}

/** on | off | unknown from a yes/no-like value. */
export function switchState(value: unknown): 'on' | 'off' | 'unknown' {
  if (yes(value)) return 'on';
  if (no(value)) return 'off';
  return 'unknown';
}

export const ALERT_CAP_PATH = '/api/ideas/ui-prefs/alert-cap';
const SAFETY_ROWS = new Set(['engine']);

/** Choices for the alert-cap select: '' (no cap) first, then the server's choices, plus the stored value if odd. */
export function alertCapChoices(cap: Served | null | undefined): string[] {
  const list: number[] = Array.isArray(cap?.choices) && cap.choices.length ? cap.choices.map(Number).filter(Number.isFinite) : [];
  if (cap?.value != null && !list.includes(Number(cap.value))) list.push(Number(cap.value));
  return ['', ...list.sort((a, b) => a - b).map(String)];
}

/** Body for POST ui-prefs/alert-cap from a select value ('' = no cap). Rejects anything that is not a whole number. */
export function alertCapBody(selected: unknown, source: string = 'web'): {value: number | null; source: string} {
  if (selected === '' || selected == null) return {value: null, source};
  const value = Number(selected);
  if (!Number.isInteger(value) || value <= 0) throw new Error('Alerts per day must be a whole number or "No cap"');
  return {value, source};
}

export const DAY_LOSS_PATH = '/api/ideas/ui-prefs/day-loss';

/** Body for POST ui-prefs/day-loss from the typed rupees ('' = no limit). Rejects anything that is not more than 0. */
export function dayLossBody(text: unknown, source: string = 'web'): {value: number | null; source: string} {
  const raw = String(text ?? '').replace(/[₹,\s]/g, '');
  if (raw === '') return {value: null, source};
  const value = Number(raw);
  if (!Number.isFinite(value) || value <= 0) throw new Error('The daily loss limit must be rupees more than 0, or empty for no limit');
  return {value, source};
}

// T-2430 (owner 31 Oct 2026): the two live option-bar switches, changed in session with no deploy (GET
// /api/ideas/ui-prefs/switches, POST .../switches/<name>; core/ideas/runtime_switches.py). Owner only: a viewer's write is
// refused by the web proxy and by decisions. They apply on the next pass, within a minute.
export const SWITCHES_PATH = '/api/ideas/ui-prefs/switches';
const ON_OFF: Record<string, string> = {true: 'on', false: 'off'};
export const SWITCH_CONTROLS: SwitchSpec[] = [
  {
    name: 'option_bars_source', id: 'option-bars', title: 'Option bars from',
    labels: {kite_history: 'Kite history', measure: 'Measure', stream: 'Live stream'},
    affects: 'Where decisions get the minute-by-minute prices of option contracts. Kite history: asked from Kite every minute. Measure: still from Kite, with the live stream checked beside it (no idea changes). Live stream: from the live price stream, and from Kite only for a minute the stream missed. Applies at once (within a minute), no deploy.',
  },
  {
    name: 'option_bars_lease_picks', id: 'lease-picks', title: 'Subscribe the fast pass\'s contracts',
    labels: {on: 'On', off: 'Off'},
    affects: 'Whether the option contracts the fast pass is checking are added to the live price stream, so their prices can come from it (with Option bars from Measure or Live stream). Off: their prices come from Kite. Positions keep their place in the stream either way. Applies at once (within a minute), no deploy.',
  },
  // T-1082 (owner 1 Nov 2026): one switch hides every AI element of the trader's pages for a client demo (lib/ai-visibility.ts)
  {
    name: 'ai_hidden', id: 'ai-hidden', title: 'Hide AI for a demo',
    labels: {on: 'On (AI hidden)', off: 'Off (AI shown)'},
    affects: 'On: the pages draw no AI element: the AI note in Ideas, the Home research answer, the News AI summaries and the AI links in the menu. Off: AI shows as usual, each answer labelled with its provider. Nothing else changes: ideas, alerts and every figure are the same either way. Pages follow within a minute, no deploy.',
  },
];

// T-3299 MM-MVP-003 + 029: one on / off switch per option-lane scenario (scenario.<ID>, listed by the server from
// option_lane.scenarios). Owner decision 12 Nov 2026 18:45: "OFF only in session" -- off at any time; on is refused
// by the ideas service inside the change freeze (its plain reason is shown under the select) and allowed after.
export const SCENARIO_PREFIX = 'scenario.';
// T-3426 (owner 13 Nov 2026): one on / off switch per live My strategy (strategy.<FAMILY>), the same rule; flipped on Research › Results
export const STRATEGY_PREFIX = 'strategy.';
const SCENARIO_LABELS: Record<string, string> = {on: 'On', off: 'Off'};
const scenarioSpec = (name: string, sw?: Served | null): SwitchSpec => ({
  name, id: `scenario-${name.slice(SCENARIO_PREFIX.length)}`,
  title: `Options scenario ${name.slice(SCENARIO_PREFIX.length)}: ${sw?.label || name.slice(SCENARIO_PREFIX.length)}`,
  labels: SCENARIO_LABELS,
  affects: `Whether this options-lane scenario${sw?.maturity ? ` (${sw.maturity})` : ''} decides and alerts. Off works at any time; on only after market hours (the change freeze). Its settings and their hash do not change. Applies within a minute, no deploy.`,
});

/** A switch value as the select holds it ('on' / 'off' for on/off switches). */
const choiceOf = (value: unknown): string => (typeof value === 'boolean' ? ON_OFF[String(value)] : String(value ?? ''));

/** Body for POST ui-prefs/switches/<name> from a select value; refuses a value that is not one of the switch's choices. */
export function switchBody(name: string, selected: string, source: string = 'web'): {value: unknown; source: string} {
  const spec: {labels: Record<string, string>} | undefined = String(name).startsWith(SCENARIO_PREFIX) ? scenarioSpec(name)
    : String(name).startsWith(STRATEGY_PREFIX) ? {labels: SCENARIO_LABELS} : SWITCH_CONTROLS.find(s => s.name === name);
  if (!spec || !(selected in spec.labels)) throw new Error(`Choose one of: ${spec ? Object.values(spec.labels).join(', ') : 'nothing'}`);
  return {value: selected === 'on' ? true : selected === 'off' ? false : selected, source};
}

/** The switch rows of the controls. switches: undefined = still loading, null = endpoint unreadable (read-only). */
function switchRows(switches: Served | null | undefined): ControlRow[] {
  const known = Boolean(switches) && typeof switches === 'object';
  const scenarios = known ? Object.keys(switches as Served).filter(n => n.startsWith(SCENARIO_PREFIX)).map(n => scenarioSpec(n, (switches as Served)[n])) : [];
  return [...SWITCH_CONTROLS, ...scenarios].map(({name, id, title, labels, affects}) => {
    const sw = known ? (switches as Served)[name] : null;
    const current = sw ? choiceOf(sw.value) : '';
    const word = (v: unknown): string => labels[choiceOf(v)] || 'not set';
    const changed = sw?.set_at
      ? ` · changed ${String(sw.set_at).slice(0, 16).replace('T', ' ')} UTC by ${sw.set_by || 'the owner'}${sw.previous != null ? ` (was ${word(sw.previous)})` : ''}`
      : ' · the value in the settings file; you have not changed it here';
    return {
      id, name: title, state: !sw ? 'unknown' : current === 'off' || current === 'kite_history' ? 'off' : 'on',
      value: sw ? `${word(sw.value)}${changed}` : switches === null ? 'not reported (ideas service unreachable)' : 'checking…',
      affects, change: 'Here, by you only (one saved value for every device); viewers see it but cannot change it.',
      // T-3964: the line beside the select says only what the select does not ('Off (AI shown)' once, not twice)
      note: sw ? changed.replace(/^ · /, '') : '',
      detail: '', writable: Boolean(sw), readOnly: sw ? null : 'no-endpoint', switchName: name,
      choices: sw ? Object.keys(labels) : [], labels, selected: current,
    };
  });
}

const how = (row: Served | null | undefined, fallback: string): string => (row?.how_to_change ? String(row.how_to_change) : fallback);

/**
 * @param {{overview?: any, today?: any, testMode?: any, engine?: any, batch?: any, alertCap?: any}} input
 * @returns {Array<{id:string,name:string,state:'on'|'off'|'unknown',value:string,affects:string,change:string,detail:string,writable:boolean,readOnly:'safety'|'no-endpoint'|null,link?:string,choices?:string[],selected?:string}>}
 */
export function buildControls({overview = null, today = null, testMode = null, engine = null, batch = null, alertCap = undefined, dayLoss = undefined, switches = undefined}: {
  overview?: Served | null; today?: Served | null; testMode?: Served | null; engine?: Served | null; batch?: Served | null;
  alertCap?: Served | null; dayLoss?: Served | null; switches?: Served | null} = {}): ControlRow[] {
  const s = byId(overview);
  const c = checkMap(today);
  const out: ControlRow[] = [];
  const add = (row: ControlRow) => out.push({writable: false, detail: '', readOnly: SAFETY_ROWS.has(row.id) ? 'safety' : 'no-endpoint', ...row});

  // Signal engine mode: observe = record only, submit = approvable ideas. "off" when the engine is not running.
  const mode = s['engine.mode']?.display || s['engine.mode']?.value;
  const health = engine?.health?.status;
  add({
    id: 'engine', name: 'market data collector',
    state: !mode ? 'unknown' : String(mode).startsWith('submit') ? 'on' : 'off',
    value: `${mode ? `mode ${mode}` : 'mode not reported'}${health ? ` · engine ${String(health).toLowerCase()}` : ''}`,
    affects: 'ideas service approval inbox: observe records signals only; submit turns each into an approvable idea that is not proven yet.',
    change: how(s['engine.mode'], 'market data collector Mode icon or `marketmind engine mode observe|submit` (Tools).'),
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
    state: capKnown && alertCap ? (alertCap.value == null ? 'off' : 'on') : 'unknown',
    value: capKnown && alertCap ? (alertCap.value == null ? 'No cap' : `${alertCap.value} per day`) + (alertCap.set_at ? ` · set ${String(alertCap.set_at).slice(0, 16).replace('T', ' ')} UTC${alertCap.source ? ` from ${alertCap.source}` : ''}` : '')
      : alertCap === null ? 'not reported (ideas service unreachable)' : 'checking…',
    affects: 'Alert feed only: after this many new-idea ACTION / INFO alerts today the rest collapse into one line and stay in the alert history. Alerts about your own taken trades are never capped. Nothing is approved, sent or ordered.',
    change: 'Here, or the Alerts/day selector on the ideas service dashboard (same saved value for every device).',
    detail: capKnown && alertCap?.rule ? String(alertCap.rule) : '',
    writable: capKnown, readOnly: capKnown ? null : 'no-endpoint',
    choices: capKnown ? alertCapChoices(alertCap) : [],
    selected: capKnown && alertCap?.value != null ? String(alertCap.value) : '',
  });

  // T-2509 W: your own daily-loss limit (warning only). dayLoss: undefined = still loading, null = endpoint unreadable.
  const lossKnown = Boolean(dayLoss) && typeof dayLoss === 'object';
  const limit = lossKnown && typeof dayLoss?.value === 'number' && dayLoss.value > 0 ? (dayLoss.value as number) : null;
  out.push({
    id: 'day-loss', name: 'Daily loss limit (warning only)',
    state: lossKnown ? (limit === null ? 'off' : 'on') : 'unknown',
    value: lossKnown ? (limit === null ? 'No limit' : `${sentenceMoney(limit)} per day`) + (dayLoss?.set_at ? ` · set ${String(dayLoss.set_at).slice(0, 16).replace('T', ' ')} UTC${dayLoss.source ? ` from ${dayLoss.source}` : ''}` : '')
      : dayLoss === null ? 'not reported (ideas service unreachable)' : 'checking…',
    affects: 'Ideas › Room today only: amber near this limit, red past it. It only warns: it never blocks, gates or sizes a trade, and nothing is approved, sent or ordered.',
    change: 'Here (one saved value for every device); leave it empty for no limit.',
    detail: '', input: 'rupees',
    writable: lossKnown, readOnly: lossKnown ? null : 'no-endpoint',
    choices: [], selected: limit === null ? '' : String(limit),
  });

  // T-2430: next to the daily-loss limit, the two live option-bar switches
  out.push(...switchRows(switches));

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
    affects: 'Timing evidence for the after-market review (reads the ideas service inbox only). Starts itself at 08:50.',
    change: 'Starts automatically; manual start in docs/OPERATIONS.md section 1 (mm start).',
  });

  // After-close batch jobs.
  const incidents = (batch?.alerts || []).length;
  add({
    id: 'batches', name: 'Batch jobs', state: batch ? 'on' : 'unknown',
    value: batch ? (incidents ? `${incidents} incident(s) or warning(s)` : 'no incidents') : 'not reported',
    affects: 'After-close data (candles, ban list, calendars) used by the next session.',
    change: 'Every job, its last run and its failure: System › Jobs.',
    link: '/system#jobs-chain',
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
    affects: 'ideas service dashboard: plain-words explanations next to each card. Display only.',
    change: 'The Learn ON/OFF switch on the ideas service dashboard (remembered in that browser).',
  });

  // AI explanation service (AIAD).
  const ai = c['AI analysis (local)'];
  add({
    id: 'ai', name: 'AI analysis (local)', state: ai?.status === 'PASS' ? 'on' : ai?.status === 'FAIL' ? 'off' : 'unknown',
    value: ai?.detail || 'not reported',
    affects: 'Explanations only (local model). AI never approves a trade.',
    change: 'AI page in this app (top tab AI); start or stop it with scripts\\mm.ps1 ai on|off.',
  });

  return out;
}

