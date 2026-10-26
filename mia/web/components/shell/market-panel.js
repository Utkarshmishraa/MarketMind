// T-1399 (T-1394 section 2.1): the Market & status panel model. Pure: everything comes from the shell's one status hook
// (lib/use-shell-status.js: session mode, Kite booleans, WS stream, mode, the ONE /api/market/indices poll)
// and the shared risk-day read (/api/orchestrator/risk-day open_risk + its open legs; no maths here). Unit-tested in
// tests/t1399-market-panel.test.js. Open risk only, never a P&L figure (owner 22 Oct).
import {ageOf, durationText, quoteStaleLimit} from '../../lib/ui-core/age.js';
import {ageText, timestampAge} from '../../lib/ist-format';
import {kpiMoney} from '../../lib/ui-core/money.js';
import {changeTone} from '../../lib/ui-core/kpi-state.js';
import {countdown, kiteView, phaseShort, readinessModeView, shellPhase} from './model';
import {wsView} from './ws-view';
import {LAST_SESSION_SOURCE, lastSessionLabel} from '../../lib/last-session';

// The indices the endpoint serves (read 22 Oct), in panel order, with their plain names. SENSEX is not served (owner:
// "no SENSEX for now").
export const PANEL_INDICES = Object.freeze([
  ['NIFTY', 'NIFTY 50'], ['BANKNIFTY', 'BANK NIFTY'], ['FINNIFTY', 'FIN NIFTY'], ['MIDCPNIFTY', 'MIDCAP'],
]);
const VIX = 'India VIX';
const PRICE = new Intl.NumberFormat('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
const num = (v) => (v === null || v === undefined || v === '' ? NaN : Number(v));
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
  return {text: `${head}${tail}`, tone, id: phase.id, title: `${phase.label}${cd ? ` · ${cd.text}` : ''}`, phase};
}

/** The longest Kite word the narrow Kite slot holds ("Kite STALE"); longer words widen it (T-1643). */
export const KITE_SHORT_MAX = 10;

/** "SHADOW · Kite OK · Data 2 s" with the full words of each part (the "?" details) */
export function statusView(status, now, phase) {
  const ctx = status?.context || null;
  const mode = readinessModeView(status?.today);   // T-1283: one source of the mode on every page
  const kite = kiteView({kite: status?.kite, machine: status?.machine?.role ?? null, phase, stamps: status?.stamps, staleSeconds: quoteStaleLimit(ctx), now});
  const ws = wsView(status?.stream);
  const kiteWord = kite.kind === 'dev' ? 'dev PC: no Kite' : kite.kind === 'checking' ? 'Kite …' : kite.kind === 'unknown' ? 'Kite —'
    : status?.kite?.connected ? (kite.kind === 'stale' ? 'Kite STALE' : 'Kite OK')
      : kite.kind === 'expired' || kite.kind === 'none' ? 'Kite logged out' : 'Kite unverified';
  const kiteTone = status?.kite?.connected && kite.kind !== 'stale' ? 'ok' : kite.kind === 'dev' || kite.kind === 'checking' ? 'info'
    : kite.kind === 'expired' || kite.kind === 'none' ? 'crit' : 'act';
  // "Data 2 s": the age of the shell's last good status read; WS folds into it (its detail is behind "?")
  const dataAge = Number.isFinite(status?.at) && Number.isFinite(now) ? Math.max(0, Math.round((now - status.at) / 1000)) : null;
  const wsDown = ws.tone === 'critical';
  // T-1624 (live: "Data: st…"): the data slot is about 60 px at 1366 (the rail's fixed slots), so its word fits it whole:
  // a stopped Kite stream "No feed"; the full words are the tooltip and "?"
  // T-1643 ("Data 12 min" cut): the Kite slot is wide only while its word is long (logged out, unverified, dev PC), so
  // the data slot has room for "Data 59 min"; the age is coarse ("Data 2 h", never "Data 2 h 15 min"). While the Kite
  // word is long the data slot is the narrow one again and an age of a minute or more reads "Data old" (the age is its
  // tooltip). Widths: Shell.module.css slotKite; check: tests/e2e/t1643-narrow-squeeze.spec.ts
  const kiteLong = kiteWord.length > KITE_SHORT_MAX;
  const dataWord = wsDown ? 'No feed' : dataAge === null ? 'Data …'
    : kiteLong && dataAge >= 60 ? 'Data old' : `Data ${durationText(dataAge)}`;
  const dataTone = wsDown || (kiteLong && dataAge >= 60) ? 'act' : 'info';
  const dataAgeWords = dataAge === null ? null : `last status read ${durationText(dataAge)} ago`;
  return {
    // a mode the server did not report reads "Mode —" here (the full words are its title); a reported mode is shown as is
    mode: {text: mode.mode ? (mode.short || mode.mode) : /…/.test(mode.text) ? 'Mode …' : 'Mode —', full: mode.text,
      tone: mode.tone === 'action' || (!mode.mode && !/…/.test(mode.text)) ? 'act' : 'info'},
    kite: {text: kiteWord, full: kite.title || kite.text, tone: kiteTone, loggedOut: kite.kind === 'expired' || kite.kind === 'none', long: kiteLong},
    data: {text: dataWord, full: [ws.title, dataWord === 'Data old' ? dataAgeWords : null].filter(Boolean).join(' · '), tone: dataTone},
    ws,
  };
}

/** "Open 3 · risk ₹16,394 at stops" from /risk-day (never a P&L figure). */
export function openRiskView(riskDay, {loading = false, error = ''} = {}) {
  if (loading && !riskDay) return {text: 'Open risk …', tone: 'info', state: 'loading'};
  // T-1981: the front door refused the owner's risk read (not the owner): private, not a fault
  if (!riskDay && /private to the account owner/i.test(String(error?.message ?? error ?? ''))) return {text: 'Trades private', title: String(error?.message ?? error), tone: 'info', state: 'private'};
  if (!riskDay || typeof riskDay !== 'object') return {text: 'Open risk not known', title: error || 'risk-day unreadable', tone: 'act', state: 'unavailable'};
  const legs = Array.isArray(riskDay.legs) ? riskDay.legs.length : null;
  const risk = num(riskDay.open_risk);
  if (legs === 0) return {text: 'No open trades', tone: 'info', state: 'none', open: 0};
  // a leg without a stop has no loss-at-stop: the total is not known, whatever the server summed (Dashboard T-885 rule)
  const noStop = (riskDay.legs || []).find((l) => l && 'current_stop' in l && !Number.isFinite(num(l.current_stop)));
  if (noStop) {
    return {text: `Open ${legs} · risk not known`, title: `${noStop.name || 'a leg'} has no stop, so the loss if every stop fills is not known`,
      tone: 'act', state: 'unavailable', open: legs};
  }
  if (!Number.isFinite(risk)) {
    const why = riskDay.unavailable?.open_risk || riskDay.unavailable?.used || 'the server could not compute it';
    return {text: `Open ${legs ?? '?'} · risk not known`, title: why, tone: 'act', state: 'unavailable', open: legs};
  }
  return {text: `Open ${legs ?? '?'} · risk ${kpiMoney(risk)} at stops`, open: legs, risk, tone: risk > 0 ? 'crit' : 'info', state: 'ok',
    title: 'If every open stop fills, from your entry, charges and slippage included. Open risk only, never P&L. Click: Trades'};
}

/** One row per index (last, change %, direction cue, age) and the panel's honest state. */
export function indicesView(status, now, phase) {
  const body = status?.indices || null;
  const staleAfterS = quoteStaleLimit(status?.context) ?? 60;
  const closed = Boolean(phase && CLOSED_PHASES.has(phase.id));
  const rows = Array.isArray(body?.indices) ? body.indices : [];
  const bySymbol = new Map(rows.map((r) => [String(r?.symbol || '').toUpperCase(), r]));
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
      ageState: age.state, ageTone: age.tone,
      ageTitle: prev ? (prev.date ? lastSessionLabel(prev.date) : 'last session') : timestampAge(asOf, now).title || '',   // T-806: the age explains a source clock ahead of ours
      // the move in points and the basis are the row's title (the Dashboard tiles showed them before T-1399); T-1755:
      // the change basis is said in words (Kite's change is against the previous session's close)
      title: [Number.isFinite(p) ? `${ptsText ? `${ptsText} ` : ''}vs previous close` : ptsText, prev ? (prev.date ? lastSessionLabel(prev.date) : 'last session') : timestampAge(asOf, now).title || ''].filter(Boolean).join(' · ')};   // T-806: a source clock ahead of ours is explained
  };
  const list = PANEL_INDICES.map(([sym, name]) => {
    const r = bySymbol.get(sym);
    const prev = lastSession(r);
    return r ? make(name, prev ? prev.close : r.last, prev ? prev.change_pct : r.percent_change, r.timestamp || observed, prev, prev ? prev.change : r.change) : {name, last: '—', change: '—', tone: 'info', age: '—', ageState: 'unavailable'};
  });
  const vix = body?.vix;
  // before the open India VIX is the previous close: never a change, never a fresh value (the Dashboard's must-fix 1)
  const vixRow = () => {
    if (!preOpen) return make(VIX, vix.current, vix.percent_change, observed, null, vix.change);
    const why = 'India VIX previous close · updates when the session opens · context only';
    return {...make(VIX, vix.current, null, observed, {date: ''}, null), title: why, ageTitle: why};
  };
  list.push(vix && Number.isFinite(num(vix.current)) ? vixRow()
    : {name: VIX, last: '—', change: '—', tone: 'info', age: '—', ageState: 'unavailable'});
  // one short line (it fits the rail); the full sentence and the server's reason are its title
  let state = 'live', warn = '', warnTitle = '';
  if (!body && status?.indicesError) {
    state = 'unreadable';
    warn = 'Prices not readable yet';
    warnTitle = `Index prices not readable: ${status.indicesError}`;
  } else if (!body) state = 'loading';
  else if (status?.indicesError) {
    state = 'stale';
    warn = `Prices not readable since ${hhmm(status.indicesAt)}`;
    warnTitle = `Index prices not readable since ${hhmm(status.indicesAt)} (${status.indicesError}): the last values are shown greyed`;
  } else if (closed) state = 'closed';
  else if (list.some((r) => r.ageState === 'stale')) {
    state = 'stale';
    const worst = list.filter((r) => r.ageState === 'stale').map((r) => r.age)[0];
    warn = `Prices ${worst} old: stops still watched`;
    warnTitle = `Index prices ${worst} old: stops are still checked from the trade feed`;
  }
  return {rows: list, state, warn, warnTitle};
}

const hhmm = (ms) => {
  if (!Number.isFinite(ms)) return '?';
  try { return new Date(ms).toLocaleTimeString('en-GB', {timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit'}); } catch { return '?'; }
};

/** The whole panel in one pure call. */
export function marketPanelView(status, now, risk) {
  const session = sessionView(status, now);
  const st = statusView(status, now, session.phase || null);
  return {session, status: st, risk: openRiskView(risk?.data ?? null, risk || {}), indices: indicesView(status, now, session.phase || null)};
}
