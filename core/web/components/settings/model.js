// T-397 Settings: pure functions (no I/O; unit-tested). Every value comes from the settings registry
// (/api/ideas/settings-overview), the server's Kite status or the session schedule. A missing input is UNAVAILABLE
// with its reason, never a default figure. T-2507: used by System › Kite and accounts (the Kite connection) and System ›
// Storage and settings (every setting with its enforcement chip); the Kite tab's cash lines and key-rule table are gone.
import {hmText, istNow} from '@/lib/market-calendar';
import {KITE_TOKEN, kiteValidUntil} from '@/lib/kite-state';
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
// T-2514: the login state is the server's kite item (core/ideas/header_facts.py kite_item in the board's
// header.readiness: the one Kite reading, which also knows the machine role); this is the Kite tab's wording of it, with
// the Kite Connect docs fact KITE_TOKEN (a login ends at 06:00 IST the next day). The broker's own status body adds only
// the details of this tab: whether a key is saved and when the login was made.
const IN_MARKET = new Set(['SESSION', 'AUCTION', 'POSTAUCTION']);

/**
 * The connection state shown first on the Kite tab.
 * {code, tag, short, tone, line, banner, attention, login, primary, step2}
 *   short: the session row's glance word (T-2532); `line` and `banner` are its sentence in the drawer
 *   primary: the login is the page's main action (false while connected: T-1483, a healthy session looks calm and the
 *     page never invites a login that could log the live machine out)
 *   code: LOADING | UNREADABLE | DEV_PC | NOT_CONFIGURED | CONNECTED | UNVERIFIED | ENDED_IN_SESSION | BEFORE_OPEN | EXPIRED
 * `item` = the server's kite item (lib/readiness.js kiteItem); undefined/null = not answered (`loading`) or not read
 * (`error` says why); `status` = the broker's Kite status body (hasApiKey, connectedSince) or null.
 */
export function kiteTabView({item, status = null, error = '', phase = null, now = Date.now(), loading = false}) {
  const docs = `Kite Connect docs, read ${KITE_TOKEN.read}`;
  const end = KITE_TOKEN.expiresAt;
  const preopen = phase?.times?.preopen ? hmText(phase.times.preopen[0]) : null;
  const before = preopen ? `before ${preopen}` : 'before the pre-open (time not available: session schedule unreadable)';
  const noticed = istNow(now) ? hmText(istNow(now).minutes) : '';
  // T-1080 root cause (RECURRING, 20 Oct): while the status was still loading it read as UNREADABLE (attention), so the
  // page opened on Kite and jumped to Rules when the status arrived; "checking" is its own calm state.
  const state = item?.state || (loading && !error ? 'checking' : 'unreadable');
  const base = {step2: state !== 'dev', login: 'Open Kite login', primary: true};
  if (state === 'dev') {
    return {...base, code: 'DEV_PC', tag: 'DO NOT LOG IN', short: 'Dev PC', tone: 'act', attention: false,
      line: 'Development PC: never log in here. Kite allows one session per API key, so a login here logs the live machine out.',
      banner: null};
  }
  if (state === 'checking') return {...base, code: 'LOADING', tag: 'LOADING', short: 'Checking…', tone: 'info', attention: false, line: 'Reading the Kite status...', banner: null};
  if (state === 'unreadable') {
    return {...base, code: 'UNREADABLE', tag: UNAVAILABLE, short: 'Not readable', tone: 'act', attention: true,
      line: `Kite status unreadable${error ? ` (${error})` : ''}. This is not the same as disconnected.`, banner: null};
  }
  if (state === 'unconfigured' && status?.hasApiKey === false) {
    return {...base, code: 'NOT_CONFIGURED', tag: 'NOT CONNECTED', short: 'No key saved', tone: 'act', attention: true,
      line: 'No API key saved on this machine yet: start with step 1.', banner: null};
  }
  if (state === 'connected') {
    // T-2142 (owner 29 Oct: the Kite tab held old data): the server reports the login time (connectedSince, T-839)
    const since = status?.connectedSince ? istStamp(status.connectedSince) : '';
    const validUntil = kiteValidUntil(now);
    return {...base, code: 'CONNECTED', tag: 'CONNECTED', short: `OK until ${validUntil}`, tone: 'ok', attention: false, login: 'Log in again', primary: false, validUntil,
      line: `Connected (checked ${noticed} by a live call) · valid until ${validUntil} (${docs}) · ${since ? `logged in ${since}` : 'login time not recorded by the MarketMind server'}`,
      banner: null};
  }
  if (state !== 'expired' && state !== 'unconfigured') {
    return {...base, code: 'UNVERIFIED', tag: 'UNVERIFIED', short: 'Not checked', tone: 'act', attention: true,
      line: 'Kite could not be reached to check the session. That is not the same as expired: check again shortly.', banner: null};
  }
  // A key is saved but no valid session: why depends on the time of day.
  if (phase && IN_MARKET.has(phase.id)) {
    return {...base, code: 'ENDED_IN_SESSION', tag: 'ENDED', short: 'Ended · log in', tone: 'crit', attention: true, login: 'Log in again now',
      line: `Session ended (noticed ${noticed}) · invalidated during the session`,
      banner: `Kite session ended (noticed ${noticed}) · quotes, fills and positions stopped · log in again now (step 2, live PC).`};
  }
  if (phase && (phase.id === 'EARLY' || phase.id === 'PREOPEN')) {
    return {...base, code: 'BEFORE_OPEN', tag: 'LOG IN', short: `Log in ${preopen ? `by ${preopen}` : 'now'}`, tone: 'act', attention: true,
      line: `Expired at ${end} (${docs}) · log in ${before} so today's start-of-day cash can be read`,
      banner: `Log in ${before} so today's start-of-day cash can be read.`};
  }
  return {...base, code: 'EXPIRED', tag: 'EXPIRED', short: 'Expired', tone: 'act', attention: true,
    line: `Expired: a Kite session ends at ${end} IST the next day (${docs}). Next trading day: log in from step 2 ${before}.`,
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
