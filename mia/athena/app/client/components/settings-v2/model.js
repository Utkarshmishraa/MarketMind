// T-397 Settings v2: pure functions (no I/O; unit-tested). Every value comes from the settings registry
// (/api/orchestrator/settings-overview), the risk budget (/api/orchestrator/risk-budget, T-400), Athena's Kite status
// or the session schedule. A missing input is UNAVAILABLE with its reason, never a default figure.
import {hm, hmText, istNow, phaseAt} from '../dashboard-v2/schedule';

export const UNAVAILABLE = 'UNAVAILABLE';

// ── Kite session (trader review must-fix 3) ──────────────────────────────────────────────────────────────────────────
// Primary source: Kite Connect v3 "User" docs say the access token expires at 6 AM on the next day.
export const KITE_DOC = Object.freeze({
  sessionEndIst: '06:00',
  source: 'kite.trade/docs/connect/v3/user/',
  url: 'https://kite.trade/docs/connect/v3/user/',
  read: '8 Oct 2026',
});

const IN_MARKET = new Set(['OPENING', 'SESSION', 'AUCTION', 'POSTAUCTION']);

/** "06:00 tomorrow" or "06:00 today" (before 06:00 IST a session from yesterday still runs until 06:00 today). */
export function sessionValidUntil(now) {
  const clock = istNow(now);
  const end = hm(KITE_DOC.sessionEndIst);
  if (!clock || end === null) return `${KITE_DOC.sessionEndIst} the next day`;
  return clock.minutes < end ? `${KITE_DOC.sessionEndIst} today` : `${KITE_DOC.sessionEndIst} tomorrow`;
}

/**
 * The connection state shown first on the page.
 * {code, tag, tone, line, banner, attention, login, step2}
 *   code: UNREADABLE | DEV_PC | NOT_CONFIGURED | CONNECTED | UNVERIFIED | ENDED_IN_SESSION | BEFORE_OPEN | EXPIRED
 */
export function kiteState({status, statusError = '', phase = null, machineRole = null, now = Date.now(), frozenAt = null}) {
  const docs = `Kite Connect docs, read ${KITE_DOC.read}`;
  const preopen = phase?.times?.preopen ? hmText(phase.times.preopen[0]) : null;
  const before = preopen ? `before ${preopen}` : 'before the pre-open (time UNAVAILABLE: session schedule unreadable)';
  const noticed = istNow(now) ? hmText(istNow(now).minutes) : '';
  const dev = machineRole === 'dev';
  const base = {step2: !dev, login: 'Open Kite login'};
  if (dev) {
    return {...base, code: 'DEV_PC', tag: 'DO NOT LOG IN', tone: 'act', attention: false,
      line: 'Development PC: never log in here. Kite allows one session per API key, so a login here logs the live machine out.',
      banner: null};
  }
  if (!status) {
    return {...base, code: 'UNREADABLE', tag: UNAVAILABLE, tone: 'act', attention: true,
      line: `Kite status unreadable${statusError ? ` (${statusError})` : ''}. This is not the same as disconnected.`, banner: null};
  }
  if (!status.hasApiKey) {
    return {...base, code: 'NOT_CONFIGURED', tag: 'NOT CONNECTED', tone: 'act', attention: true,
      line: 'No API key saved on this machine yet: start with step 1.', banner: null};
  }
  if (status.connected) {
    return {...base, code: 'CONNECTED', tag: 'CONNECTED', tone: 'ok', attention: false, login: 'Log in again',
      line: `Connected (checked ${noticed} by a live call) · valid until ${sessionValidUntil(now)} (${docs}) · login time not reported by Athena`,
      banner: null};
  }
  if (status.tokenUnverified) {
    return {...base, code: 'UNVERIFIED', tag: 'UNVERIFIED', tone: 'act', attention: true,
      line: 'Kite could not be reached to check the session. That is not the same as expired: check again shortly.', banner: null};
  }
  // A key is saved but no valid session: why depends on the time of day.
  if (phase && IN_MARKET.has(phase.id)) {
    const frozen = frozenAt ? `from ${frozenAt}` : '(no start-of-day cash was read today)';
    return {...base, code: 'ENDED_IN_SESSION', tag: 'ENDED', tone: 'crit', attention: true, login: 'Log in again now',
      line: `Session ended (noticed ${noticed}) · invalidated during the session`,
      banner: `Kite session ended (noticed ${noticed}) · quotes, fills and positions stopped · today's 1R stays frozen ${frozen} · log in again now (step 2, live PC).`};
  }
  if (phase && (phase.id === 'EARLY' || phase.id === 'PREOPEN')) {
    return {...base, code: 'BEFORE_OPEN', tag: 'LOG IN', tone: 'act', attention: true,
      line: `Expired at ${KITE_DOC.sessionEndIst} (${docs}) · log in ${before} so today's start-of-day cash can be read`,
      banner: `Log in ${before} so today's start-of-day cash can be read.`};
  }
  return {...base, code: 'EXPIRED', tag: 'EXPIRED', tone: 'act', attention: true,
    line: `Expired: a Kite session ends at ${KITE_DOC.sessionEndIst} IST the next day (${docs}). Next trading day: log in from step 2 ${before}.`,
    banner: null};
}

/** The key hint, one labelled form: the first 4 characters then dots (never the key). */
export function keyHintText(hint) {
  const text = String(hint || '').replace(/[…·.]+$/u, '');
  if (!text) return 'none saved';
  return `${text.slice(0, 4)}···· (first 4 characters shown)`;
}

/** Likely cause of a failed read-only permission probe (review should-fix). Plan contents are UNVERIFIED here. */
export const PROBE_LABEL = {profile: 'Profile', margins: 'Margins', quoteLtp: 'LTP', quote: 'Quote', historical: 'Historical candles'};
export function probeCause(check, status) {
  if (!check || check.ok) return '';
  const code = Number(check.httpStatus);
  const msg = String(check.message || '');
  if (code === 403 && /insufficient permission/i.test(msg)) {
    return 'the Kite Connect app is not allowed this data: the plan may not include it (plan contents UNVERIFIED; see kite.trade)';
  }
  if (code === 403 && (/token|expired/i.test(msg) || !msg)) return 'the session has ended or the token was rejected: log in again (step 2)';
  if (code === 403) {
    return ['quote', 'quoteLtp', 'historical'].includes(check.name)
      ? 'market data may not be part of the Kite Connect plan (plan contents UNVERIFIED; see kite.trade)'
      : 'Kite refused the call (403)';
  }
  if (code === 429) return 'Kite rate limit: try again in a minute';
  if (code >= 500) return 'Kite server error: try again shortly';
  if (!code) return status?.connected === false ? 'no valid session' : `Kite unreachable${msg ? ` (${msg.slice(0, 80)})` : ''}`;
  return msg ? msg.slice(0, 120) : `HTTP ${code}`;
}

// ── enforcement chips (trader review must-fix 6) ─────────────────────────────────────────────────────────────────────
// Registry id -> the idea-gate check it feeds (orchestrator/ideas/risk_gate.py). Whether a check can be overridden is
// read from risk.yaml idea_gate (non_overridable_checks / non_blocking_checks / min_override_chars), never from here.
export const CHECK_FOR = Object.freeze({
  'limits.no_trade_opening': 'opening_window',
  'limits.last_entry_time': 'last_entry_time',
  'rules.max_premium_chase_pct': 'premium_chase',
  'rules.max_spread_pct': 'bid_ask_spread',
  'rules.min_option_volume': 'option_volume',
  'rules.min_option_oi': 'option_oi',
  'rules.min_days_to_expiry_option': 'expiry',
  'rules.approval_quote': 'quote_vs_levels',
  'rules.min_risk_reward': 'risk_reward',
  'rules.rr_basis': 'risk_reward',
});

export const CHIP_HELP = {
  NEVER: 'A gate that blocks with no override: no written reason can approve (risk.yaml idea_gate.non_overridable_checks).',
  OVERRIDE: 'A gate that blocks approval unless you write a reason; the reason is logged and reviewed (risk.yaml idea_gate.min_override_chars).',
  ENFORCED: 'Code reads this value and acts on it (blocks, limits, schedules or delivers).',
  ADVISORY: 'Shown, never blocks (D-006).',
  ADVISORY_OFF: 'An advisory feature that is switched off: nothing is shown or blocked by it.',
  NOT_BLOCKING: 'Shown on the card; listed in risk.yaml idea_gate.non_blocking_checks, so it never blocks.',
  NOT_ENFORCED: 'No code reads this value, or no blocking path does: it is not a protection.',
  BROKER: "The broker's rule, not MarketMind's: shown as a dated fact; MarketMind places and squares off nothing.",
  SCHEDULE: 'The exchange schedule (config/session_schedule.yaml, primary NSE sources): every service follows it.',
  ENV_ONLY: 'Set in the service environment on the machine only; never from a browser or a phone.',
  UNKNOWN: 'The registry does not say whether code uses this setting: do not treat it as a protection.',
};

/** The idea-gate block (risk.yaml idea_gate) from the registry row rules.risk_gate_details, or null. */
export function gateBlock(rows) {
  const row = (rows || []).find(r => r?.id === 'rules.risk_gate_details');
  const v = row?.value;
  return v && typeof v === 'object' && !Array.isArray(v) ? v : null;
}

const list = v => (Array.isArray(v) ? v.map(String) : null);

/** {code, label, tone, help} for one registry row (or a derived gate check). */
export function enforcementChip(row, gate, check = CHECK_FOR[row?.id]) {
  const never = list(gate?.non_overridable_checks);
  const nonBlocking = list(gate?.non_blocking_checks);
  const minChars = Number.isFinite(gate?.min_override_chars) ? gate.min_override_chars : null;
  const make = (code, label, tone) => ({code, label, tone, help: CHIP_HELP[code]});
  if (row?.id === 'limits.broker_rules') return make('BROKER', 'BROKER FACT', 'mute');
  if (row?.source_kind === 'schedule') return make('SCHEDULE', 'EXCHANGE SCHEDULE', 'info');
  if (check && nonBlocking?.includes(check)) return make('NOT_BLOCKING', 'ADVISORY · not blocking', 'dec');
  const enf = row?.enforcement;
  if (enf === 'ENFORCED') {
    if (check && never?.includes(check)) return make('NEVER', 'ENFORCED · never overridable', 'crit');
    if (check) {
      if (!never) return make('ENFORCED', 'ENFORCED · override rule UNAVAILABLE (idea_gate unreadable)', 'act');
      return make('OVERRIDE', `ENFORCED · override with written reason${minChars ? ` (${minChars}+ characters)` : ''}`, 'ok');
    }
    if (row?.id === 'rules.trading_mode') return make('ENV_ONLY', 'ENFORCED · environment only', 'ok');
    if (row?.id === 'rules.risk_gate_mode') {
      return row.value === 'enforce' ? make('ENFORCED', 'ENFORCED · fail closed', 'ok') : make('ADVISORY', `ADVISORY (${row.value ?? 'mode unknown'})`, 'act');
    }
    return make('ENFORCED', 'ENFORCED', 'ok');
  }
  if (enf === 'ADVISORY') {
    if (row?.id === 'limits.guardrails_enabled' && row.value === false) return make('ADVISORY_OFF', 'ADVISORY · OFF', 'mute');
    return make('ADVISORY', 'ADVISORY', 'dec');
  }
  if (enf === 'NOT_ENFORCED') return make('NOT_ENFORCED', 'NOT ENFORCED', 'act');
  return make('UNKNOWN', 'enforcement unknown', 'act');
}

// ── the key rows (review must-fix 6 and 7: the missing gate rows, on the corrected T-400 basis) ─────────────────────
const rupees = v => (Number.isFinite(v) ? `₹${Math.round(v).toLocaleString('en-IN')}` : null);
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const shown = (row) => {
  if (!row) return null;
  if (row.display !== undefined && row.display !== null && row.display !== '') return String(row.display);
  return row.value === null || row.value === undefined ? null : String(row.value);
};

/**
 * The rules the trader needs when a gate blocks at 10:58, in five groups, each with value, recommendation, meaning,
 * chip and source key. `rows` = overview.settings; `schedule` = phaseAt(...).times (may be null).
 */
export function keyRows(rows, {times = null, eraId = null} = {}) {
  const byId = Object.fromEntries((rows || []).filter(r => r && r.id).map(r => [r.id, r]));
  const gate = gateBlock(rows);
  const out = [];
  const add = (spec) => {
    const row = spec.id ? byId[spec.id] : null;
    const missing = spec.id && !row;
    const value = missing ? `${UNAVAILABLE} (registry row ${spec.id} missing)` : (spec.value ? spec.value(row) : shown(row));
    const chipRow = spec.chipRow ? spec.chipRow(row) : row;
    out.push({
      key: spec.key || spec.id, label: spec.label, group: spec.group,
      value: value ?? `${UNAVAILABLE} (not in the registry answer)`,
      rec: spec.rec ? spec.rec(row) : '', meaning: spec.meaning, source: spec.source,
      chip: missing && !spec.chipRow ? enforcementChip(null, gate) : enforcementChip(chipRow || {}, gate, spec.check ?? CHECK_FOR[spec.id]),
    });
  };
  const gateValue = (fn) => (gate ? fn(gate) : `${UNAVAILABLE} (risk.yaml idea_gate unreadable)`);
  const capBlock = byId['limits.capital_base']?.value;

  // Risk and sizing (all ADVISORY by design, D-006)
  add({id: 'limits.risk_pct', label: 'Risk per trade (1R)', group: 'Risk and sizing',
    value: r => (num(r.value) !== null ? `${r.value} %` : shown(r)), rec: () => 'your setting · recommended 0.5-1 % (T-400 §8)',
    meaning: '1R = this percent of the base (start-of-day cash, capped). Never clamped; there is no rupee ceiling.',
    source: 'risk_budget.yaml risk_budget.risk_pct'});
  add({id: 'limits.daily_limit_r', label: 'Daily loss budget', group: 'Risk and sizing',
    value: r => (num(r.value) !== null ? `${r.value} R` : shown(r)), rec: () => 'your setting · recommended 2-3 R (practitioner convention)',
    meaning: 'Used = realised net loss + loss if every stop fills, from entry, charges included. An alert when used, never a block.',
    source: 'risk_budget.yaml risk_budget.daily_limit_r; T-400 review M1'});
  add({id: 'limits.risk_budget', key: 'max_capital_per_trade_pct', label: 'Capital cap per trade', group: 'Risk and sizing',
    value: r => (num(r?.value?.max_capital_per_trade_pct) !== null ? `${r.value.max_capital_per_trade_pct} % of the base` : null),
    rec: () => 'your setting · no published standard',
    meaning: 'The most premium in one trade, as a percent of the base; the worst case (premium to zero) is shown in R beside it.',
    source: 'risk_budget.yaml risk_budget.max_capital_per_trade_pct'});
  add({id: 'limits.capital_base', key: 'trading_capital_cap_rupees', label: 'Trading capital cap', group: 'Risk and sizing',
    value: r => rupees(num(r?.value?.trading_capital_cap_rupees)) || 'not set (the Kite figure alone is the base)',
    rec: () => 'your setting (open question 2)',
    meaning: `Base = the lower of the Kite opening balance (less collateral while the relation is ${capBlock?.collateral_in_opening_balance || 'UNVERIFIED'}) and this figure, never the higher.`,
    source: 'risk_budget.yaml risk_budget.equity.trading_capital_cap_rupees'});
  add({id: 'limits.guardrails_enabled', label: 'Personal guardrails', group: 'Risk and sizing',
    value: r => (r.value === true ? 'on' : r.value === false ? 'off' : shown(r)), rec: () => 'D-006',
    meaning: 'Optional advisory warnings from your own trades; nothing is blocked.', source: 'guardrails.yaml enabled'});

  // Idea gate
  add({id: 'rules.risk_gate_mode', label: 'Idea gate mode', group: 'Idea gate', rec: () => 'fail closed',
    meaning: 'enforce: a FAIL or UNAVAILABLE check blocks approval; a never-overridable FAIL cannot be approved at all.',
    source: 'risk.yaml idea_gate.mode'});
  add({id: 'rules.risk_gate_details', key: 'fo_ban', label: 'F&O ban', group: 'Idea gate', check: 'fo_ban',
    value: () => gateValue(g => `NSE ban list · exempt: ${(list(g.ban_exempt_underlyings) || []).join(', ') || 'none listed'}`),
    meaning: 'A banned underlying fails; an unloaded list is UNAVAILABLE (fails closed).', source: 'risk.yaml idea_gate (fo_ban, non_overridable_checks)'});
  add({id: 'rules.min_days_to_expiry_option', label: 'Days to expiry', group: 'Idea gate',
    value: r => (num(r.value) !== null ? `${r.value} day${r.value === 1 ? '' : 's'} minimum` : shown(r)), rec: () => 'calendar days',
    meaning: 'No fresh entry on the expiring contract; an expired contract always fails.', source: 'risk.yaml option_quality.min_days_to_expiry'});
  add({id: 'rules.risk_gate_details', key: 'market_session', label: 'Market session', group: 'Idea gate', check: 'market_session',
    value: () => (times?.foCont ? `F&O ${hmText(times.foCont[0])}-${hmText(times.foCont[1])}` : `${UNAVAILABLE} (session schedule unreadable)`),
    rec: () => (eraId ? `schedule era ${eraId}` : ''), meaning: 'No approval outside the exchange session.',
    source: 'risk.yaml idea_gate (market_session); session_schedule.yaml'});
  add({id: 'rules.approval_quote', label: 'Quote vs levels', group: 'Idea gate',
    value: r => (r.value && typeof r.value === 'object'
      ? `live quote ≤ ${r.value.max_quote_age_seconds} s old · ≤ ${r.value.max_entry_drift_percent} % from entry` : shown(r)),
    meaning: 'A card whose stop or T2 is already crossed by the live price, or whose quote is missing, is never approvable.',
    source: 'ideas.yaml approval_quote; risk.yaml quote_vs_levels'});
  add({id: 'rules.max_premium_chase_pct', label: 'Max premium chase', group: 'Idea gate',
    value: r => (num(r.value) !== null ? `${r.value} %` : shown(r)), rec: r => String(r?.status || '').toLowerCase(),
    meaning: 'An ask above the card entry by more than this blocks approval.', source: 'risk.yaml entry.max_premium_chase_percent'});
  add({id: 'limits.last_entry_time', label: 'Last new entry', group: 'Idea gate', rec: () => 'policy',
    meaning: 'No new entries after this time (IST).', source: 'risk.yaml entry.last_new_entry_time_ist'});
  add({id: 'rules.risk_gate_details', key: 'equity_cutoff', label: 'Equity entry cut-off', group: 'Idea gate', check: 'last_entry_time',
    value: () => gateValue(g => {
      const n = num(g.equity_entry_cutoff_minutes_before_close);
      if (n === null) return `${UNAVAILABLE} (equity_entry_cutoff_minutes_before_close missing)`;
      return times?.cmClose != null ? `${hmText(times.cmClose - n)} (${n} min before the ${hmText(times.cmClose)} cash close)` : `${n} min before the cash close (close time UNAVAILABLE)`;
    }),
    meaning: 'No stock idea is approvable after this time.', source: 'risk.yaml idea_gate.equity_entry_cutoff_minutes_before_close'});
  add({id: 'limits.no_trade_opening', label: 'Opening window', group: 'Idea gate',
    value: r => (num(r.value) !== null ? `${r.value} min${times?.open != null ? ` (${hmText(times.open)}-${hmText(times.open + r.value)})` : ''}` : shown(r)),
    meaning: 'No new entries in the first minutes after the open.', source: 'risk.yaml session_rules.opening_session_no_trade_minutes'});
  add({id: 'rules.max_spread_pct', label: 'Bid-ask spread', group: 'Idea gate',
    value: r => (num(r.value) !== null ? `${r.value} % of premium` : shown(r)), rec: r => String(r?.status || '').toLowerCase(),
    meaning: 'A wider spread is too costly to trade.', source: 'risk.yaml option_quality.max_bid_ask_spread_percent'});
  add({id: 'rules.min_option_volume', label: 'Option volume', group: 'Idea gate',
    value: r => (num(r.value) !== null ? `${r.value} contracts` : shown(r)), meaning: 'Minimum contracts traded today.',
    source: 'risk.yaml option_quality.min_option_volume'});
  add({id: 'rules.min_option_oi', label: 'Open interest', group: 'Idea gate',
    value: r => (num(r.value) !== null ? `${r.value} contracts` : shown(r)), meaning: 'Minimum open contracts.',
    source: 'risk.yaml option_quality.min_option_oi'});
  add({id: 'rules.min_risk_reward', label: 'Reward : risk', group: 'Idea gate',
    value: r => `${shown(r) ?? UNAVAILABLE} to ${String(byId['rules.rr_basis']?.value || '?').toUpperCase()}`,
    meaning: 'Shown on every card; not blocking.', source: 'risk.yaml entry.min_risk_reward, entry.rr_basis'});
  add({id: 'rules.backtest_gate_mode', label: 'Backtest gate', group: 'Idea gate', rec: () => 'switching needs T-187 evidence and you',
    meaning: 'Verdict shown; holds nothing in shadow mode.', source: 'risk.yaml backtest_gate.mode'});

  // Alerts
  add({id: 'alerts.quote_stale', label: 'Quote stale after', group: 'Alerts',
    value: r => (num(r.value) !== null ? `${r.value} s` : shown(r)),
    meaning: 'Older prices grey out and stop alerts pause. A pause is itself a risk: the desk shows a stale banner.',
    source: 'ideas.yaml monitoring.quote_stale_seconds'});

  // Session
  add({id: 'alerts.early_exit.time_stop', label: 'Plan exit (time stop)', group: 'Session',
    value: r => (r.value?.last_exit_ist ? `${r.value.last_exit_ist}${r.value.enabled === false ? ' (reminder off)' : ''}` : shown(r)),
    rec: () => 'policy (D-001)', meaning: 'Intraday options plan to be flat by then; a reminder, never an order (R-083).',
    source: 'early_exit.yaml time_stop'});
  add({key: 'fo_session', label: 'F&O session', group: 'Session', chipRow: () => ({source_kind: 'schedule'}),
    value: () => (times?.foCont
      ? `${hmText(times.foCont[0])}-${hmText(times.foCont[1])}${times.indexFrozen ? ` · spot frozen ${hmText(times.indexFrozen[0])}-${hmText(times.indexFrozen[1])}` : ''}`
      : `${UNAVAILABLE} (session schedule unreadable)`),
    rec: () => (eraId ? `era ${eraId}` : ''), meaning: 'Options trade to the F&O close; index and F&O-stock spot freeze during the closing auction.',
    source: 'session_schedule.yaml'});
  add({id: 'limits.broker_rules', key: 'mis_fo', label: 'Zerodha MIS square-off (F&O)', group: 'Session',
    value: r => (r.value?.mis_square_off_ist?.fo ? `${r.value.mis_square_off_ist.fo}` : shown(r)),
    rec: r => (r?.value?.verified_on ? `verified ${r.value.verified_on}` : ''),
    meaning: "The broker's time, not MarketMind's; Zerodha may change it. MIS positions only.", source: 'broker_rules.yaml zerodha.mis_square_off_ist.fo'});

  // Safety
  add({id: 'rules.trading_mode', label: 'Trading mode', group: 'Safety', rec: () => 'environment only',
    meaning: 'SHADOW calculates everything and sends nothing; the system never places an order.', source: 'ORCHESTRATOR_TRADING_MODE'});
  add({id: 'alerts.forwarding', label: 'Telegram forwarding', group: 'Safety', rec: () => 'stays OFF',
    meaning: 'Whether alerts are forwarded; off by the safe defaults.', source: 'alerts.yaml forwarding'});
  add({id: 'engine.mode', label: 'Signal engine mode', group: 'Safety', rec: () => 'observe-only',
    meaning: 'observe records signals and sends nothing.', source: 'signal engine mode'});
  return out;
}

export const KEY_GROUPS = ['All', 'Risk and sizing', 'Idea gate', 'Alerts', 'Session', 'Safety'];

// ── risk % change effect (trader review must-fix 5) ──────────────────────────────────────────────────────────────────
// T-400 §11 example 7 (source L7): with a no-edge loss rate of 55 %, the typical worst losing streak in 100 trades is
// about 6.37 losses; the drawdown after it is 1 - (1 - p)^6.37 and the recovery needed is L / (1 - L).
export const STREAK = Object.freeze({losses: 6.37, source: 'T-400 §11 example 7 (L7: no-edge loss rate 55 %, worst streak in 100 trades)'});

export function streakCost(pct) {
  const p = num(pct);
  if (p === null || p <= 0 || p >= 100) return null;
  const loss = 1 - (1 - p / 100) ** STREAK.losses;
  return {lossPct: Math.round(loss * 1000) / 10, recoveryPct: Math.round((loss / (1 - loss)) * 1000) / 10};
}

/** A proposed risk percent typed by the user: a positive number below 100, NOT clamped to the recommended range. */
export function parseProposed(text) {
  const v = Number(String(text ?? '').replace(',', '.').trim());
  return Number.isFinite(v) && v > 0 && v < 100 ? v : null;
}

/**
 * The effect panel: 1R, the daily budget and the capital cap now and at the proposed percent, plus the streak.
 * Money reads UNAVAILABLE (with the reason) whenever the risk budget has no base: never a default figure.
 */
export function riskEffect(budget, proposed) {
  const base = num(budget?.equity) !== null && budget.equity > 0 ? budget.equity : null;
  const reason = budget
    ? (budget.unavailable?.base || budget.unavailable?.one_r || 'no margins read today')
    : 'risk budget unreadable (/api/orchestrator/risk-budget)';
  const pct = num(budget?.risk_pct);
  const k = num(budget?.daily_limit_r);
  const cpct = num(budget?.max_capital_per_trade_pct);
  const p = num(proposed);
  const money = (v) => (v === null ? `${UNAVAILABLE} (${reason})` : `₹${v.toLocaleString('en-IN', {maximumFractionDigits: 2})}`);
  const r2 = v => Math.round(v * 100) / 100;
  const oneR = q => (base !== null && q !== null ? r2(base * q / 100) : null);
  const daily = q => (oneR(q) !== null && k !== null ? r2(oneR(q) * k) : null);
  const cap = base !== null && cpct !== null ? r2(base * cpct / 100) : null;
  const sNow = streakCost(pct), sNew = streakCost(p);
  const streakText = s => (s ? `−${s.lossPct} % of the base (recovery needs ${s.recoveryPct} %)` : UNAVAILABLE);
  const range = budget?.recommended?.risk_pct?.range;
  const outside = p !== null && Array.isArray(range) && range.length === 2 && (p < range[0] || p > range[1]);
  return {
    available: base !== null,
    reason: base === null ? reason : null,
    current: pct, proposed: p,
    rows: [
      {k: '1R', now: money(oneR(pct)), next: money(oneR(p))},
      {k: `Daily budget (${k ?? '?'} R)`, now: money(daily(pct)), next: money(daily(p))},
      {k: `Capital cap per trade (${cpct ?? '?'} %, unchanged by the risk percent)`, now: money(cap), next: money(cap)},
      {k: `Worst typical losing streak (${STREAK.losses} losses)`, now: streakText(sNow), next: streakText(sNew)},
    ],
    recommended: Array.isArray(range) ? `${range[0]}-${range[1]} %` : null,
    outside,
    note: budget?.recommended?.risk_pct?.note || null,
  };
}

/** The base line: "base ₹x · Kite opening balance − collateral (relation …) · your cap ₹y · binding: …". */
export function baseLine(budget) {
  const c = budget?.capital;
  if (!c) return `Base ${UNAVAILABLE}: ${budget?.unavailable?.base || 'risk budget unreadable'}`;
  const base = rupees(num(c.base));
  const opening = rupees(num(c.opening_balance));
  const coll = rupees(num(c.collateral));
  const cap = rupees(num(c.cap_rupees));
  const binding = num(c.base) === null ? 'none (base unknown)' : c.cap_binds ? 'your cap' : 'the Kite start-of-day cash';
  return [
    `Base ${base || `${UNAVAILABLE} (${budget?.unavailable?.base || 'not read'})`}`,
    `Kite opening balance ${opening || UNAVAILABLE}${coll ? ` − collateral ${coll}` : ''} (collateral relation ${c.collateral_relation || 'UNVERIFIED'})`,
    `your cap ${cap || 'not set'}`,
    `binding: ${binding}`,
  ].join(' · ');
}

/** When the base was frozen today, as HH:MM IST, or null. */
export function frozenAt(budget) {
  const at = budget?.capital?.as_of || budget?.equity_as_of;
  const clock = at ? istNow(at) : null;
  return clock ? hmText(clock.minutes) : null;
}

// ── phase and data health helpers ────────────────────────────────────────────────────────────────────────────────────
export function phaseFor(config, now) {
  if (!config) return null;
  try { return phaseAt({schedule: config.schedule, calendar: config.calendar, rules: config.rules || {}}, now); } catch { return null; }
}

/** Which section opens first: Kite when it needs attention (and this is not the phone), else Rules and limits. */
export function initialSection(state, phone) {
  if (phone) return 'kite';
  return state?.attention ? 'kite' : 'rules';
}

/** Data-source rows, health only (the switch returns when a second provider exists, R-067). */
export function healthRows(payload, buildRows) {
  const rows = typeof buildRows === 'function' ? buildRows(payload) : [];
  const providers = Array.isArray(payload?.providers) ? payload.providers : [];
  return {
    rows: rows.map(r => ({label: r.label, source: r.current || UNAVAILABLE, health: r.currentHealth ? `PROBLEM · ${r.currentHealth}` : r.current ? 'OK' : UNAVAILABLE, detail: r.detail})),
    providers: providers.length,
    switchHidden: providers.length <= 1,
  };
}
