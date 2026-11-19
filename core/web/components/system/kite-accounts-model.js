// System › Kite and accounts, the KPI strip. Pure (tests/t2507-system-tabs.test.js). Inputs:
// the Kite tab view (components/settings/model.js kiteTabView, the Kite tab's wording of the server's kite item), the operations
// board's limiter counts (header.kite_usage) and the broker accounts read. Nothing here reads a cash figure: cash and the
// money needed per lot live on the Ideas Size card (design 8.1).
import {KITE_FAMILIES} from './kite-usage';

const STATE = {ok: 'ok', act: 'act', crit: 'crit', info: 'info'};
const SOURCE = 'System › Kite and accounts';
/** The Kite tab's state word in plain words (the tag is an upper-case code word on the connection card). */
const LOGIN_WORDS = {CONNECTED: 'Logged in', LOADING: 'Checking', UNREADABLE: 'Could not check', DEV_PC: 'Not here', NOT_CONFIGURED: 'No key',
  UNVERIFIED: 'Not verified', ENDED_IN_SESSION: 'Ended', BEFORE_OPEN: 'Log in', EXPIRED: 'Logged out'};

/**
 * "12 of 10/s": the Kite family nearest its documented limit (quotes 1/s, candle history 3/s, other calls 10/s), from the
 * limiter's last minute. null when the board has no counts.
 */
export function kiteUseFigure(usage) {
  const keys = Array.isArray(usage?.keys) && usage.keys.length > 1 ? usage.keys : null;
  if (keys) {   // T-3408: two Kite keys, each its own budget: the key and class nearest its limit
    let top = null;
    for (const k of keys) for (const [id, name] of KITE_FAMILIES) {
      const f = k.families?.[id];
      if (f && (!top || (Number(f.percent_of_limit) || 0) > top.percent)) top = {k, f, name, percent: Number(f.percent_of_limit) || 0};
    }
    if (!top) return null;
    return {value: `${top.f.requests_last_minute ?? 0} of ${top.f.limit_per_minute}/min`, family: `${top.k.label || top.k.account} · ${top.name}`,
      percent: top.percent, status: top.f.status || usage.status};
  }
  const fams = usage && typeof usage === 'object' ? usage.families : null;
  if (!fams) return null;
  const rows = KITE_FAMILIES.map(([id, name]) => ({id, name, f: fams[id]})).filter(r => r.f && typeof r.f === 'object');
  if (!rows.length) return null;
  const used = r => Number(r.f.last_minute?.percent_of_limit) || 0;
  const top = rows.reduce((a, b) => (used(b) > used(a) ? b : a));
  const per = Number(top.f.last_minute?.per_second);
  const limit = Number(top.f.limit_per_second);
  return {value: `${Number.isFinite(per) ? per : 0} of ${Number.isFinite(limit) ? limit : '?'}/s`, family: top.name, percent: used(top), status: top.f.status || usage.status};
}

const USE_STATE = {OK: 'ok', NEAR_LIMIT: 'act', AT_LIMIT: 'crit'};

/**
 * T-3546 / T-3852: every registered Kite account from its read (GET /api/broker/kite/accounts, a React Query result):
 * {state, text, rows}. rows = one per account, the main book first (its `role`, never which session file is the primary
 * one), each with its own verified login. state 'off' (a development PC never reads Kite), 'loading', 'unavailable' (the
 * read failed: said with its reason, the last read's rows kept), 'empty' (the read lists no account) or 'available'. A
 * failed read never looks like no account.
 */
export function kiteAccountRows({dev = false, query} = {}) {
  if (dev) return {state: 'off', text: '', rows: []};
  const body = query?.data;
  const listed = Array.isArray(body?.accounts) ? body.accounts.filter(r => r && typeof r === 'object') : [];
  const rows = [...listed.filter(r => r.role === 'book'), ...listed.filter(r => r.role !== 'book')];
  if (query?.isError) {
    return {state: 'unavailable', rows, text: `Account status unavailable: ${query.error?.message || 'no reason given'}${rows.length ? '; showing the last read' : ''}.`};
  }
  if (!body) return {state: 'loading', rows: [], text: 'Reading the account status…'};
  if (!rows.length) return {state: 'empty', rows: [], text: 'No Kite account is registered.'};
  return {state: 'available', rows, text: ''};
}

/** T-4160: the label of the account the app's data runs on, from the accounts read's rows ({runsApp}); '' when the read
 *  does not say (not read yet, a development PC, nobody logged in). Only with more than one account is it worth saying. */
export function runningAccount(accounts) {
  const rows = Array.isArray(accounts) ? accounts.filter(r => r && typeof r === 'object') : [];
  const mine = rows.length > 1 ? rows.find(r => r.runsApp === true) : null;
  return mine ? String(mine.label || mine.account || '') : '';
}

/** T-4139 (live 19 Nov 2026: the Kite tab's two tiles said 'As of: time not known'): where each tile's figure comes
 *  from, in plain words (the popup's Source line; it named a field, 'operations board header.kite_usage'). */
export const KITE_SOURCES = Object.freeze({login: 'The status board: the Kite login reading', use: 'The status board: the Kite call counter’s last minute'});

/** The strip: Kite login · Kite API use (UI refinement K4: the broker accounts are their card's, not a third tile).
 *  `at` = the time the status board computed both readings (its computed_at): each tile's read time. A state of the
 *  system, not a market value: no closed-market age. */
export function kiteAccountsKpis({state, usage, boardFailed = false, at = null, accounts = null}) {
  const read = at ? {asOf: at, closed: false} : {};
  // T-4160: which account's key the app's data runs on (the broker accounts read's `runsApp`, the one key rule)
  const runsOn = runningAccount(accounts);
  const login = state ? {id: 'login', label: 'Kite login', value: LOGIN_WORDS[state.code] || 'Not known', state: STATE[state.tone] || 'info',
    change: state.code === 'CONNECTED' ? [state.validUntil ? `until ${state.validUntil}` : '', runsOn ? `runs on ${runsOn}` : ''].filter(Boolean).join(' · ')
      : state.code === 'DEV_PC' ? 'dev PC' : '',
    help: state.line, source: KITE_SOURCES.login, ...read}
    : {id: 'login', label: 'Kite login', value: null, loading: true, source: SOURCE};
  const fig = kiteUseFigure(usage);
  const use = fig ? {id: 'use', label: 'Kite API use', value: fig.value, change: fig.family, state: USE_STATE[fig.status] || 'act',
    help: `${fig.family}: ${fig.percent}% of Kite's documented limit in the last minute (the busiest family is shown).`, source: KITE_SOURCES.use, ...read}
    : boardFailed ? {id: 'use', label: 'Kite API use', value: null, reason: 'the operations board did not answer', source: SOURCE}
      : usage === undefined ? {id: 'use', label: 'Kite API use', value: null, loading: true, source: SOURCE}
        : {id: 'use', label: 'Kite API use', value: null, reason: 'the limiter count is not reported', source: SOURCE};
  return [login, use];
}
