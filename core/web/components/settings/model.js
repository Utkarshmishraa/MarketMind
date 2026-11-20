// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
// Settings: pure functions (no I/O; unit-tested). Every value comes from the settings registry
// (/api/ideas/settings-overview), the server's Kite status or the session schedule. A missing input is UNAVAILABLE
// with its reason, never a default figure. used by System › Kite and accounts (the Kite connection) and System ›
// Storage and settings (every setting with its enforcement chip); the Kite tab's cash lines and key-rule table are gone.
import {hmText, istNow} from '@/lib/market-calendar';
import {KITE_TOKEN, kiteValidUntil} from '@/lib/kite-state';
import {plainText, statusWord} from '@/lib/plain-words';
import {istDateWeekday, istStamp} from '@/lib/ist-format';

// sweep: shown as words; the raw status stays in data-* attributes and the server answers.
export const UNAVAILABLE = statusWord('UNAVAILABLE');

// ── plain words (owner 17 Oct: no internal ticket or decision ids on the owner's screen) ─────────────────────
// Registry and teaching text cite their tickets ("(T-882)", "T-874: ...", "D-006"). plainWords drops those ids from the
// visible text and returns them as `refs`, so a page can keep them in a tooltip / data attribute for developers.
// Domain terms such as E-5 (sessions to expiry) are not ids and stay.
const REF = /\b(?:T|R|D|Q|S|L|B|C|F|I|RV|SSOT|XD)-\d{1,4}(?:\.[A-Za-z0-9]+)*(?:\s+section\s+\d+(?:\.\d+)*)?(?![\w-])/g;
const MARK = '\u0000';
export function plainWords(text) {
  const raw = text === null || text === undefined ? '' : String(text);
  const refs = raw.match(REF) || [];
  if (!refs.length) return {text: plainText(raw), refs: []};   // config, field and code names in words too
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
// the one IST weekday date ("Mon 19 Oct", lib/ist-format.js)
const dayWords = iso => (/^\d{4}-\d{2}-\d{2}$/.test(String(iso || '')) ? istDateWeekday(`${iso}T12:00:00+05:30`) || null : null);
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
// the login state is the server's kite item (core/ideas/header_facts.py kite_item in the board's
// header.readiness: the one Kite reading, which also knows the machine role); this is the Kite tab's wording of it, with
// the Kite Connect docs fact KITE_TOKEN (a login ends at 06:00 IST the next day). The broker's own status body adds only
// the details of this tab: whether a key is saved and when the login was made.
const IN_MARKET = new Set(['SESSION', 'AUCTION', 'POSTAUCTION']);

/**
 * The connection state shown first on the Kite tab.
 * {code, tag, short, tone, line, banner, attention, login, primary, step2}
 *   short: the session row's glance word; `line` and `banner` are its sentence in the drawer
 *   primary: the login is the page's main action (false while connected: a healthy session looks calm and the
 *     page never invites a login that could log the live machine out)
 *   code: LOADING | UNREADABLE | DEV_PC | NOT_CONFIGURED | CONNECTED | UNVERIFIED | ENDED_IN_SESSION | BEFORE_OPEN | EXPIRED
 * `item` = the server's kite item (lib/readiness.ts kiteItem); undefined/null = not answered (`loading`) or not read
 * (`error` says why); `status` = the broker's Kite status body (hasApiKey, connectedSince) or null.
 */
export function kiteTabView({item, status = null, error = '', phase = null, now = Date.now(), loading = false}) {
  const docs = `Kite Connect docs, read ${KITE_TOKEN.read}`;
  const end = KITE_TOKEN.expiresAt;
  const preopen = phase?.times?.preopen ? hmText(phase.times.preopen[0]) : null;
  const before = preopen ? `before ${preopen}` : 'before the pre-open (time not available: session schedule unreadable)';
  const noticed = istNow(now) ? hmText(istNow(now).minutes) : '';
  // root cause (RECURRING, 20 Oct): while the status was still loading it read as UNREADABLE (attention), so the
  // page opened on Kite and jumped to Rules when the status arrived; "checking" is its own calm state.
  const state = item?.state || (loading && !error ? 'checking' : 'unreadable');
  const base = {step2: state !== 'dev', login: 'Open Kite login', primary: true};
  if (state === 'dev') {
    return {...base, code: 'DEV_PC', tag: 'DO NOT LOG IN', short: 'Dev PC', tone: 'act', attention: false,
      line: 'Development PC: never log in here · one Kite session per key, the live PC’s',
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
    // the server reports the login time (connectedSince)
    const since = status?.connectedSince ? istStamp(status.connectedSince) : '';
    const validUntil = kiteValidUntil(now);
    return {...base, code: 'CONNECTED', tag: 'CONNECTED', short: `OK until ${validUntil}`, tone: 'ok', attention: false, login: 'Log in again if logged out', primary: false, validUntil,
      line: `Connected (checked ${noticed} by a live call) · valid until ${validUntil} (${docs}) · ${since ? `logged in ${since}` : 'login time not recorded by the MarketMind server'}`,
      banner: null};
  }
  if (state !== 'expired' && state !== 'unconfigured') {
    return {...base, code: 'UNVERIFIED', tag: 'UNVERIFIED', short: 'Not checked', tone: 'act', attention: true,
      line: 'Kite session could not be checked (not expired) · retrying', banner: null};
  }
  // A key is saved but no valid session: why depends on the time of day.
  if (phase && IN_MARKET.has(phase.id)) {
    return {...base, code: 'ENDED_IN_SESSION', tag: 'ENDED', short: 'Ended · log in', tone: 'crit', attention: true, login: 'Log in again now',
      line: `Session ended (noticed ${noticed}) · invalidated during the session`,
      banner: `Kite session ended ${noticed} · quotes, fills, positions stopped · log in (step 2, live PC)`};
  }
  if (phase && (phase.id === 'EARLY' || phase.id === 'PREOPEN')) {
    return {...base, code: 'BEFORE_OPEN', tag: 'LOG IN', short: `Log in ${preopen ? `by ${preopen}` : 'now'}`, tone: 'act', attention: true,
      line: `Expired at ${end} (${docs}) · log in ${before} so today's start-of-day cash can be read`,
      banner: `Log in ${before} so today's start-of-day cash can be read.`};
  }
  return {...base, code: 'EXPIRED', tag: 'EXPIRED', short: 'Expired', tone: 'act', attention: true,
    line: `Expired · a Kite session ends ${end} IST next day (${docs}) · next trading day: log in (step 2) ${before}`,
    banner: null};
}

/** The key state, one labelled form. T-4315 item 2 (live 20 Nov: Account A showed 'ctoz....' while Account B said 'Saved'):
 *  no character of a key is ever shown, for any account. */
export function keyHintText(hint) {
  return String(hint || '').replace(/[…·.]+$/u, '') ? 'saved on this machine (no characters shown)' : 'none saved';
}

/** Likely cause of a failed read-only permission probe (review should-fix). Plan contents are UNVERIFIED here. */
export const PROBE_LABEL = {profile: 'Profile', margins: 'Margins', quoteLtp: 'LTP', quote: 'Quote', historical: 'Historical candles'};
export function probeCause(check, status) {
  if (!check || check.ok) return '';
  const code = Number(check.httpStatus);
  const msg = String(check.message || '');
  if (code === 403 && /insufficient permission/i.test(msg)) {
    return 'Kite app not allowed this data · the plan may not include it (not checked)';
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
  NEVER: 'A gate that blocks with no override: no written reason can approve.',
  OVERRIDE: 'A gate that blocks approval unless you write a reason; the reason is logged and reviewed.',
  ENFORCED: 'Code reads this value and acts on it (blocks, limits, schedules or delivers).',
  ADVISORY: 'Shown, never blocks (personal limits are never gates).',
  ADVISORY_OFF: 'An advisory feature that is switched off: nothing is shown or blocked by it.',
  NOT_BLOCKING: 'Shown on the card; the risk settings list it as never blocking.',
  NOT_ENFORCED: 'No code reads this value, or no blocking path does: it is not a protection.',
  BROKER: "Broker’s rule, dated · MarketMind places and squares off nothing",
  SCHEDULE: 'The exchange schedule (from NSE’s own notices): every service follows it.',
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
  if (row?.id === 'limits.broker_rules') return make('BROKER', 'Broker fact', 'mute');
  if (row?.source_kind === 'schedule') return make('SCHEDULE', 'Exchange schedule', 'info');
  if (check && nonBlocking?.includes(check)) return make('NOT_BLOCKING', 'Warns only · never blocks', 'dec');
  const enf = row?.enforcement;
  if (enf === 'ENFORCED') {
    if (check && never?.includes(check)) return make('NEVER', 'Blocks · no override', 'crit');
    if (check) {
      if (!never) return make('ENFORCED', 'Blocks · override rule not known (the risk settings could not be read)', 'act');
      return make('OVERRIDE', `Blocks · unless you write a reason${minChars ? ` (${minChars}+ characters)` : ''}`, 'ok');
    }
    if (row?.id === 'rules.risk_gate_mode') {
      return row.value === 'enforce' ? make('ENFORCED', 'Blocks when unsure', 'ok') : make('ADVISORY', `Warns only (${row.value ?? 'mode unknown'})`, 'act');
    }
    return make('ENFORCED', 'In use by code', 'ok');   // T-4218: not every enforced row is a gate; only a gate check says Blocks
  }
  if (enf === 'ADVISORY') {
    if (row?.id === 'limits.guardrails_enabled' && row.value === false) return make('ADVISORY_OFF', 'Warns only · off', 'mute');
    return make('ADVISORY', 'Warns only', 'dec');
  }
  if (enf === 'NOT_ENFORCED') return make('NOT_ENFORCED', 'No effect', 'act');
  return make('UNKNOWN', 'Effect not known', 'act');
}
