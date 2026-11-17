// Owner 16 Nov 2026 ("Alerts are coming as a banner, as a side menu and as a bell icon: make it useful and not run the
// same details in 3 places"): the ONE split of the alert surfaces, pure (tests/alert-surfaces-16-nov.test.jsx). All
// three read the same Alert box answer (./alert-box.js alertBox over the one monitor feed) and the same acknowledgement
// state, so acknowledging in one clears the others. Each has one job, with no detail repeated across them:
//   banner  only a NEW act-now alert (a verified idea, a critical alert or a target on your money), once, for a short
//           time: one line (what, entry, stop, T1) and the one action; a second alert stacks as a count. Never for
//           watch or information. Sounds follow the same rule (lib/alert-view.js actNowEffect).
//   bell    the unread count and today's history by time, each with its state now (sent, target hit, stopped, ended,
//           not sent, taken), filtered by kind; an entry opens its idea or trade. No levels, no sentence.
//   rail    the LIVE working list: what needs you now (act-now ideas still inside their plan, positions needing
//           attention), each a compact row with the one number that changed (now against entry, distance to stop).
//           No history, no sentence already on the card.
// Decision support only: nothing here orders, approves or hides an alert from the history.
import fmtCore from '../../lib/desk-logic/fmt-core.js';
import {istClock} from '../../lib/ist-format.js';
import {alertsHref} from './alert-count';
import {actNowCounts} from '../../lib/alert-view.js';
import {kiteDisplayName, kiteSymbol, parseTradingsymbol} from '../../lib/personal-trades';

/** How long a new act-now alert's banner stays (ms) and how new an alert must be to banner at all. */
export const BANNER_MS = 12_000;
export const BANNER_NEW_MS = 120_000;

const num = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const price = (v) => (num(v) === null ? null : fmtCore.price(v));

/** An Alert box row that asks the owner to act now: the server-made `actNow` flag (alert-box.js), never data or service rows. */
export const isActNow = (item) => Boolean(item && item.actNow === true && item.kind !== 'system');

/** Where an alert opens: your trade on Trades, any other on its Ideas card. */
export const hrefOf = (item) => (item?.trade ? item.trade : item?.desk ? alertsHref(item.focus || item.id) : null);

// T-3825 (owner 17 Nov 2026: the banner read "TARGET · NIFTY26N1725000CE"): what happened, in plain words after the
// contract's display name; an event not listed says its word in lower case
const BANNER_WORDS = Object.freeze({TARGET_HIT: 'reached its target', STOP_HIT: 'reached your stop', MIA_STOP_REACHED: 'reached the rule trail stop',
  PLAN_EXIT_REACHED: 'reached your exit time', TIME_EXIT: 'reached your exit time', EXPIRY_EXIT: 'reached its expiry exit',
  WATCH_LOST: 'is not being watched: price data lost', MONITORING_FAILED: 'is not being watched: price data lost',
  QUOTE_STALE: 'has a stale price: not being watched', TRAIL_PROFIT: 'can trail its stop', READY_VERIFIED: 'is ready to take',
  NEW_IDEA: 'is ready to take', ENTRY_REACHED: 'is ready to take', APPROACHING: 'is ready to take', ENTRY_DETECTED: 'is ready to take'});

/** The contract as the cards name it (lib/personal-trades kiteDisplayName: "NIFTY 17th w NOV 25000 CE"), never the
 *  raw trading code; a name that is not a trading code stays as it is. */
export const displayContract = (contract) => {
  const raw = String(contract || '').trim();
  return raw && kiteSymbol(raw) && parseTradingsymbol(raw) ? kiteDisplayName({tradingsymbol: raw}) : raw;
};

/** The banner's one line in plain words: "NIFTY 17th w NOV 25000 CE reached its target: Entry 345.20 · Stop 358.30 ·
 *  T1 421.05" (what happened to which contract, then entry, stop and T1 when known). */
export function bannerLine(item) {
  const name = displayContract(item.contract);
  const happened = BANNER_WORDS[item.event] || String(item.word || '').toLowerCase();
  const what = [name, happened].filter(Boolean).join(' ');
  const p = item.plan || {};
  const levels = [['Entry', p.entry], ['Stop', p.stop], ['T1', p.t1]].filter(([, v]) => num(v) !== null).map(([w, v]) => `${w} ${price(v)}`);
  return levels.length ? `${what}: ${levels.join(' · ')}` : what;
}

/**
 * The banner, or null. items: the Alert box's live list (unacknowledged, not snoozed); now: ms; shownAt: Map id -> ms the
 * banner first showed that alert (the caller keeps it per tab and records every alert this answer stacks). An alert is
 * bannered once: BANNER_MS after it first showed it is gone, and an alert older than BANNER_NEW_MS never banners (a tab
 * opened later does not replay the morning). -> {id, line, href, action, more, ids}
 */
export function bannerView(items, now, shownAt = new Map()) {
  if (!Number.isFinite(now)) return null;
  const fresh = (items || []).filter((i) => isActNow(i) && Number.isFinite(i.at) && now - i.at <= BANNER_NEW_MS
    && !(shownAt.has(i.id) && now - shownAt.get(i.id) > BANNER_MS))
    .sort((a, b) => b.at - a.at);
  if (!fresh.length) return null;
  const head = fresh.find((i) => i.tier === 'crit') || fresh[0];
  // T-3825: "+N more" is the rest of the act-now list (the bell's number), not only the alerts that are new
  const all = actNowCounts(items).count;
  return {id: head.id, tier: head.tier, line: bannerLine(head), href: hrefOf(head), action: head.trade ? 'Open trade' : 'Open idea',
    more: Math.max(0, all - 1), ids: fresh.map((i) => i.id)};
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
    kind: i.kind || 'idea', word: i.word, contract: i.contract || '', state: stateNow(i), href: hrefOf(i), unread: live.has(i.id)}))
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
