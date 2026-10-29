// T-397 Settings: pure functions (no I/O; unit-tested). Every value comes from the settings registry
// (/api/orchestrator/settings-overview), the risk budget (/api/orchestrator/risk-budget, T-400), the server's Kite status
// or the session schedule. A missing input is UNAVAILABLE with its reason, never a default figure.
import {hm, hmText, istNow, phaseAt} from '../dashboard/schedule';
import {plainText, statusWord} from '@/lib/plain-words';
import {istStamp} from '@/lib/ist-format';

// T-1801 sweep: shown as words; the raw status stays in data-* attributes and the server answers.
export const UNAVAILABLE = statusWord('UNAVAILABLE');

// ── plain words (owner R-105, 17 Oct: no internal ticket or decision ids on the owner's screen) ─────────────────────
// Registry and teaching text cite their tickets ("(T-882)", "T-874: ...", "D-006"). plainWords drops those ids from the
// visible text and returns them as `refs`, so a page can keep them in a tooltip / data attribute for developers.
// Domain terms such as E-5 (sessions to expiry) are not ids and stay.
const REF = /\b(?:T|R|D|Q|S|L|B|C|F|I|RV|SSOT|XD)-\d{1,4}(?:\.[A-Za-z0-9]+)*(?:\s+section\s+\d+(?:\.\d+)*)?(?![\w-])/g;
const MARK = '\u0000';
export function plainWords(text) {
  const raw = text === null || text === undefined ? '' : String(text);
  const refs = raw.match(REF) || [];
  if (!refs.length) return {text: plainText(raw), refs: []};   // T-1473: config, field and code names in words too
  const t = raw.replace(REF, MARK)
    .replace(/\u0000(?:\s*(?:[,/;]|and|or)\s*\u0000)+/g, MARK)   // "T-362 / D-006", "T-362, B-004"
    .replace(/\(\s*\u0000\s*\)/g, '')                            // "(T-882)"
    .replace(/\(\s*\u0000\s*[,;:]?\s*/g, '(')                     // "(T-362 expiry check" -> "(expiry check"
    .replace(/\s*[,;]?\s*\u0000\s*\)/g, ')')                      // "(removed, T-882)" -> "(removed)"
    .replace(/(^|[.;!?]\s+)\u0000\s*:\s*/g, '$1')                  // "T-874: a personal limit" at a sentence start
    .replace(/\s*[,;]?\s*\u0000\s*([.;:])/g, '$1')                 // ", T-345." -> "."
    .replace(/\s*\u0000\s*/g, ' ')
    .replace(/\(\s*\)/g, '')
    .replace(/\s+([.,;:)])/g, '$1')
    .replace(/\s{2,}/g, ' ')
    .replace(/\s*[,;:/]\s*$/, '')
    .trim();
  return {text: plainText(t), refs};
}
/** The ids plainWords removed, for a tooltip ('' when none). */
export const refsTitle = (refs) => (refs && refs.length ? `References: ${[...new Set(refs)].join(', ')}` : '');

// ── session-schedule anchors (owner 17 Oct: show the time, the anchor only in the tooltip) ──────────────────────────
// The Orchestrator resolves an anchor value ('INDEX.close') for today's session, or the next trading day, with
// market_schedule.resolve_time (settings_overview.resolve_anchors): row.resolved.fields[''|key] = {anchor, time}.
const ANCHOR_RE = /^(CM_CAS|CM_NONCAS|FO|INDEX)\.(open|close|official_close)(?:\s*[+-]\s*\d{1,3}m)?$/;
export const isAnchor = v => typeof v === 'string' && ANCHOR_RE.test(v.trim());
const ANCHOR_WORDS = {
  'INDEX.close': 'when the index spot freezes for the closing auction',
  'CM_CAS.close': 'when continuous cash trading in F&O stocks ends',
  'CM_CAS.open': 'the cash market open',
  'FO.close': 'the F&O close',
};
const dayWords = iso => {
  const d = /^\d{4}-\d{2}-\d{2}$/.test(String(iso || '')) ? new Date(`${iso}T12:00:00+05:30`) : null;
  return d ? d.toLocaleDateString('en-IN', {weekday: 'short', day: 'numeric', month: 'short', timeZone: 'Asia/Kolkata'}) : null;
};
/**
 * {text, title, when}: the clock time a registry value means. `field` = '' for a value that is itself an anchor, or the
 * key inside a block (time_stop.last_exit_ist). A literal 'HH:MM' is shown as it is. An anchor the server did not
 * resolve is UNAVAILABLE (never the raw anchor).
 */
export function anchoredTime(row, field = '') {
  const raw = field ? row?.value?.[field] : row?.value;
  if (!isAnchor(raw)) return {text: raw === null || raw === undefined ? null : String(raw), title: '', when: ''};
  const anchor = String(raw).trim();
  const res = row?.resolved;
  const hit = res?.fields?.[field];
  const day = dayWords(res?.session_date);
  const meaning = ANCHOR_WORDS[anchor] ? `${ANCHOR_WORDS[anchor]}; ` : '';
  const title = `${meaning}session-schedule anchor ${anchor}${res?.era ? ` (era ${res.era})` : ''}${day ? `, resolved for ${day}` : ''} (config/session_schedule.yaml)`;
  if (!hit?.time) return {text: `${UNAVAILABLE} (time not resolved${res?.error ? `: ${res.error}` : ''})`, title, when: ''};
  return {text: hit.time, title, when: res.session_is_today ? 'today' : day ? `next session, ${day}` : 'next session'};
}

// ── Kite session (trader review must-fix 3) ──────────────────────────────────────────────────────────────────────────
// Primary source: Kite Connect v3 "User" docs say the access token expires at 6 AM on the next day.
export const KITE_DOC = Object.freeze({
  sessionEndIst: '06:00',
  source: 'kite.trade/docs/connect/v3/user/',
  url: 'https://kite.trade/docs/connect/v3/user/',
  read: '8 Oct 2026',
});

const IN_MARKET = new Set(['SESSION', 'AUCTION', 'POSTAUCTION']);

/** "06:00 tomorrow" or "06:00 today" (before 06:00 IST a session from yesterday still runs until 06:00 today). */
export function sessionValidUntil(now) {
  const clock = istNow(now);
  const end = hm(KITE_DOC.sessionEndIst);
  if (!clock || end === null) return `${KITE_DOC.sessionEndIst} the next day`;
  return clock.minutes < end ? `${KITE_DOC.sessionEndIst} today` : `${KITE_DOC.sessionEndIst} tomorrow`;
}

/**
 * The connection state shown first on the page.
 * {code, tag, tone, line, banner, attention, login, primary, step2}
 *   primary: the login is the page's main action (false while connected: T-1483, a healthy session looks calm and the
 *     page never invites a login that could log the live machine out)
 *   code: UNREADABLE | DEV_PC | NOT_CONFIGURED | CONNECTED | UNVERIFIED | ENDED_IN_SESSION | BEFORE_OPEN | EXPIRED
 */
export function kiteState({status, statusError = '', phase = null, machineRole = null, now = Date.now(), frozenAt = null, loading = false}) {
  const docs = `Kite Connect docs, read ${KITE_DOC.read}`;
  const preopen = phase?.times?.preopen ? hmText(phase.times.preopen[0]) : null;
  const before = preopen ? `before ${preopen}` : 'before the pre-open (time not available: session schedule unreadable)';
  const noticed = istNow(now) ? hmText(istNow(now).minutes) : '';
  const dev = machineRole === 'dev';
  const base = {step2: !dev, login: 'Open Kite login', primary: true};
  if (dev) {
    return {...base, code: 'DEV_PC', tag: 'DO NOT LOG IN', tone: 'act', attention: false,
      line: 'Development PC: never log in here. Kite allows one session per API key, so a login here logs the live machine out.',
      banner: null};
  }
  // T-1080 root cause (RECURRING, 20 Oct): while the status was still loading it read as UNREADABLE (attention), so
  // the page opened on Kite and jumped to Rules when the status arrived; a click on Kite in between raced that jump.
  if (!status && loading && !statusError) {
    return {...base, code: 'LOADING', tag: 'LOADING', tone: 'info', attention: false, line: 'Reading the Kite status...', banner: null};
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
    // T-2142 (owner 29 Oct: the Kite tab held old data): the server reports the login time (connectedSince, T-839) and
    // this line still said "login time not reported"; the System health card already showed it.
    const since = istStamp(status.connectedSince);
    return {...base, code: 'CONNECTED', tag: 'CONNECTED', tone: 'ok', attention: false, login: 'Log in again', primary: false,
      line: `Connected (checked ${noticed} by a live call) · valid until ${sessionValidUntil(now)} (${docs}) · ${since ? `logged in ${since}` : 'login time not recorded by the MarketMind server'}`,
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
      banner: `Kite session ended (noticed ${noticed}) · quotes, fills and positions stopped · today's capital base stays as read ${frozen} · log in again now (step 2, live PC).`};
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
  ADVISORY: 'Shown, never blocks (personal limits are never gates).',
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
      if (!never) return make('ENFORCED', 'ENFORCED · override rule not available (the risk settings could not be read)', 'act');
      return make('OVERRIDE', `ENFORCED · override with written reason${minChars ? ` (${minChars}+ characters)` : ''}`, 'ok');
    }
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
      rec: spec.rec ? spec.rec(row) : '', meaning: spec.meaning, source: spec.source, evidence: row?.evidence || [],
      ...(spec.title && row ? {title: spec.title(row)} : {}), ...(spec.refs ? {refs: spec.refs} : {}),
      chip: missing && !spec.chipRow ? enforcementChip(null, gate) : enforcementChip(chipRow || {}, gate, spec.check ?? CHECK_FOR[spec.id]),
    });
  };
  const gateValue = (fn) => (gate ? fn(gate) : `${UNAVAILABLE} (the risk settings could not be read)`);

  // Sizing (T-882 / T-885, owner 16 Oct: "a market standard application"): facts only, no personal rule rows
  add({key: 'sizing_facts', label: 'Sizing', group: 'Risk and sizing', chipRow: () => ({enforcement: 'ADVISORY'}),
    value: () => 'facts only', rec: () => 'owner decision 16 Oct', refs: ['T-882'],
    meaning: 'Cards show the risk per lot at the stop (all-in), the premium per lot and the lots the Kite cash allows, with the cash read time. MarketMind sets no personal sizing rule.',
    source: 'Kite margins (read-only); contract lot size'});

  // Idea gate
  add({id: 'rules.risk_gate_mode', label: 'Idea gate mode', group: 'Idea gate', rec: () => 'fail closed',
    meaning: 'enforce: a failed or unavailable check blocks approval; a never-overridable FAIL cannot be approved at all.',
    source: 'risk.yaml idea_gate.mode'});
  add({id: 'rules.risk_gate_details', key: 'fo_ban', label: 'F&O ban', group: 'Idea gate', check: 'fo_ban',
    value: () => gateValue(g => `NSE ban list · exempt: ${(list(g.ban_exempt_underlyings) || []).join(', ') || 'none listed'}`),
    meaning: 'A banned underlying fails; an unloaded list counts as not available (fails closed).', source: 'risk.yaml idea_gate (fo_ban, non_overridable_checks)'});
  add({id: 'rules.min_days_to_expiry_option', label: 'Calendar days to expiry (minimum)', group: 'Idea gate',   // T-1450: it counts calendar days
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
  add({id: 'limits.last_entry_time', label: 'Last new entry', group: 'Idea gate',
    value: r => anchoredTime(r).text, rec: r => anchoredTime(r).when, title: r => anchoredTime(r).title,
    meaning: 'No new option entries once the index spot freezes for the closing auction (NSE/CMTR/73362).', source: 'risk.yaml entry.last_new_entry_time_ist'});
  add({id: 'rules.risk_gate_details', key: 'equity_cutoff', label: 'Equity entry cut-off', group: 'Idea gate', check: 'last_entry_time',
    value: () => gateValue(g => {
      const n = num(g.equity_entry_cutoff_minutes_before_close);
      if (n === null) return `${UNAVAILABLE} (equity_entry_cutoff_minutes_before_close missing)`;
      // times.cmClose is the END OF CONTINUOUS TRADING of CM_CAS (session_schedule.yaml), the boundary risk_gate.py uses
      // (minutes_before_close(CM_CAS)); in the CAS era the cash market then runs its closing auction, so it is not "the close".
      if (times?.cmClose == null) return `${n} min before continuous cash trading ends (time not available: session schedule unreadable)`;
      const end = hmText(times.cmClose);
      const auction = times.auction ? `; closing auction ${hmText(times.auction[0])}-${hmText(times.auction[1])}` : '';
      return `${hmText(times.cmClose - n)} (${n ? `${n} min before continuous cash trading ends at ${end}` : `continuous cash trading ends at ${end}`}${auction})`;
    }),
    meaning: 'No stock idea is approvable after this time.', source: 'risk.yaml idea_gate.equity_entry_cutoff_minutes_before_close'});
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
  add({id: 'rules.backtest_gate_mode', label: 'Backtest gate', group: 'Idea gate', rec: () => 'switching needs backtest evidence and your approval', refs: ['T-187'],
    meaning: 'Verdict shown; holds nothing in shadow mode.', source: 'risk.yaml backtest_gate.mode'});

  // Alerts
  add({id: 'alerts.quote_stale', label: 'Quote stale after', group: 'Alerts',
    value: r => (num(r.value) !== null ? `${r.value} s` : shown(r)),
    meaning: 'Older prices grey out and stop alerts pause. A pause is itself a risk: the desk shows a stale banner.',
    source: 'ideas.yaml monitoring.quote_stale_seconds'});

  // Session
  add({id: 'alerts.early_exit.time_stop', label: 'Plan exit (time stop)', group: 'Session',
    value: r => (r.value?.last_exit_ist ? `${anchoredTime(r, 'last_exit_ist').text}${r.value.enabled === false ? ' (reminder off)' : ''}` : shown(r)),
    rec: r => anchoredTime(r, 'last_exit_ist').when, title: r => anchoredTime(r, 'last_exit_ist').title, refs: ['D-001', 'R-083'],
    meaning: 'Intraday options plan to be flat by then; a reminder, never an order.',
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

  // Market facts (T-1548): each with the primary source it was read from (title, link, retrieved date) on screen
  add({id: 'rules.costs_slippage', key: 'option_tick', label: 'Option tick size', group: 'Market facts',
    value: r => (num(r.value?.min_rupees_per_unit_per_side) !== null
      ? `each contract's own Kite tick size; ₹${r.value.min_rupees_per_unit_per_side} when it is not known` : shown(r)),
    meaning: 'Prices and the one-tick slippage floor use the contract\'s tick: ₹0.05 for index options and for stock options on an underlying at ₹250 or above, ₹0.01 below.',
    source: 'costs.yaml slippage.min_rupees_per_unit_per_side'});
  add({id: 'data.kite_history_max_days', label: 'Kite history days per request', group: 'Market facts',
    value: r => (r.value && typeof r.value === 'object' ? `${Object.entries(r.value).map(([k, v]) => `${k} ${v}`).join(' · ')} days` : shown(r)),
    rec: r => (String(r?.status || '') === 'VALIDATED' ? 'validated' : 'not validated: Kite publishes no limit'),
    meaning: 'The most calendar days asked of Kite in one history request, by candle size; at or below the limits Kite\'s own error text reports.',
    source: 'kite_limits.yaml history_max_days'});
  for (const r of (rows || []).filter(x => x && String(x.id || '').startsWith('schedule.special_session.'))) {
    add({id: r.id, label: r.label, group: 'Market facts', chipRow: () => ({source_kind: 'schedule'}),
      rec: x => (String(x?.status || '') === 'VALIDATED' ? 'NSE circular' : 'not served by the schedule'),
      meaning: r.meaning, source: 'session_schedule.yaml special_sessions'});
  }

  // Safety
  add({id: 'engine.mode', label: 'Signal engine mode', group: 'Safety', rec: () => 'watch only',
    meaning: 'observe records signals and sends nothing.', source: 'signal engine mode'});
  return out;
}

export const KEY_GROUPS = ['All', 'Risk and sizing', 'Idea gate', 'Alerts', 'Session', 'Market facts', 'Safety'];

/** The base line (facts only, T-885): "Base ₹x · Kite opening balance ₹y − collateral ₹z (collateral relation …)". */
export function baseLine(budget) {
  const c = budget?.capital;
  if (!c) return `Base ${UNAVAILABLE}: ${budget?.unavailable?.base || 'risk-budget unreadable'}`;
  const base = rupees(num(c.base));
  const opening = rupees(num(c.opening_balance));
  const coll = rupees(num(c.collateral));
  return [
    `Base ${base || `${UNAVAILABLE} (${budget?.unavailable?.base || 'not read'})`}`,
    `Kite opening balance ${opening || UNAVAILABLE}${coll ? ` − collateral ${coll}` : ''} (collateral relation ${statusWord(c.collateral_relation || 'UNVERIFIED')})`,
  ].join(' · ');
}

/** Kite live cash with its read time (facts only, T-885), or UNAVAILABLE with the reason. */
export function liveCashLine(budget) {
  const cash = num(budget?.live_cash ?? budget?.capital?.live_cash ?? null);
  if (cash === null) return `Kite cash ${UNAVAILABLE}: ${budget?.unavailable?.live_cash || (budget ? 'not read' : 'risk-budget unreadable')}`;
  const at = budget?.capital?.live_cash_as_of;
  const clock = at ? istNow(at) : null;
  return `Kite cash ${rupees(cash)}${clock ? ` · read ${hmText(clock.minutes)}` : ' · read time unknown'}`;
}

/** When the base was frozen today, as HH:MM IST, or null. */
export function frozenAt(budget) {
  const at = budget?.capital?.as_of || budget?.equity_as_of;
  const clock = at ? istNow(at) : null;
  return clock ? hmText(clock.minutes) : null;
}

// ── phase helpers ────────────────────────────────────────────────────────────────────────────────────────────────────
export function phaseFor(config, now) {
  if (!config) return null;
  try { return phaseAt({schedule: config.schedule, rules: config.rules || {}}, now); } catch { return null; }
}

/** Which section opens first: Kite when it needs attention, otherwise Rules and limits. */
export function initialSection(state) {
  return state?.attention ? 'kite' : 'rules';
}

