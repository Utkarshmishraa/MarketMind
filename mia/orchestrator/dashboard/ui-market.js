// T-1399 (T-1394 section 2.1): the stand-alone Desk's Market & status panel, the vanilla twin of the web shell's
// mia/web/components/shell/MarketPanel.jsx. The pure parts (open risk, the index rows and the panel's honest state,
// the session line) are ported from mia/web/components/shell/market-panel.js with IDENTICAL texts and the same
// data-testid / data-chip / data-index / data-state attributes, on the same shared core (/ui-core: ageOf, kpiMoney,
// changeTone). The web reads its status from the shell hook; the Desk passes its own poller's answers in `input`
// (see marketPanelView). Open risk only, never a P&L figure (owner 22 Oct). Inside the web app the Desk never renders it
// (the shell's panel is the one place). Plain browser ES module; also on window.MMUI. Styles: desk-v2.css "ui-mkt".
import {ageOf} from '/ui-core/age.js';
import {kpiMoney} from '/ui-core/money.js';
import {changeTone} from '/ui-core/kpi-state.js';
import {h} from '/ui-drawer.js';

// market-panel.js PANEL_INDICES: the indices /api/market/indices serves, in panel order (no SENSEX: owner, 22 Oct)
export const PANEL_INDICES = Object.freeze([
  ['NIFTY', 'NIFTY 50'], ['BANKNIFTY', 'BANK NIFTY'], ['FINNIFTY', 'FIN NIFTY'], ['MIDCPNIFTY', 'MIDCAP'],
]);
const VIX = 'India VIX';
const PRICE = new Intl.NumberFormat('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
const num = (v) => (v === null || v === undefined || v === '' ? NaN : Number(v));

// lib/ist-format.js ageLabel (the same rule as desk-format.js ageLabel): "45 s", "2 min", "1 h 57 min", a date after 24 h
export function ageText(seconds, now = Date.now()) {
  if (!Number.isFinite(seconds)) return 'age unknown';
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.round(s / 60)} min`;
  if (s >= 86400) { try { return new Date(now - s * 1000).toLocaleDateString('en-IN', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short'}); } catch { return `${Math.floor(s / 86400)} d`; } }
  let hours = Math.floor(s / 3600), minutes = Math.round((s % 3600) / 60);
  if (minutes === 60) { hours += 1; minutes = 0; }
  return minutes ? `${hours} h ${minutes} min` : `${hours} h`;
}

const hhmm = (ms) => {
  if (!Number.isFinite(ms)) return '?';
  try { return new Date(ms).toLocaleTimeString('en-GB', {timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit'}); } catch { return '?'; }
};

/** market-panel.js sessionView, from a phase the caller already decided: {head: 'IN SESSION', tone, id, title, countdown}. */
export function sessionView(session) {
  if (!session) return {text: 'Session …', tone: 'info', id: 'LOADING', title: 'Reading the exchange calendar'};
  const cd = session.countdown || null;
  const tail = !cd || !Number.isFinite(cd.seconds) ? '' : cd.kind === 'opens' ? ` · opens in ${ageText(cd.seconds)}` : ` · ${ageText(cd.seconds)} left`;
  return {text: `${session.head}${tail}`, tone: session.tone || 'info', id: session.id || 'UNKNOWN', title: session.title || session.head};
}

/** market-panel.js openRiskView: "Open 3 · risk ₹16,394 at stops" from /risk-day (never a P&L figure). */
export function openRiskView(riskDay, {loading = false, error = ''} = {}) {
  if (loading && !riskDay) return {text: 'Open risk …', tone: 'info', state: 'loading'};
  if (!riskDay || typeof riskDay !== 'object') return {text: 'Open risk not known', title: error || 'risk-day unreadable', tone: 'act', state: 'unavailable'};
  const legs = Array.isArray(riskDay.legs) ? riskDay.legs.length : null;
  const risk = num(riskDay.open_risk);
  if (legs === 0) return {text: 'No open trades', tone: 'info', state: 'none', open: 0};
  if (!Number.isFinite(risk)) {
    const why = riskDay.unavailable?.open_risk || riskDay.unavailable?.used || 'the server could not compute it';
    return {text: `Open ${legs ?? '?'} · risk not known`, title: why, tone: 'act', state: 'unavailable', open: legs};
  }
  return {text: `Open ${legs ?? '?'} · risk ${kpiMoney(risk)} at stops`, open: legs, risk, tone: risk > 0 ? 'crit' : 'info', state: 'ok',
    title: 'If every open stop fills, from your entry, charges and slippage included. Open risk only, never P&L. Click: Trades'};
}

/**
 * market-panel.js indicesView: one row per index (last, change %, direction cue, age) and the panel's honest state.
 * input: {indices: /api/market/indices body | null, indicesError, indicesAt (ms of the last good answer), staleSeconds, closed}
 */
export function indicesView(input, now) {
  const body = input?.indices || null;
  const staleAfterS = Number(input?.staleSeconds) > 0 ? Number(input.staleSeconds) : 60;
  const closed = Boolean(input?.closed);
  const rows = Array.isArray(body?.indices) ? body.indices : [];
  const bySymbol = new Map(rows.map((r) => [String(r?.symbol || '').toUpperCase(), r]));
  const observed = body?.orchestrator?.observed_at || null;
  const make = (name, last, pct, asOf) => {
    const age = ageOf({asOf, now, staleAfterS, closed});
    const p = num(pct);
    return {name, last: Number.isFinite(num(last)) ? PRICE.format(num(last)) : '—',
      change: Number.isFinite(p) ? `${p > 0 ? '▲' : p < 0 ? '▼' : '•'} ${p > 0 ? '+' : p < 0 ? '−' : ''}${Math.abs(p).toFixed(2)}%` : '—',
      tone: changeTone(p, 'price'), age: age.text === 'Not available' ? '—' : age.state === 'stale' ? age.text.replace('STALE ', '') : age.text,
      ageState: age.state, ageTone: age.tone};
  };
  const missing = (name) => ({name, last: '—', change: '—', tone: 'info', age: '—', ageState: 'unavailable'});
  const list = PANEL_INDICES.map(([sym, name]) => {
    const r = bySymbol.get(sym);
    return r ? make(name, r.last, r.percent_change, r.timestamp || observed) : missing(name);
  });
  const vix = body?.vix;
  list.push(vix && Number.isFinite(num(vix.current)) ? make(VIX, vix.current, vix.percent_change, observed) : missing(VIX));
  let state = 'live', warn = '';
  if (!body && input?.indicesError) {
    state = 'unreadable';
    warn = `Index prices not readable: ${input.indicesError}`;
  } else if (!body) state = 'loading';
  else if (input?.indicesError) {
    state = 'stale';
    warn = `Index prices not readable since ${hhmm(input.indicesAt)}: the last values are shown greyed`;
  } else if (closed) state = 'closed';
  else if (list.some((r) => r.ageState === 'stale')) {
    state = 'stale';
    const worst = list.filter((r) => r.ageState === 'stale').map((r) => r.age)[0];
    warn = `Index prices ${worst} old: stops are still checked from the trade feed`;
  }
  return {rows: list, state, warn};
}

const word = (x, fallback) => ({text: x?.text || fallback, full: x?.full || x?.text || fallback, tone: x?.tone || 'info', loggedOut: Boolean(x?.loggedOut)});

/**
 * The whole panel in one pure call. input = {session: {head, tone, id, title, countdown}, mode: {text, full, tone},
 * kite: {text ('Kite OK' / 'Kite STALE' / 'Kite logged out' ...), full, tone, loggedOut}, data: {text ('Data 2 s'), full,
 * tone}, indices, indicesError, indicesAt, staleSeconds, closed, riskDay, riskLoading, riskError}. The words of mode /
 * Kite / data are the web statusView's (market-panel.js); the Desk's adapter (P1) maps its own reads onto them.
 */
export function marketPanelView(input, now) {
  return {
    session: sessionView(input?.session || null),
    status: {mode: word(input?.mode, 'mode …'), kite: word(input?.kite, 'Kite …'), data: word(input?.data, 'Data …')},
    risk: openRiskView(input?.riskDay ?? null, {loading: Boolean(input?.riskLoading), error: input?.riskError || ''}),
    indices: indicesView(input, now),
  };
}

/** Render (or re-render) the panel into `el` (it becomes the section). tradesHref: where the open-risk line links. */
export function renderMarketPanel(el, input, {now = Date.now(), tradesHref = null} = {}) {
  const v = marketPanelView(input, now);
  el.className = 'ui-mkt';
  el.setAttribute('data-testid', 'market-panel');
  el.setAttribute('data-state', v.indices.state);
  el.setAttribute('aria-label', 'Market and status');
  const open = el.dataset.why === 'open';
  const why = h('button', {type: 'button', class: 'ui-q ui-mkt-why', 'data-control': 'status-why', 'aria-expanded': String(open), 'aria-controls': 'market-why',
    'aria-label': 'What these mean (mode, Kite, data, stream, system)', onClick: () => { el.dataset.why = open ? '' : 'open'; renderMarketPanel(el, input, {now, tradesHref}); }}, '?');
  const risk = h(tradesHref ? 'a' : 'span', {class: 'ui-mkt-risk', 'data-testid': 'open-risk', 'data-state': v.risk.state, 'data-tone': v.risk.tone,
    title: v.risk.title || v.risk.text, href: tradesHref || undefined, target: tradesHref ? '_top' : undefined}, v.risk.text);
  el.replaceChildren(
    h('div', {class: 'ui-mkt-head'}, h('span', {class: 'ui-chip', 'data-tone': v.session.tone, 'data-chip': 'phase', 'data-phase': v.session.id, title: v.session.title}, v.session.text)),
    h('div', {class: 'ui-mkt-status', 'data-testid': 'market-status'},
      h('span', {class: 'ui-mkt-mode', 'data-chip': 'mode', title: v.status.mode.full}, v.status.mode.text),
      h('span', {class: 'ui-mkt-kite ui-tone', 'data-chip': 'kite', 'data-tone': v.status.kite.tone, title: v.status.kite.full}, v.status.kite.text),
      h('span', {class: 'ui-mkt-data ui-tone', 'data-chip': 'data', 'data-tone': v.status.data.tone, title: v.status.data.full}, v.status.data.text),
      why),
    risk,
    h('table', {class: 'ui-mkt-table', 'data-testid': 'market-indices', 'aria-label': 'Index prices'},
      h('colgroup', {}, h('col', {class: 'ui-mkt-cname'}), h('col', {class: 'ui-mkt-clast'}), h('col', {class: 'ui-mkt-cchg'}), h('col', {class: 'ui-mkt-cage'})),
      h('tbody', {}, v.indices.rows.map((r) => h('tr', {'data-index': r.name, 'data-age-state': r.ageState},
        h('th', {scope: 'row'}, r.name), h('td', {class: 'ui-mkt-num'}, r.last),
        h('td', {class: 'ui-mkt-num ui-tone', 'data-tone': r.tone}, r.change), h('td', {class: 'ui-mkt-age', 'data-age-tone': r.ageTone}, r.age))))),
    v.indices.warn ? h('p', {class: 'ui-mkt-warn', role: 'status', 'data-testid': 'market-warn'}, v.indices.warn) : null,
    v.status.kite.loggedOut ? h('p', {class: 'ui-mkt-warn', 'data-tone': 'crit', role: 'status', 'data-testid': 'kite-warn'},
      'Kite logged out: prices stop updating. Log in on System › Kite.') : null,
    open ? h('div', {id: 'market-why', class: 'ui-mkt-whytext', role: 'note', 'data-testid': 'market-why'},
      h('p', {}, h('b', {}, 'Mode.'), ` ${v.status.mode.full}.`), h('p', {}, h('b', {}, 'Kite.'), ` ${v.status.kite.full}.`),
      h('p', {}, h('b', {}, 'Data.'), ` ${v.status.data.full}`)) : null);
  return v;
}

if (typeof window !== 'undefined') window.MMUI = Object.assign(window.MMUI || {}, {renderMarketPanel, marketPanelView, openRiskView, indicesView});
