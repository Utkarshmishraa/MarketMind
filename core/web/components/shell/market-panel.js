// T-1399 (T-1394 section 2.1); T-2507 (design 8.1 / 8.2): the header strip model. Pure: everything comes from the
// shell's one status hook (lib/use-shell-status.js: session mode, WS stream, the lean board view, the ONE
// /api/market/indices poll) and the shared risk-day read (/api/ideas/risk-day open_risk + its open legs; no maths
// here). The strip, in this order: Session "In session · 3 h 19 m left" (+ the holiday or special-session line) · Kite
// "Kite OK until 06:00" (T-2514: the server's kite item of header.readiness, lib/readiness.ts kiteItem) · Data "Prices 2 s · capture OK" (lib/data-freshness.ts, the reader of the board's header.data;
// the status read age is its tooltip) · Ready (lib/readiness.ts headerReadiness, the reader of header.readiness) · Open risk "3 open · ₹16,394 at stops" · Alerts (alerts-global/alert-count.js)
// · the index rows. Open risk is lib/open-risk.ts openRiskTotal (the one reader; never a P&L figure). Unit-tested in
// tests/shell.test.jsx and tests/t2507-header-strip.test.js.
import {ageOf, quoteStaleLimit} from '../../lib/ui-core/age.js';
import {ageText, istClock, timestampAge} from '../../lib/ist-format';
import {openRiskTotal} from '../../lib/open-risk';
import {changeTone} from '../../lib/ui-core/kpi-state';
import {countdown, phaseShort} from './model';
import {shellPhase} from '../../lib/session-phase';
import {KITE_TOKEN, kiteEndsBeforeOpen, kiteEndsWords, kiteValidUntil} from '../../lib/kite-state';
import {dayLabel, hmText, specialSession} from '../../lib/market-calendar.js';
import {dataFreshness} from '../../lib/data-freshness';
import {headerReadiness, kiteItem} from '../../lib/readiness';
import {LAST_SESSION_SOURCE, lastSessionLabel} from '../../lib/last-session';
import {LAYOUT} from '../../lib/ui-layout.js';
import {signedNumber} from '../../lib/ui-core/money.js';

import {NOT_RECORDED, everyIndex, indexEntry, indexShortName} from '../../lib/indices.js';

const VIX = 'India VIX';
const VIX_SYMBOL = 'INDIAVIX';
/** T-2580: the strip's short plain name of an index (layout.json ticker.shortNames); a symbol not listed keeps its full name.
 *  T-3813: an index of the one list takes its one short name (lib/indices.js indexShortName: spelled as its display name). */
export function shortIndexName(symbol, name) {
  if (indexEntry(symbol)) return indexShortName(symbol, name);
  const short = LAYOUT.ticker?.shortNames?.[String(symbol || '').toUpperCase()];
  return typeof short === 'string' && short ? short : name;
}
const PRICE = new Intl.NumberFormat('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
const num = (v) => (v === null || v === undefined || v === '' ? NaN : Number(v));
/** How long a page with no index prices yet counts a failed first read as still being read. */
export const FIRST_READ_GRACE_MS = 8_000;
export const CLOSED_PHASES = new Set(['CLOSED', 'HOLIDAY', 'EARLY', 'POSTAUCTION']);

/** "IN SESSION · 3 h 19 m left", "CLOSED · opens in 14 h", "PRE-OPEN · opens in 9 min"; the clock is in the header. */
export function sessionView(status, now) {
  const ctx = status?.context || null;
  if (status?.session === undefined || !Number.isFinite(now)) return {text: 'Session …', tone: 'info', id: 'LOADING', title: 'Reading the exchange calendar'};
  const phase = shellPhase({server: status.session, config: ctx, now});
  const cd = phase.id !== 'UNVERIFIED' ? countdown(status.session, status.sessionAt, now) : null;
  const head = phaseShort(phase);
  const tail = !cd ? '' : cd.kind === 'opens' ? ` · opens in ${ageText(cd.seconds)}` : ` · ${ageText(cd.seconds)} left`;
  const tone = {ok: 'ok', action: 'act', decide: 'dec', critical: 'crit'}[phase.tone] || 'info';
  const line = dayLine(phase, ctx);
  return {text: `${head}${tail}`, tone, id: phase.id, title: `${phase.label}${cd ? ` · ${cd.text}` : ''}${line ? ` · ${line}` : ''}`, phase, line};
}

/**
 * T-2507 (design 8.4.5): the holiday or special-session line of the Session chip, from the served schedule
 * ("Muhurat session 18:15-19:15", "Exchange holiday · opens Mon 3 Nov"); '' on a regular day.
 */
export function dayLine(phase, ctx) {
  if (!phase) return '';
  const next = phase.next ? dayLabel(phase.next) : '';
  if (phase.id === 'HOLIDAY') return `Exchange holiday${next ? ` · opens ${next}` : ''}`;
  if (phase.weekend) return next ? `Weekend · opens ${next}` : 'Weekend';
  const special = phase.date ? specialSession(ctx?.schedule, phase.date) : null;
  if (!special) return '';
  const t = phase.times || {};
  const span = Number.isFinite(t.open) && Array.isArray(t.foCont) ? ` ${hmText(t.open)}-${hmText(t.foCont[1])}` : '';
  return `${special.name || special.label || 'Special session'}${span}`;
}

/**
 * The Kite chip: "Kite OK until 06:00" (a Kite login ends at 06:00 IST the next day), "Kite logged out", "Kite not
 * verified", "Dev PC" (no Kite here). T-2514: ONE Kite reading, the server's kite item (core/ideas/header_facts.py kite_item,
 * served in the board's header.readiness, which also knows the machine role); this only picks the chip's words and tone
 * (logged out is red while the market can trade). The quote age is the Data chip's, not this one's.
 */
export function kiteChip(status, now, phase, registry = null) {
  const chip = kiteChipBase(status, now, phase, registry);
  // T-4277: a login that ends before the next open is a warning in amber with its plain words, never a green "until 06:00"
  if (chip.state !== 'connected' || !kiteEndsBeforeOpen(now, phase)) return chip;
  return {...chip, tone: 'act', warn: kiteEndsWords(), full: kiteEndsWords(), until: `${kiteEndsWords()}.`};
}

function kiteChipBase(status, now, phase, registry) {
  const one = serverKiteChip(status, now, phase);
  const rows = kiteAccountRows(registry);
  // T-3410 (owner 12 Nov 2026): with two Kite accounts the ONE chip names both ("Kite A ✓ B ✓ until 06:00"); each
  // account's words are in its popover. One account, a dev PC, or the account list not read: the server's one reading.
  if (rows.length < 2 || one.state === 'dev') return {...one, accounts: rows};
  const anyIn = rows.some((r) => r.state === 'in'), anyOut = rows.some((r) => r.state === 'out');
  const until = anyIn ? ` until ${KITE_TOKEN.expiresAt}` : '';
  const live = phase && !['CLOSED', 'HOLIDAY', 'UNVERIFIED'].includes(phase.id);
  const tone = rows.every((r) => r.state === 'in') ? 'ok' : anyOut && live ? 'crit' : 'act';
  return {text: `Kite ${rows.map((r) => `${r.name} ${r.mark}`).join(' ')}${until}`, short: `Kite ${rows.map((r) => `${r.name}${r.mark}`).join(' ')}`,
    full: `${rows.map((r) => `${r.label}: ${r.words}`).join(' · ')}${anyIn ? ` · good until ${kiteValidUntil(now)}` : ''}`,
    until: anyIn ? `Good until ${kiteValidUntil(now)} (Kite ends every login then).` : 'No account is logged in.', tone, state: anyOut ? 'expired' : anyIn ? 'connected' : 'unverified', loggedOut: anyOut, accounts: rows};
}

/** The server's one Kite reading in chip words (T-2514; the one-account machine and the fallback of the two-account chip). */
function serverKiteChip(status, now, phase) {
  const k = kiteItem(status?.operations?.header);
  if (!k) {
    if (status?.operationsPending && !status?.operationsError) return {text: 'Kite …', short: 'Kite …', full: 'Reading the Kite status', tone: 'info', state: 'pending'};
    return {text: 'Kite not known', short: 'Kite unsure', full: 'The Kite status could not be read (the readiness answer did not arrive)', tone: 'act', state: 'unknown'};
  }
  if (k.state === 'dev') return {text: 'Dev PC', short: 'Dev PC', full: `Dev PC, no Kite · ${k.words} · never logged in here (it would log the live PC out)`, tone: 'info', state: 'dev'};
  if (k.state === 'connected') {
    return {text: `Kite OK until ${KITE_TOKEN.expiresAt}`, short: 'Kite OK', full: `Logged in; good until ${kiteValidUntil(now)} (Kite ends every login then)`, tone: 'ok', state: 'connected'};
  }
  if (k.state !== 'expired' && k.state !== 'unconfigured') {
    return {text: 'Kite not verified', short: 'Kite unsure', full: `${k.words}. This is not the same as logged out`, tone: 'act', state: 'unverified'};
  }
  const live = phase && !['CLOSED', 'HOLIDAY', 'UNVERIFIED'].includes(phase.id);
  return {text: 'Kite logged out', short: 'Kite out', full: `${k.words}: log in on the live PC`, tone: live ? 'crit' : 'act', loggedOut: true, state: 'expired'};
}

/** "A" for "Account A (main)"; any other label stays itself without its bracket. Pure. */
export function accountName(label, id = '') {
  const name = String(label || id || '').replace(/\([^)]*\)/g, '').trim();
  const m = /^account\s+(\S+)$/i.exec(name);
  return m ? m[1] : name;
}

const ACCOUNT_STATE = {in: {mark: '✓', words: 'logged in'}, out: {mark: '✗', words: 'not logged in'}, unsure: {mark: '?', words: 'login not checked yet'}};

/** Each registered Kite account (GET /api/broker/kite/accounts, T-3313: never a key or token), in the served order:
 *  {id, name, label, role, state 'in'|'out'|'unsure', mark, words, since}. [] when the list was not read. Pure. */
export function kiteAccountRows(registry) {
  const list = Array.isArray(registry?.accounts) ? registry.accounts : [];
  return list.map((a) => {
    const state = a?.connected === true ? 'in' : a?.tokenUnverified === true ? 'unsure' : 'out';
    return {id: String(a?.account || ''), name: accountName(a?.label, a?.account), label: String(a?.label || a?.account || ''),
      role: a?.role === 'book' ? 'book' : 'tracked', state, ...ACCOUNT_STATE[state],
      words: state === 'out' && a?.tokenExpired ? 'login expired' : ACCOUNT_STATE[state].words,
      since: state === 'in' && a?.connectedSince ? istClock(a.connectedSince) : ''};
  });
}

const TONE_RANK = {crit: 3, act: 2, dec: 2};

/**
 * T-3410 (owner 12 Nov 2026: "remove more from the header"): the items that left the header row for its one Status
 * popover (Prices and capture, Ready, Open risk, Chrome alerts), and the button's few words: how many need a look
 * ("2 to check") with the worst tone, "All OK" when none does, "…" while the checks are read. Pure.
 */
export function statusSummary(v, {chrome = null} = {}) {
  // T-4164 (live 19 Nov 2026: 'All OK' on a phone while the PC said '1 to check' at the same minute): the count is the
  // app's own checks alone, the same number on every screen. This browser's Chrome alerts (only a desktop browser has
  // them: chromeSign) are not a count of the app: off or blocked, they are named in their own words when nothing else
  // needs a look, they still colour the button, and their line stays first in the popover.
  const system = [
    {id: 'data', tone: v.data.tone},
    {id: 'ready', tone: v.ready.state === 'ok' ? 'ok' : v.ready.tone},
    // money at the stops is red on its own line, but it is a fact, not a fault: only a risk that cannot be known needs a look
    {id: 'risk', tone: v.risk.state === 'unavailable' ? 'act' : 'ok'},
  ].filter((i) => TONE_RANK[i.tone]);
  const own = chrome && TONE_RANK[chrome.tone] ? [{id: 'chrome', tone: chrome.tone}] : [];
  const look = [...system, ...own];
  const worst = look.reduce((w, i) => (TONE_RANK[i.tone] > (TONE_RANK[w] || 0) ? i.tone : w), '');
  // while the checks are read nothing is counted yet: '…', never a count that drops a moment later
  if (v.ready.state === 'pending') return {text: '…', tone: 'info', look: []};
  const text = system.length ? `${system.length} to check` : own.length ? chrome.short || chrome.text : 'All OK';
  return {text, tone: worst || 'ok', look: look.map((i) => i.id)};
}

/** One row per index (last, change %, direction cue, age) and the panel's honest state. */
export function indicesView(status, now, phase) {
  const body = status?.indices || null;
  const staleAfterS = quoteStaleLimit(status?.context) ?? 60;
  const closed = Boolean(phase && CLOSED_PHASES.has(phase.id));
  const observed = body?.orchestrator?.observed_at || null;
  // pre-open honesty (the Dashboard's review must-fix 1): before the first tick of the day the row shows the last
  // session's close and move, labelled, never a 0.00 % "change" of today
  // (also when the session is not known and today has no move yet: a 0.00 % is not a fact about today)
  const preOpen = Boolean(phase && (phase.id === 'EARLY' || phase.id === 'PREOPEN'));
  const unknownToday = (r) => (!phase || phase.id === 'UNVERIFIED') && !num(r?.change) && !num(r?.percent_change);
  const lastSession = (r) => {
    const p = r?.last_session;
    // T-1086: also an off-market row the market-data service built from the last session (no live Kite read)
    return (preOpen || unknownToday(r) || r?.source === LAST_SESSION_SOURCE) && p && [p.close, p.change_pct].every((v) => Number.isFinite(num(v))) ? p : null;
  };
  const make = (name, last, pct, asOf, prev = null, points = null) => {
    const age = ageOf({asOf, now, staleAfterS, closed: closed || Boolean(prev)});
    const p = num(pct), pts = num(points);
    const ptsText = Number.isFinite(pts) ? `${pts > 0 ? '+' : pts < 0 ? '−' : ''}${PRICE.format(Math.abs(pts))} pts` : '';
    return {name, last: Number.isFinite(num(last)) ? PRICE.format(num(last)) : '—', lastValue: Number.isFinite(num(last)) ? num(last) : null,
      points: ptsText,
      change: Number.isFinite(p) ? `${p > 0 ? '▲' : p < 0 ? '▼' : '•'} ${p > 0 ? '+' : p < 0 ? '−' : ''}${Math.abs(p).toFixed(2)}%` : '—',
      tone: changeTone(p, 'price'), age: age.text === 'Not available' ? '—' : age.state === 'stale' ? age.text.replace('STALE ', '') : age.text,
      ageState: age.state, ageTone: age.tone, ageSeconds: age.seconds,
      ageTitle: prev ? (prev.date ? lastSessionLabel(prev.date) : 'last session') : timestampAge(asOf, now).title || '',   // T-806: the age explains a source clock ahead of ours
      // the move in points and the basis are the row's title (the Dashboard tiles showed them before T-1399); T-1755:
      // the change basis is said in words (Kite's change is against the previous session's close)
      title: [Number.isFinite(p) ? `${ptsText ? `${ptsText} ` : ''}vs previous close` : ptsText, prev ? (prev.date ? lastSessionLabel(prev.date) : 'last session') : timestampAge(asOf, now).title || ''].filter(Boolean).join(' · ')};   // T-806: a source clock ahead of ours is explained
  };
  // T-3660: every recorded index (lib/indices.js, the one list): the option indices in body.indices, the others in
  // body.other_indices (market-data); an index the feed has no price for says "not recorded", never a 0 or a dash
  const served = (key) => (Array.isArray(body?.[key]) ? body[key] : []);
  const list = everyIndex(served('indices'), served('other_indices')).map(({index, row: r}) => {
    const name = index.label;
    const prev = lastSession(r);
    const priced = r && (prev || Number.isFinite(num(r.last)));
    // T-3728 (live 19 Nov 2026: the first seconds after a page load read "Not recorded" for every index): until the index
    // read has answered nothing is known about any index, so a row says it is being read, never "not recorded"
    const row = !body ? {name, last: '—', lastValue: null, change: '', tone: 'info', age: '—', ageState: 'unavailable',
      title: `${name}: reading the price`}
      : priced ? make(name, prev ? prev.close : r.last, prev ? prev.change_pct : r.percent_change, r.timestamp || observed, prev, prev ? prev.change : r.change)
      : {name, last: NOT_RECORDED, lastValue: null, change: '', tone: 'info', age: '—', ageState: 'unavailable', notRecorded: true,
        title: `${name}: ${NOT_RECORDED} yet (no price from the index feed)`};
    return {...row, symbol: index.symbol, short: shortIndexName(index.symbol, name)};
  });
  const vix = body?.vix;
  // before the open India VIX is the previous close: never a change, never a fresh value (the Dashboard's must-fix 1)
  const vixRow = () => {
    if (!preOpen) return make(VIX, vix.current, vix.percent_change, observed, null, vix.change);
    const why = 'India VIX previous close · updates when the session opens · context only';
    return {...make(VIX, vix.current, null, observed, {date: ''}, null), title: why, ageTitle: why};
  };
  list.push({...(vix && Number.isFinite(num(vix.current)) ? vixRow()
    : {name: VIX, last: '—', change: '—', tone: 'info', age: '—', ageState: 'unavailable'}), short: shortIndexName(VIX_SYMBOL, VIX)});
  const gift = giftView(body?.gift_nifty);
  if (gift.row) list.push(gift.row);
  const age = sharedAge(list, staleAfterS);
  // one short line (it fits the rail); the full sentence and the server's reason are its title
  let state = 'live', warn = '', warnTitle = '';
  // T-3728: a first read that failed a moment ago still reads as being read until the page has waited a few seconds
  // (`startedAt`, the shell's first render): "Prices not readable yet" is for a read that stays unanswered
  const waiting = !body && Number.isFinite(status?.startedAt) && Number.isFinite(now) && now - status.startedAt < FIRST_READ_GRACE_MS;
  if (!body && status?.indicesError && !waiting) {
    state = 'unreadable';
    warn = 'Prices not readable yet';
    warnTitle = `Index prices could not be read: ${status.indicesError}`;
  } else if (!body) state = 'loading';
  else if (status?.indicesError) {
    state = 'stale';
    warn = `Prices not readable since ${istClock(status.indicesAt) || '?'}`;
    warnTitle = `Index prices could not be read since ${istClock(status.indicesAt) || '?'} (${status.indicesError}) · last values greyed`;
  } else if (closed) state = 'closed';
  else if (list.some((r) => r.ageState === 'stale')) {
    state = 'stale';
    const worst = list.filter((r) => r.ageState === 'stale').map((r) => r.age)[0];
    warn = `Prices ${worst} old: stops still watched`;
    warnTitle = `Index prices ${worst} old: stops are still checked from the trade feed`;
  }
  return {rows: list, age, state, warn, warnTitle, implied: gift.implied};
}

/**
 * T-2764 (owner 4 Nov): the strip's GIFT NIFTY row and its implied-open line, from market-data's ONE estimate riding on
 * the index poll (body.gift_nifty; no maths here: every figure and the words of the line are the server's). The row is
 * GIFT's live value (owner 5 Nov: live like the other indices, all hours it trades; else the newest recorded read), its
 * time in its title (NSE IX hours differ, so it never joins the shared price age); its change is GIFT's move since the
 * last NSE close (or Kite's change vs its previous close, when no read at that close exists). The line shows only while an open is ahead
 * (status OK), with its label (RESEARCH until proven); otherwise nothing, the reason in the row's title.
 */
export function giftView(g) {
  if (!g || typeof g !== 'object') return {row: null, implied: null};
  // owner 5 Nov: the live value (market-data's GIFT quote, refreshed with the index poll at all hours GIFT trades)
  // first; the last recorded read only when no live value is held
  const live = g.live && Number.isFinite(num(g.live.ltp)) ? g.live : null;
  const q = live ? {ltp: live.ltp, at: live.quote_time || live.read_at, tradingsymbol: live.tradingsymbol}
    : (g.last_quote || null);
  const ltp = num(q?.ltp);
  const pct = live ? num(live.change_pct) : g.status === 'OK' ? num(g.gift_change_pct) : NaN;
  const at = q?.at ? istClock(q.at) : '';
  const why = g.status === 'OK' ? '' : (g.reason || '');
  // market-data 5 Nov: the change is only ever since GIFT's price at the last NSE close (Kite's previous close is never
  // the reference; with no read at that close no change and `reference_reason` says why); outside GIFT's own hours the
  // value is CLOSED with `closed_text` ('GIFT closed until 06:30')
  const since = "change since the last NSE close (GIFT's own move, not against the NIFTY close)";
  const when = live ? (live.state === 'LIVE' ? `live ${at} IST`
    : live.state === 'CLOSED' && live.closed_text ? `${live.closed_text} · last trade ${at} IST` : `last trade ${at} IST`)
    : `recorded ${at} IST`;
  const row = Number.isFinite(ltp) ? {
    name: 'GIFT NIFTY', short: shortIndexName('GIFTNIFTY', 'GIFT NIFTY'), last: PRICE.format(ltp), lastValue: ltp,
    change: Number.isFinite(pct) ? `${pct > 0 ? '▲' : pct < 0 ? '▼' : '•'} ${pct > 0 ? '+' : pct < 0 ? '−' : ''}${Math.abs(pct).toFixed(2)}%` : '—',
    tone: changeTone(pct, 'price'), age: '', ageState: 'gift', marked: false,
    title: [`GIFT NIFTY ${q.tradingsymbol || ''} (NSE IX)`.trim(), at ? when : '',
      Number.isFinite(pct) ? since : (live?.reference_reason || ''), why].filter(Boolean).join(' · '),
  } : null;
  // UI refinement X15 (review of 16 Nov 2026: the strip's tail read "close  open ~+0.1% research"): one plain sentence,
  // labelled an estimate; the full line stays the tooltip
  const gap = num(g.implied_gap_pct);
  const implied = openWords(g) ? {text: `GIFT Nifty points to a ${signedNumber(gap, 1, ' %')} open`, label: 'estimate',
    title: [g.line, g.advisory].filter(Boolean).join(' · ')} : null;
  return {row, implied};
}

/** UI refinement X14: the index rows a phone keeps in its one-line strip: the first two (Nifty, Bank Nifty) and VIX. */
export function phoneIndexRows(rows) {
  const list = rows || [];
  const keep = new Set(list.slice(0, 2).map((r) => r.name));
  const vix = list.find((r) => /vix/i.test(`${r.short || ''} ${r.name || ''}`));
  if (vix) keep.add(vix.name);
  return keep;
}

/**
 * Owner 5 Nov 2026 02:00 (live: the strip and Trades showed the whole estimate sentence): the few words of market-data's
 * implied NIFTY open, "open ~+0.4%"; the full `line` (basis, range, score)
 * is the tooltip. ONE reader: the market strip and the Trades expected-open total both call it. null = no estimate.
 */
export function openWords(g) {
  const gap = num(g?.implied_gap_pct);
  if (!g || g.status !== 'OK' || !Number.isFinite(gap)) return null;
  return `open ~${signedNumber(gap, 1, '%')}`;
}

/**
 * T-2580: ONE data age for the whole index row (a per-index age cell made the row 1,152 px; it scrolled at 1920). Each
 * index keeps its own age in its title (hover). The shared age is the oldest of the indices that agree; an index whose
 * age is stale (lib/ui-core/age.js ageOf, the one freshness rule) AND more than the stale limit older than the newest is
 * `marked`: it shows its own age, amber, so one lagging index is never hidden behind the others' fresh age.
 */
export function sharedAge(rows, staleAfterS) {
  const timed = rows.filter((r) => Number.isFinite(r.ageSeconds));
  const newest = timed.length ? Math.min(...timed.map((r) => r.ageSeconds)) : null;
  const limit = Number.isFinite(staleAfterS) && staleAfterS > 0 ? staleAfterS : Infinity;
  for (const r of rows) {
    r.marked = Boolean(r.ageState === 'stale' && newest !== null && r.ageSeconds - newest > limit);
    // a closed row's title already says "last session"; a timed one gains its own age
    if (r.ageState === 'fresh' || r.ageState === 'stale') r.title = [r.title, `price age ${r.age}`].filter(Boolean).join(' · ');
  }
  const agree = timed.filter((r) => !r.marked);
  const base = agree.reduce((a, r) => (!a || r.ageSeconds > a.ageSeconds ? r : a), null);
  const each = rows.filter((r) => r.age && r.age !== '—').map((r) => `${r.name} ${r.age}`).join(' · ');
  if (!base) return {text: '—', state: 'unavailable', tone: 'info', title: 'Index price age not known'};
  return {text: base.age, state: base.ageState, tone: base.ageTone,
    title: `Index prices ${base.ageState === 'closed' ? 'at the close' : `${base.age} old`} · each index: ${each}`};
}


/**
 * T-3185: the words each header chip keeps where the header's one row has no room for its full words (the full words stay
 * its title): the time left in session, else the phase; the Kite accounts' marks without the time. T-3410: Data, Ready and
 * Open risk left the row for the Status popover, so they have no short words. Pure.
 */
export function chipShortWords({session, kite}) {
  const left = /· (.+ left)$/.exec(String(session?.text || ''));
  return {
    phase: left ? left[1] : String(session?.text || '').split(' · ')[0],
    kite: kite?.short || kite?.text || '',
  };
}

/** The whole strip in one pure call; `kiteAccounts` = the Kite account list (null: not read). */
export function marketPanelView(status, now, risk, kiteAccounts = null) {
  const session = sessionView(status, now);
  const phase = session.phase || null;
  const view = {session, kite: kiteChip(status, now, phase, kiteAccounts),
    data: dataFreshness({lean: status?.operations || null, pending: Boolean(status?.operationsPending), failed: Boolean(status?.operationsError), at: status?.at, now}),
    ready: headerReadiness(status?.operations || null, {pending: Boolean(status?.operationsPending), failed: Boolean(status?.operationsError)}),
    risk: openRiskTotal(risk?.data ?? null, risk || {}), indices: indicesView(status, now, phase)};
  return {...view, short: chipShortWords(view)};
}
