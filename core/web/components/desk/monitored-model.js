// T-2687 (owner 2 Nov 2026): "Monitored" in plain words, the ideas you chose with "Monitor this idea" and what happened
// after. Pure: every number and word comes from the ideas service's Monitored read (ideas/monitored.py); no maths here except
// ordering and formatting. PAPER: an idea MarketMind followed, never your trade, never an order.
// Also the one wording of a Monitor / Reject click's answer (decisionFeedback), so a click that was NOT recorded says
// so and why, and stays on screen (useDeskActions keeps it in the clicked card's own row feedback).
import {exactMoney, fixed} from '../../lib/ui-core/money.js';
import {istEventTime} from '../../lib/ist-format.js';

export const MONITORED_PATH = '/monitored';
export const MONITORED_LABEL = 'PAPER · not your trade';
const RANK = {act: 0, watch: 1, info: 2};
const EVENT_WORDS = {STOP_HIT: 'Stop hit', TRAILING_STOP_HIT: 'Trailed stop hit', TIME_EXIT: 'Time exit',
  EXPIRY_EXIT: 'Expiry exit', TRACKING_ENDED: 'Tracking ended', IDEA_EXPIRED: 'Idea expired',
  IDEA_CANCELLED: 'Idea cancelled', IDEA_WITHDRAWN: 'Idea withdrawn'};
const FILL_WORDS = {CLICK_QUOTE: 'the ask when you clicked', ALERT_QUOTE: 'the ask when the card was shown',
  TAPE: 'the recorded quote', FALLBACK: "the card's entry plus slippage", LIVE_BID: 'the live best bid now',
  CANDLE: 'the minute bar price'};

export function eventWord(type) {
  const target = /^TARGET_(\d)_HIT$/.exec(type || '');
  return EVENT_WORDS[type] || (target ? `Target ${target[1]} hit` : String(type || '').toLowerCase());
}

/** GET the Monitored body (`base`: the ideas API base, deskApi()). */
export async function fetchMonitored(fetcher, base) {
  const r = await fetcher(`${base}${MONITORED_PATH}`, {cache: 'no-store'});
  let d = {};
  try { d = await r.json(); } catch { /* empty body */ }
  if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`);
  return d;
}

function paperLine(p) {
  if (!p) return 'no paper result (no idea lifecycle)';
  const entry = `in at ${fixed(p.entry_fill)} (${FILL_WORDS[p.entry_fill_basis] || p.entry_fill_basis || 'no price'})`;
  if (p.status === 'OPEN') return `${entry}; still open`;
  const exit = `out at ${fixed(p.exit_fill)} (${FILL_WORDS[p.exit_fill_basis] || p.exit_fill_basis || 'no price'})`;
  const net = p.net_rupees_1_lot === null || p.net_rupees_1_lot === undefined ? 'rupees not modelled'
    : `${exactMoney(p.net_rupees_1_lot, {sign: true})} after ${exactMoney(p.costs_rupees_1_lot)} costs, 1 lot`;
  return `${entry}, ${exit}${p.status === 'MARK' ? ' if closed now' : ''}: ${net}`;
}

function liveLine(row) {
  const live = row.live;
  if (!live || live.price === null || live.price === undefined) return `none (${live?.reason || row.live_reason || 'not read'})`;
  const age = live.age_s === null || live.age_s === undefined ? '' : `, ${Math.round(live.age_s)} s old`;
  return `${fixed(live.price)} (${live.basis === 'BEST_BID' ? 'best bid' : 'last traded'}${age})${live.label ? ` · ${live.label}` : ''}`;
}

/** One monitored idea: {id, title, urgency, tone, lines: [[label, text]]}. */
export function monitoredRowView(row, now = Date.now()) {
  const lv = row.levels || {};
  const plan = [['entry', lv.entry], ['T1', lv.t1], ['T2', lv.t2], ['stop', lv.stop]]
    .filter(([, v]) => v !== null && v !== undefined).map(([k, v]) => `${k} ${fixed(v)}`).join(' · ');
  const o = row.outcome;
  const lines = [['You clicked', istEventTime(row.clicked_at, now) || 'time unknown'], ['Plan', plan || 'no levels recorded']];
  if (o) {
    lines.push(['What came first', `${o.words}${o.first_at ? ` at ${istEventTime(o.first_at, now)}` : ''}`]);
    if (row.events?.length) {
      lines.push(['Since then', row.events.map(e => `${eventWord(e.type)} ${istEventTime(e.at, now)}${e.price !== null && e.price !== undefined ? ` (${fixed(e.price)})` : ''}${e.after_click ? '' : ' (before your click)'}`).join(' → ')]);
    }
  } else {
    lines.push(['What came first', row.reason || 'no idea lifecycle']);
  }
  lines.push(['Live premium', liveLine(row)]);
  lines.push(['Paper since your click', paperLine(row.paper)]);
  const first = o?.first;
  return {id: row.event_id, title: row.contract_label || row.contract || row.symbol || row.title || row.event_id,
    urgency: row.urgency || 'info', tone: first === 'STOP' ? 'bad' : first === 'T1' ? 'good' : undefined, lines,
    label: row.label || MONITORED_LABEL};
}

/** The card: rows ranked act now (a target or stop hit today) -> watch (still open) -> info, newest click first within. */
export function monitoredView(data, now = Date.now()) {
  if (!data) return null;
  const rows = [...(data.items || [])].sort((a, b) => (RANK[a.urgency] ?? 3) - (RANK[b.urgency] ?? 3)
    || String(b.clicked_at || '').localeCompare(String(a.clicked_at || '')));
  return {rows: rows.map(r => monitoredRowView(r, now)), label: data.label || MONITORED_LABEL, note: data.note || '',
    session: data.in_session ? 'Live in session' : 'Market closed: no live premium',
    days: data.days || 30};
}

/** The words of a Monitor / Reject click's answer. `error`: the thrown request error (its message is the server's
 *  detail). Returns {text, notAdded}: notAdded is true when a Monitor click was NOT recorded (it then stays in the card's row feedback). */
export function decisionFeedback(action, data, error) {
  const approve = action === 'approve';
  if (!error) {
    return {notAdded: false, text: approve ? '✓ Added to Monitored · recorded only, nothing is ordered'
      : `✓ ${data?.status || 'REJECTED'} · recorded only, nothing is ordered`};
  }
  const message = String(error?.message || error || 'no answer');
  const m = /^Already (APPROVED|REJECTED|LAPSED)\b/.exec(message);
  if (!approve) return {notAdded: false, text: m ? `ℹ Already ${m[1]} (decided earlier; nothing changed)` : `✗ Not rejected: ${message}`};
  if (m && m[1] === 'APPROVED') return {notAdded: false, text: 'ℹ Already in Monitored (you approved it earlier) · nothing is ordered'};
  const why = m ? `it was already ${m[1].toLowerCase()} (decided earlier)` : /^Lapsed:/.test(message)
    ? `its entry window had passed: ${message.replace(/^Lapsed:\s*/, '')}` : message;
  return {notAdded: true, text: `✗ NOT added to Monitored: ${why}`};
}
