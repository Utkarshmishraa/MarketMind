// T-1399 (T-1394 section 2, T-1361 section 1.3 / T-1360): the ONE Alert box model, pure (unit-tested in
// tests/t1399-alert-box.test.js). Its only source is the compact view=alerts payload the shell already polls
// (monitor-feed.js) run through the Desk's own alert rules (alerts-fx.js classify / plan via ./model evaluate): no copy of
// a rule here. Items: CRITICAL (your money), ACTION, every idea notification (T-3092: from its alert row, so it stays until
// Seen whatever its verification does; Ready, verified is the 'dec' tier), DATA (alerts / positions /
// checks unreadable); INFO is folded (count only); Seen = acknowledged (local or server), folded. Order: unacknowledged
// CRITICAL pinned on top newest first, then everything else newest first. Plain words: no codes, no ids.
import {evaluate} from './model';
import {alertMessage} from './alert-notice';
import {captureLossText} from './service-alerts';
import fx from './fx';
import itemLevels from '../../lib/position-levels.js';
import fmtCore from '../../lib/desk-logic/fmt-core.js';
import {tradeLinkOf} from './alert-count';
import tradeFocus from '../../lib/trade-focus.js';
import {istClock, istDateKey} from '../../lib/ist-format.js';   // R11-26: the one IST clock
import {actNowCounts, actNowEffect, ideaNeedsYou, railCounts, servedNeedsYou} from '../../lib/alert-view.js';   // T-2592: the one alert view-model
import {INDEX_ROOTS} from '../../lib/indices.js';

const WORD = {
  STOP_HIT: 'YOUR STOP', PLAN_EXIT_REACHED: 'EXIT TIME', TIME_EXIT: 'EXIT TIME', EXPIRY_EXIT: 'EXIT TIME',
  TARGET_HIT: 'TARGET', STOP_APPROACHING: 'NEAR STOP', TARGET_APPROACHING: 'NEAR TARGET', EARLY_EXIT_WARNING: 'WARNING',
  PLAN_EXIT_NEAR: 'EXIT TIME NEAR', QUOTE_STALE: 'DATA', WATCH_LOST: 'DATA', MONITORING_FAILED: 'DATA', TRAIL_PROFIT: 'TRAIL',
  NEW_IDEA: 'NEW IDEA', ENTRY_REACHED: 'ENTRY REACHED', READY_VERIFIED: 'READY, VERIFIED',
  IDEA_GROUP: 'MORE IDEAS', IDEA_TAKEN: 'TAKEN', APPROACHING: 'NEW IDEA', ENTRY_DETECTED: 'ENTRY FOUND', SERVICE_DOWN: 'SERVICE', CAPTURE_LOSS: 'DATA LOST', BACKUP_DRIVE_MISSING: 'BACKUP', NEWS_SOURCE_SILENT: 'NEWS FEED', MIA_STOP_REACHED: 'RULE TRAIL', STOP_PRICE_DOUBT: 'PRICE NOT BELIEVABLE',
};
const TIER = {critical: 'crit', warn: 'act', good: 'ok', info: 'info'};
const AFTER_CLOSE_WORD = 'OPEN AFTER CLOSE';   // owner 19 Nov 2026: a trade alert still open once the market has closed (./alert-session.js)
const NO_LONGER_TAKEABLE = 'NO_LONGER_TAKEABLE';   // the ideas lifecycle's state word (core/ideas/alerts/lifecycle.py)
const str = (v) => (v === null || v === undefined ? '' : String(v));
const TAKEN_LINE = 'Taken, now on Trades.';   // T-3459 part 2

/** T-4239 (owner 19 Nov 2026: "remove unwanted text"): an idea row's one line, the same words the Chrome notification reads
 *  (alert-notice.js alertMessage: the levels and when, from the server's facts) else the stored plan line; then what the alert
 *  adds (its priority, group, cost, exposure, order note). No "Ready, verified" again under the row's own word and no
 *  "Decide in Ideas; you buy in Kite if you choose" sentence: the row says what it is. */
export function ideaLine(e, planLine) {
  const said = alertMessage(e).line || str(planLine).replace(/\.$/, '');
  const detail = (str(e.detail) || str(e.label)).split('. ').filter((x) => x.replace(/\.$/, '') !== 'Ready, verified').join('. ');
  const text = [said, detail, str(e.exposure).replace(/\.$/, ''), str(e.orderNote)].filter(Boolean).join('. ');
  return `${text}${text ? '.' : ''}${str(e.parts?.late)}`;
}

/** Owner 10 Nov 2026 ("make sure the window is not flooded with alerts"): repeats fold. Alerts of one tier on one
 *  contract are ONE row (the first, newest, on top) with `count` and every `members` item, so Seen, Snooze and Clear act
 *  on all of them. Rows with no contract (data, service, the ideas notice) stay their own. Order kept. Pure. */
export function collapseRepeats(items) {
  const out = [], byKey = new Map();
  for (const item of items || []) {
    const contract = str(item.contract).trim();
    const key = contract && item.source !== 'data' && item.source !== 'group' && !item.service && !item.capture ?`${item.tier}|${contract}` : null;
    const head = key ? byKey.get(key) : null;
    if (head) { head.members.push(item); head.count = head.members.length; continue; }
    const row = {...item, members: [item], count: 1};
    if (key) byKey.set(key, row);
    out.push(row);
  }
  return out;
}

/** The rows drawn at once: every critical row, and the rest up to `max` rows in all; the others wait behind one
 *  "Show k more" (or all, once expanded). Pure. */
export function visibleRows(items, max, expanded = false) {
  const list = items || [];
  if (expanded) return {shown: list, hidden: 0};
  const n = Math.max(list.filter((i) => i.tier === 'crit').length, Number(max) || 0);
  return {shown: list.slice(0, n), hidden: Math.max(0, list.length - n)};
}

/** Every alert a (possibly folded) row stands for. */
export const membersOf = (rows) => (rows || []).flatMap((r) => (Array.isArray(r.members) && r.members.length ? r.members : [r]));

/** Owner 13 Nov 2026 ("mostly for stocks and there is no separation now for stock and options"): which list an alert
 *  belongs to. 'options': an F&O contract (an option ending CE / PE, a future ending FUT) or an index underlying;
 *  'stocks': a stock idea or trade without a derivative contract; 'other': data, service and group rows (shown under
 *  every choice). Pure. */
const INDEX_UNDERLYINGS = new Set(INDEX_ROOTS);   // T-3660: every recorded index (lib/indices.js)
export function alertSegment({tradingsymbol = '', symbol = '', category = ''} = {}) {
  const ts = str(tradingsymbol).trim().toUpperCase(), sym = str(symbol).trim().toUpperCase();
  if (!ts && !sym) return 'other';
  if (/\d(CE|PE)$/.test(ts) || /FUT$/.test(ts) || INDEX_UNDERLYINGS.has(sym) || INDEX_UNDERLYINGS.has(ts)) return 'options';
  if (/OPTION|INDEX/i.test(str(category))) return 'options';
  return 'stocks';
}
export const SEGMENTS = Object.freeze([['all', 'All'], ['options', 'Options'], ['stocks', 'Stocks']]);
/** The rows of one choice: 'all' keeps every row; a segment keeps its own rows plus 'other' and every critical row. */
export const inSegment = (items, seg) => (seg === 'all' ? items || []
  : (items || []).filter((i) => i.segment === seg || i.segment === 'other' || !i.segment || i.tier === 'crit'));
/** Count per segment of the rows that need you (Seen and Information are not counted). */
export function segmentCounts(items) {
  const c = {all: 0, options: 0, stocks: 0};
  for (const i of items || []) { c.all += 1; if (i.segment === 'options' || i.segment === 'stocks') c[i.segment] += 1; }
  return c;
}

/** The contract of a queue item (the compact view keeps contract.tradingsymbol, payload.contract, tradingsymbol). */
const ideaContract = (i) => str(i?.contract?.tradingsymbol || i?.payload?.contract?.tradingsymbol || i?.tradingsymbol || i?.symbol || i?.payload?.symbol);

/**
 * T-2383 (owner 30 Oct 07:08: on the phone the trader glances AND decides): a new idea's entry, stop and the server's
 * risk for one lot, read by the Desk's own rule (lib/position-levels.js), as one line: "Entry 121.68 · Stop
 * 100.00 · Risk 1 lot: ₹2,380 (...)". A level the card does not carry yet is said in words; '' when it carries none.
 */
export function ideaLevelsLine(item) {
  const lv = itemLevels.levelsOfItem(item);
  const risk = itemLevels.riskText(item);
  if (lv.entry === null && lv.stop === null && !risk) return '';
  const level = (word, v) => `${word} ${v === null ? 'not set yet' : fmtCore.price(v)}`;
  const note = lv.stop !== null && typeof item?.stop_pair?.note === 'string' && item.stop_pair.note ? ` (${item.stop_pair.note})` : '';
  return [level('Entry', lv.entry), `${level('Stop', lv.stop)}${note}`, risk || 'Risk not given'].join(' · ');
}

const fin = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : (typeof v === 'string' && v.trim() && Number.isFinite(Number(v)) ? Number(v) : null));
/** Owner 16 Nov 2026 (one job per alert surface, ./surfaces.js): an idea card's plan {entry, stop, t1} and its now price. */
export function cardPlan(card) {
  if (!card) return {plan: null, nowPrice: null};
  const lv = itemLevels.levelsOfItem(card);
  const t1 = Array.isArray(lv.targets) ? fin(lv.targets[0]) : null;
  return {plan: {entry: lv.entry, stop: lv.stop, t1}, nowPrice: fin(card.ltp ?? card.payload?.ltp ?? card.quote?.ltp)};
}
/** How past alerts of an idea's kind did after the fact, as served on its card (core ideas/alert_record.py): its chips
 *  record: its lines' words (a sent line and a paper line apart, each with the last session it covers); an empty list
 *  when the record was read and holds no alert of this kind ("no record yet"); no chip when the card carries no record
 *  (not read). A label only: it never changes the alert's tier, word or sound. */
export const NO_RECORD = 'Past alerts of this kind: no record yet';
export function recordChips(card) {
  if (!Array.isArray(card?.record)) return [];
  const lines = card.record.filter((t) => typeof t === 'string' && t);
  return (card.record.length ? lines : [NO_RECORD]).map((text) => ({text, tone: 'mute'}));
}
/** An open position's plan {entry: average price, stop in force, t1} and its now price (the Tracker's row). */
function positionPlan(row) {
  if (!row) return {plan: null, nowPrice: null};
  const targets = Array.isArray(row.targets) ? row.targets : [];
  return {plan: {entry: fin(row.avg_price), stop: fin(fx.rowStop(row)), t1: fin(targets[0])}, nowPrice: fin(row.ltp)};
}

/**
 * monitor: the view=alerts body (null before the first read); error: the feed's failure ('' when fine); feedAt: ms of the
 * last good read; isAcked(id): local or server acknowledgement; now: ms; firstSeen: Map id -> ms (the caller keeps it,
 * so an idea without an event time is aged from when this browser first saw it); received: Map id -> ms this browser
 * first received each alert (model.js readReceipts, T-2404: LATE is measured to that receipt, not to now).
 */
export function alertBox({monitor, error = '', feedAt = null, isAcked = () => false, now, firstSeen = new Map(),
  snoozedUntil = () => null, isDismissed = () => false, received = null, market = 'unknown'}) {
  const live = [], seen = [], info = [], snoozed = [];
  const put = (item) => {
    if (isDismissed(item.id)) return;   // T-2037: cleared here; the server keeps it in history and the next read drops it
    if (!firstSeen.has(item.id)) firstSeen.set(item.id, Number.isFinite(item.at) ? item.at : now);
    const at = Number.isFinite(item.at) ? item.at : firstSeen.get(item.id);
    const full = {...item, at, segment: item.segment || 'other'};
    const until = item.severity === 'critical' ? null : snoozedUntil(item.id);   // a CRITICAL alert is never snoozed
    if (Number.isFinite(until) && until > now) snoozed.push({...full, snoozedUntil: until});
    else if (item.tier === 'info') info.push(full);
    else if (isAcked(item.id)) seen.push(full);
    else live.push(full);
  };
  if (monitor) {
    // owner 19 Nov 2026: `market` = 'open' | 'closed' | 'unknown' (./alert-session.js); once closed a critical trade alert is a calm row (afterClose)
    const {effects} = evaluate({monitor, now, fired: new Set(), acked: () => false, received, market});
    const groups = [];
    const cards = new Map((Array.isArray(monitor.queue?.items) ? monitor.queue.items : [])
      .filter((i) => i && i.payload?.idea_id).map((i) => [str(i.payload.idea_id), i]));
    // T-3114: a blocked, held or watch idea has no queue.items row: its alert carries its card
    for (const a of monitor.alerts || []) if (a?.card && a.idea_id && !cards.has(str(a.idea_id))) cards.set(str(a.idea_id), a.card);
    const lives = new Map((monitor.alerts || []).filter(a => a?.lifecycle?.state && a.idea_id).map(a => [str(a.idea_id), str(a.lifecycle.state)]));
    const rows = new Map((Array.isArray(monitor.active) ? monitor.active : []).filter(Boolean).map(r => [str(r.position_id || r.key), r]));
    const plans = new Map((monitor.alerts || []).filter(a => a?.card?.plan_line && a.idea_id).map(a => [str(a.idea_id), a.card.plan_line]));   // owner 7 Nov: levels are the plan
    const records = new Map((monitor.alerts || []).filter(a => a?.card?.record && a.idea_id).map(a => [str(a.idea_id), recordChips(a.card)]));   // its kind's record
    // T-3459 part 2 (owner 13 Nov: "i took it and now its gone"): an idea with an open position linked to it is taken
    const taken = new Map((Array.isArray(monitor.active) ? monitor.active : [])
      .filter((r) => r?.link?.idea_id && r.status !== 'CLOSED').map((r) => [str(r.link.idea_id), r]));
    const putTaken = (id, row, e = {}) => {
      const tradingsymbol = str(e.tradingsymbol || row.tradingsymbol), symbol = str(e.symbol || row.name || tradingsymbol);
      const at = Number.isFinite(e.at) ? e.at : Date.parse(row.link.entered_at || row.opened_at);
      put({id, tier: 'ok', word: WORD.IDEA_TAKEN, event: 'IDEA_TAKEN', severity: 'good', source: 'idea', kind: 'idea', actNow: false, symbol, contract: symbol,
        segment: alertSegment({tradingsymbol, symbol: e.symbol, category: e.category}), quick: {symbol: tradingsymbol || symbol},
        line: TAKEN_LINE, at: Number.isFinite(at) ? at : null, trade: tradeFocus.tradeHref(str(row.position_id || row.key)), desk: false});
    };
    const served = servedNeedsYou(monitor);   // T-3825: the Ideas page's Act now list decides an idea's act now
    // T-4185 (live 19 Nov 2026: Ideas 'Take now 5', the bell 4): an alert the Ideas page lists under Take now needs you in the bell
    // and the panel too: one list. T-4259: a system alert (service, lost data, backup drive, news source) is no longer in Take
    // now, so it is listed in this panel without act now
    const servedAlert = (e) => Boolean(served && served.alerts.has(str(e.id)));
    const shownIdeas = new Set(effects.map((e) => str(e.ideaId)).filter(Boolean));
    for (const e of effects) {
      if ((e.why || []).includes('too old')) continue;   // a transient event past its hold (alerts-fx rule)
      if (e.flow === 'group') { groups.push(e); continue; }   // T-3092: listed after its ideas, for those still waiting
      if (e.flow === 'joined') continue;   // owner 7 Nov: listed in its stock and side's one alert; its own card stays in Ideas
      if (e.service) {   // T-2126: a service alert (./service-alerts): what is down, no contract, no Desk link
        put({id: e.id, tier: TIER[e.severity] || 'crit', word: WORD[e.event], event: e.event, severity: e.severity, source: e.source, kind: 'system', actNow: servedAlert(e),
          contract: str(e.service.label || e.service.service), line: str(e.parts?.message || e.label) + str(e.parts?.late),
          what: str(e.service.what), service: e.service, at: Number.isFinite(e.at) ? e.at : null, desk: false});
        continue;
      }
      if (e.capture) {   // T-3190: lost live data (./service-alerts): which symbols, minutes, repairable tonight; no Restart
        put({id: e.id, tier: TIER[e.severity] || 'act', word: WORD[e.event], event: e.event, severity: e.severity, source: e.source, kind: 'system', actNow: servedAlert(e),
          contract: 'Live data capture', line: str(e.parts?.message || e.label) + str(e.parts?.late),
          what: captureLossText(e.capture), capture: e.capture, at: Number.isFinite(e.at) ? e.at : null, desk: false});
        continue;
      }
      if (e.drive) {   // T-3353: the external backup drive is not attached; one alert per outage, no Desk link
        put({id: e.id, tier: TIER[e.severity] || 'act', word: WORD[e.event], event: e.event, severity: e.severity, source: e.source, kind: 'system', actNow: servedAlert(e),
          contract: 'Backup drive', line: str(e.parts?.message || e.label) + str(e.parts?.late), what: str(e.drive.what),
          at: Number.isFinite(e.at) ? e.at : null, desk: false});
        continue;
      }
      if (e.feed) {   // T-3738: an official news source with no good read in session; silent, no Desk link
        put({id: e.id, tier: TIER[e.severity] || 'act', word: WORD[e.event], event: e.event, severity: e.severity, source: e.source, kind: 'system', actNow: false,
          contract: str(e.feed.name || e.feed.source || 'News source'), line: str(e.parts?.message || e.label) + str(e.parts?.late), what: str(e.feed.what),
          at: Number.isFinite(e.at) ? e.at : null, desk: false});
        continue;
      }
      if (e.everyEvent) {   // T-3092: an idea's notification states its verification; the card gives its levels and focus
        if (taken.has(str(e.ideaId))) { putTaken(e.id, taken.get(str(e.ideaId)), e); continue; }   // T-3459: says so, stays
        const card = cards.get(str(e.ideaId));
        // T-4185 (live 19 Nov 2026: the panel listed BANKNIFTY DEC 62400 CE as 'Ready, verified' while Ideas said 'No longer takeable'):
        // an alert that was verified when it went out, whose idea has since stopped being takeable (its lifecycle), is no longer ready
        const lapsed = Boolean(e.lapsed) || (e.verified === true && lives.get(str(e.ideaId)) === NO_LONGER_TAKEABLE);
        // T-3114: word and tier follow the verification now, never the event alone
        put({id: e.id, tier: lapsed ? 'act' : e.verified ? 'dec' : TIER[e.severity], word: lapsed ? 'NO LONGER READY' : e.verified ? WORD.READY_VERIFIED : WORD[e.event], event: e.event, severity: e.severity, source: e.source,
          kind: 'idea', ideaId: str(e.ideaId), actNow: ideaNeedsYou(e, served), lapsed, life: lives.get(str(e.ideaId)) || null, ...cardPlan(card),
          segment: alertSegment({tradingsymbol: e.tradingsymbol, symbol: e.symbol, category: e.category || e.alert?.category}), symbol: e.symbol, contract: str(e.symbol || e.tradingsymbol), quick: {symbol: str(e.tradingsymbol || e.symbol)},
          line: ideaLine(e, plans.get(str(e.ideaId))), levels: card ? ideaLevelsLine(card) : '', news: e.news || null, record: records.get(str(e.ideaId)) || [],   // T-3611: the news warning, apart from the line
          at: Number.isFinite(e.at) ? e.at : null, desk: true, focus: str(card?.event_id || e.id)});
        continue;
      }
      const trade = tradeLinkOf(e);   // T-2507: your trade's alert opens it on Trades; any other opens in Ideas
      const row = rows.get(str(e.positionId)) || null;
      put({id: e.id, tier: TIER[e.severity] || 'info', word: e.afterClose ? AFTER_CLOSE_WORD : WORD[e.event] || str(e.label).toUpperCase().slice(0, 14),
        event: e.event, severity: e.severity, source: e.source, kind: trade || row || e.positionId ? 'trade' : 'idea', ...(e.afterClose ? {afterClose: true} : {}),
        actNow: !e.afterClose && (actNowEffect(e) || servedAlert(e)), ...positionPlan(row), symbol: e.symbol, contract: str(e.tradingsymbol || e.symbol), segment: alertSegment({tradingsymbol: e.tradingsymbol, symbol: e.symbol, category: e.category || e.alert?.category}),
        quick: {symbol: str(e.tradingsymbol || e.symbol), positionId: e.positionId ?? null},   // T-1475: the contract's quick view
        line: str(e.parts?.message || e.label) + str(e.parts?.late), at: Number.isFinite(e.at) ? e.at : null, trade, desk: !trade});
    }
    // T-3459: an idea taken today whose alert left the list (cleared when taken) still says it, rather than vanishing
    // T-3825: an idea of the Ideas page's Act now list with no alert row in this answer (a stock idea whose alert left the
    // compact list) still needs you now: listed here too, so the alert control and Take now are one list
    for (const n of served ? served.items : []) {
      if (n.kind !== 'idea' || !n.idea_id || shownIdeas.has(str(n.idea_id)) || taken.has(str(n.idea_id))) continue;
      const at = Date.parse(n.at || '');
      put({id: `act:${n.idea_id}`, tier: 'dec', word: WORD.READY_VERIFIED, event: 'READY_VERIFIED', severity: 'good', source: 'idea',
        kind: 'idea', ideaId: str(n.idea_id), actNow: true, contract: str(n.label).replace(/^(Buy|Sell) /, ''), segment: 'other',
        line: 'In Ideas › Act now.', at: Number.isFinite(at) ? at : null, desk: true, focus: str(n.event_id || n.key)});
    }
    const today = istDateKey(now);
    for (const [ideaId, row] of taken) {
      if (!shownIdeas.has(ideaId) && today && istDateKey(row.link.entered_at || row.opened_at) === today) putTaken(`taken:${ideaId}`, row);
    }
    for (const g of groups) {   // T-3092: the one notice of a window's other ideas; each still has its own row above
      const waiting = g.members.filter((m) => live.some((i) => i.id === m.id));
      if (waiting.length) put({id: g.id, tier: 'act', word: WORD.IDEA_GROUP, event: 'IDEA_GROUP', severity: g.severity, source: 'group', kind: 'idea', actNow: false,
        contract: fx.groupWords(waiting), line: 'One sound for the group: each idea has its own row in this list.', at: g.at, desk: false});
    }
    if (monitor.active === null) {
      put({id: 'data:positions', tier: 'crit', word: 'DATA', event: 'POSITIONS_UNKNOWN', severity: 'critical', source: 'data', kind: 'system', actNow: false,
        contract: 'Your positions', line: 'Could not be read: stops and targets are not being watched.', at: null});
    }
    if (monitor.alerts_derived === null) {
      put({id: 'data:checks', tier: 'act', word: 'DATA', event: 'CHECKS_UNKNOWN', severity: 'warn', source: 'data', kind: 'system', actNow: false,
        contract: 'Alert checks', line: 'The alert service is not readable: near-stop and stale-price checks are paused.', at: null});
    }
  }
  if (error) {
    put({id: 'data:feed', tier: 'act', word: 'DATA', event: 'ALERTS_UNREADABLE', severity: 'warn', source: 'data', kind: 'system', actNow: false, contract: 'Alerts',
      line: monitor ? 'Not readable: the list shows the last known alerts.' : 'Not readable yet: no alert can be shown.', at: null});
  }
  const newest = (a, b) => (b.at || 0) - (a.at || 0);
  const crit = live.filter((i) => i.tier === 'crit').sort(newest);
  const rest = live.filter((i) => i.tier !== 'crit').sort(newest);
  const items = collapseRepeats([...crit, ...rest]);
  return {
    items, seen: collapseRepeats(seen.sort(newest)), info: collapseRepeats(info.sort(newest)),
    snoozed: snoozed.sort((a, b) => a.snoozedUntil - b.snoozedUntil),   // T-2037: back in the list when the snooze ends
    // a notice repeats its ideas: not counted twice; a taken idea (T-3459) needs nothing more from you
    // owner 16 Nov 2026: an idea that is no longer ready left its plan: history (the bell), not the live list
    ...railCounts(items.filter((i) => i.event !== 'IDEA_GROUP' && i.event !== 'IDEA_TAKEN' && !i.lapsed)),
    actNow: actNowCounts(items),   // T-3825: the alert control's number: the Take now list, each once
      // T-2592 (lib/alert-view.js): every open item needs you (INFO folded, Seen done); critical apart
    checkedAt: feedAt, state: error ? (monitor ? 'stale' : 'unreadable') : monitor ? 'ok' : 'loading',
  };
}

/** The poll footer: "Checked 12:03:46 · 2 s", amber when more than two polls were missed. */
export function checkedView(feedAt, now, pollMs) {
  if (!Number.isFinite(feedAt) || !Number.isFinite(now)) return {text: 'Not checked yet', stale: false};
  const s = Math.max(0, Math.round((now - feedAt) / 1000));
  const clock = istClock(feedAt, true);
  const age = s < 60 ? `${s} s` : s < 3600 ? `${Math.floor(s / 60)} min` : `${Math.floor(s / 3600)} h`;
  return {text: `Checked ${clock} · ${age}`, stale: now - feedAt > 2 * pollMs + 5000};
}
