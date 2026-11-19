// Owner 16 Nov 2026 ("Alerts are coming as a banner, as a side menu and as a bell icon: make it useful and not run the
// same details in 3 places"): the ONE split of the alert surfaces, pure (tests/alert-surfaces-16-nov.test.jsx). Owner
// 17 Nov 2026 ("remove banner of alerts its also blocking the index banner"; "better design for side menu of alerts"):
// no banner any more, and one header control opens one panel with two views, both from the same Alert box answer
// (./alert-box.js alertBox over the one monitor feed) and the same acknowledgement:
//   control the header's one alert control: the need-you-now count; a NEW act-now alert lights it briefly (newActNow).
//           Sounds and the voice are the shell hook's (useGlobalAlerts, lib/alert-view.js actNowEffect), unchanged.
//   now     the LIVE working list: what needs you now first, each a compact row with the one number that changed.
//   today   today's alerts by time, each with its state now (sent, target hit, stopped, ended, not sent, taken),
//           filtered by kind; an entry opens its idea or trade. No levels, no sentence.
// Decision support only: nothing here orders, approves or hides an alert from the history.
import {istClock} from '../../lib/ist-format.js';
import fmtCore from '../../lib/desk-logic/fmt-core.js';
import {alertsHref} from './alert-count';
import {kiteDisplayName, kiteSymbol, parseTradingsymbol} from '../../lib/personal-trades';
import {contractWords} from '../trades/trades-words';

const num = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const price = (v) => (num(v) === null ? null : fmtCore.price(v));

/** An Alert box row that asks the owner to act now: the server-made `actNow` flag (alert-box.js), a data-feed row (positions, checks) never carries it; a service or news-source alert carries it only when the Ideas page lists it under Take now. */
export const isActNow = (item) => Boolean(item && item.actNow === true);

/** Where an alert opens: your trade on Trades, any other on its Ideas card. */
export const hrefOf = (item) => (item?.trade ? item.trade : item?.desk ? alertsHref(item.focus || item.id) : null);

/** The contract as the cards name it: Kite's display name (lib/personal-trades kiteDisplayName) said in the one wording
 *  Trades and Charts use (trades-words contractWords: "NIFTY 17 Nov 25000 Call", "BAJAJFINSV Dec 1880 Call"), never the
 *  raw trading code and not Kite's capitals and "CE" either (T-4226 item 3, live 19 Nov: the tab title said "BAJAJFINSV
 *  DEC 1880 CE" while the rows said "Dec 1880 Call"); a name that is not a trading code stays as it is. */
export const displayContract = (contract) => {
  const raw = String(contract || '').trim();
  return raw && kiteSymbol(raw) && parseTradingsymbol(raw) ? contractWords(kiteDisplayName({tradingsymbol: raw})) : raw;
};

/** T-3885: the contract an alert effect names (its Kite code or a symbol that is one) by its display name; '' when it
 *  names no contract, or only a word that is not a trading code (then the caller keeps its own words). Pure. */
export const effectContractName = (e) => {
  const code = [e?.tradingsymbol, e?.symbol].map((s) => String(s || '').trim()).find((s) => s && kiteSymbol(s) && parseTradingsymbol(s));
  return code ? displayContract(code) : '';
};

/** T-3885: the hidden-tab flash for a CRITICAL alert: "(!) <what> · <contract's display name>", never the raw code. Pure. */
export function criticalTitle(item) {
  if (!item) return null;
  return [`(!) ${item.label || 'Alert'}`, displayContract(item.contract || item.symbol)].filter(Boolean).join(' · ');
}

/**
 * Owner 17 Nov 2026: which act-now alert is new in this tab (it lights the header's alert control). `known` = the ids
 * already counted (null before the first answer: everything then is the morning's, nothing pulses). -> {known, pulse}:
 * the new set and the newest new act-now id, or null.
 */
export function newActNow(items, known) {
  const act = (items || []).filter(isActNow);
  const ids = new Set(act.map((i) => i.id));
  if (known === null || known === undefined) return {known: ids, pulse: null};
  const fresh = act.filter((i) => !known.has(i.id)).sort((a, b) => (b.at || 0) - (a.at || 0));
  for (const id of known) ids.add(id);
  return {known: ids, pulse: fresh.length ? fresh[0].id : null};
}

const ENDED = new Set(['PLAN_EXIT_REACHED', 'TIME_EXIT', 'EXPIRY_EXIT', 'PLAN_EXIT_OVERDUE']);
const LIFE_STATE = {NO_LONGER_TAKEABLE: 'Ended', CLOSED: 'Ended', EXPIRED: 'Ended', NOT_CONFIRMED: 'Not sent', CONFIRMING: 'Not sent',
  READY: 'Sent', STILL_VALID: 'Sent', DATA_UNAVAILABLE: 'Sent'};
/** An alert's state now, in one or two words. */
export function stateNow(item) {
  if (item.event === 'IDEA_TAKEN') return 'Taken';
  if (item.event === 'TARGET_HIT') return 'Target hit';
  if (item.event === 'STOP_HIT') return 'Stopped';
  if (ENDED.has(item.event) || item.lapsed) return 'Ended';
  if (item.life && LIFE_STATE[item.life]) return LIFE_STATE[item.life];
  return 'Sent';
}

export const BELL_KINDS = Object.freeze([['all', 'All'], ['idea', 'Ideas'], ['trade', 'Your trades'], ['system', 'System']]);

/**
 * The bell: {unread, rows, counts} from the Alert box answer. unread = what needs you (the box's own count, the same the
 * rail lists); rows = today's alerts newest first, every list of the box folded into one history: {id, at, time, kind,
 * word, contract, state, href, unread}; `kind` filters ('all' keeps every row).
 */
export function bellView(box, kind = 'all') {
  if (!box) return {unread: 0, rows: [], counts: {all: 0, idea: 0, trade: 0, system: 0}};
  const live = new Set((box.items || []).map((i) => i.id));
  const all = [...(box.items || []), ...(box.seen || []), ...(box.info || []), ...(box.snoozed || [])]
    .filter((i) => i.event !== 'IDEA_GROUP');
  const rows = all.map((i) => ({id: i.id, at: Number.isFinite(i.at) ? i.at : null, time: Number.isFinite(i.at) ? istClock(i.at) : '',
    kind: i.kind || 'idea', word: i.word, contract: displayContract(i.contract), state: stateNow(i), href: hrefOf(i), unread: live.has(i.id)}))
    .sort((a, b) => (b.at || 0) - (a.at || 0));
  const counts = {all: rows.length, idea: 0, trade: 0, system: 0};
  for (const r of rows) counts[r.kind] = (counts[r.kind] || 0) + 1;
  return {unread: box.needYou || 0, rows: kind === 'all' ? rows : rows.filter((r) => r.kind === kind), counts};
}

/** The rail row's one number: now against entry and the distance to the stop, or for a system row its short state. */
export function changedNumber(item) {
  const p = item.plan || {};
  const now = num(item.nowPrice), entry = num(p.entry), stop = num(p.stop);
  const parts = [];
  if (now !== null && entry !== null) {
    const pct = entry ? ((now - entry) / entry) * 100 : null;
    parts.push(`Now ${price(now)} vs entry ${price(entry)}${pct === null ? '' : ` (${pct >= 0 ? '+' : ''}${pct.toFixed(1)}%)`}`);
  }
  const from = now ?? entry;
  if (from !== null && stop !== null && from) parts.push(`${(Math.abs(from - stop) / from * 100).toFixed(1)}% to stop`);
  // a system alert has no card: its own line and what failed are the live row
  if (!parts.length && item.kind === 'system') return [item.line, item.what].filter(Boolean).join(' · ');
  return parts.join(' · ');
}

/** The rail: the live working list (taken ideas and group notices need nothing more), each a compact row. */
export function railRows(items) {
  return (items || []).filter((i) => i.event !== 'IDEA_GROUP' && i.event !== 'IDEA_TAKEN' && !i.lapsed)
    .map((i) => ({...i, number: changedNumber(i)}));
}
