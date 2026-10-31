// T-1399 (T-1394 section 2.1); T-2507 (design 8.1 / 8.2): the header strip model. Pure: everything comes from the
// shell's one status hook (lib/use-shell-status.js: session mode, Kite booleans, WS stream, the lean board view, the ONE
// /api/market/indices poll) and the shared risk-day read (/api/orchestrator/risk-day open_risk + its open legs; no maths
// here). The strip, in this order: Session "In session · 3 h 19 m left" (+ the holiday or special-session line) · Kite
// "Kite OK until 06:00" · Data "Prices 2 s · capture OK" (lib/data-freshness.js; the status read age is its tooltip) ·
// Ready (lib/readiness.js headerReadiness) · Open risk "3 open · ₹16,394 at stops" · Alerts (alerts-global/alert-count.js)
// · the index rows. Unit-tested in tests/t1399-market-panel.test.js and tests/t2507-header-strip.test.js. Open risk only,
// never a P&L figure (owner 22 Oct).
import {ageOf, quoteStaleLimit} from '../../lib/ui-core/age.js';
import {ageText, istClock, timestampAge} from '../../lib/ist-format';
import {kpiMoney} from '../../lib/ui-core/money.js';
import {changeTone} from '../../lib/ui-core/kpi-state.js';
import {countdown, phaseShort} from './model';
import {shellPhase} from '../../lib/session-phase.js';
import {KITE_TOKEN, kiteState} from '../../lib/kite-state.js';
import {dayLabel, hmText, specialSession} from '../../lib/market-calendar.js';
import {dataFreshness} from '../../lib/data-freshness.js';
import {headerReadiness} from '../../lib/readiness.js';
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
 * The Kite chip: "Kite OK until 06:00" (a Kite login ends at 06:00 IST the next day, lib/kite-state.js), "Kite logged
 * out", "Kite not verified", "dev PC: no Kite". The quote age is the Data chip's, not this one's.
 */
export function kiteChip(status, now, phase) {
  const k = kiteState({kite: status?.kite, machine: status?.machine?.role ?? null, now});
  const since = k.since ? istClock(k.since) : '';
  if (k.state === 'dev') return {text: 'dev PC: no Kite', full: 'Development PC: Kite is never logged in here (one login per key would log the live PC out)', tone: 'info'};
  if (k.state === 'checking') return {text: 'Kite …', full: 'Reading the Kite status', tone: 'info'};
  if (k.state === 'unreadable') return {text: 'Kite not known', full: 'The Kite status could not be read', tone: 'act'};
  if (k.state === 'connected') {
    return {text: `Kite OK until ${KITE_TOKEN.expiresAt}`, full: `Logged in${since ? ` at ${since}` : ''}; good until ${k.validUntil} (Kite ends every login then)`, tone: 'ok'};
  }
  if (k.state === 'unverified') return {text: 'Kite not verified', full: 'Kite could not be reached to check the login; this is not the same as logged out', tone: 'act'};
  const live = phase && !['CLOSED', 'HOLIDAY', 'UNVERIFIED'].includes(phase.id);
  return {text: 'Kite logged out', full: k.state === 'expired' ? `The Kite login ended (${KITE_TOKEN.expiresAt}) or was ended: log in on the live PC` : 'Not logged in to Kite: log in on the live PC',
    tone: live ? 'crit' : 'act', loggedOut: true};
}

/** "3 open · ₹16,394 at stops" from /risk-day (never a P&L figure); a click opens Trades sorted by risk (design 8.1). */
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
    return {text: `${legs} open · risk not known`, title: `${noStop.name || 'a leg'} has no stop, so the loss if every stop fills is not known`,
      tone: 'act', state: 'unavailable', open: legs};
  }
  if (!Number.isFinite(risk)) {
    const why = riskDay.unavailable?.open_risk || riskDay.unavailable?.used || 'the server could not compute it';
    return {text: `${legs ?? '?'} open · risk not known`, title: why, tone: 'act', state: 'unavailable', open: legs};
  }
  return {text: `${legs ?? '?'} open · ${kpiMoney(risk)} at stops`, open: legs, risk, tone: risk > 0 ? 'crit' : 'info', state: 'ok',
    title: 'If every open stop fills, from your entry, charges and slippage included. Open risk only, never P&L. Click: Trades, riskiest first'};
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
    warn = `Prices not readable since ${istClock(status.indicesAt) || '?'}`;
    warnTitle = `Index prices not readable since ${istClock(status.indicesAt) || '?'} (${status.indicesError}): the last values are shown greyed`;
  } else if (closed) state = 'closed';
  else if (list.some((r) => r.ageState === 'stale')) {
    state = 'stale';
    const worst = list.filter((r) => r.ageState === 'stale').map((r) => r.age)[0];
    warn = `Prices ${worst} old: stops still watched`;
    warnTitle = `Index prices ${worst} old: stops are still checked from the trade feed`;
  }
  return {rows: list, state, warn, warnTitle};
}


/** Where the Open risk chip goes: Trades with the riskiest open trade first (URL contract of design 8.1). */
export const OPEN_RISK_HREF = '/personal-trades?sort=risk';

/** The whole strip in one pure call. */
export function marketPanelView(status, now, risk) {
  const session = sessionView(status, now);
  const phase = session.phase || null;
  const ws = wsView(status?.stream);
  const closed = Boolean(phase && CLOSED_PHASES.has(phase.id));
  return {session, kite: kiteChip(status, now, phase), ws,
    data: dataFreshness({status, now, closed, wsDown: ws.tone === 'critical', staleSeconds: quoteStaleLimit(status?.context)}),
    ready: headerReadiness(status?.operations || null, {pending: Boolean(status?.operationsPending), failed: Boolean(status?.operationsError)}),
    risk: openRiskView(risk?.data ?? null, risk || {}), indices: indicesView(status, now, phase)};
}
