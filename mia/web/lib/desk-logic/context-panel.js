"use strict";
// Market context (R-089 / T-314): the Insight analytics condensed beside the chart dock and in idea evidence (the old
// layout's index strip was removed with it, 21 Oct). INFORMATION ONLY: no decision, no alert, no approval, never an order.
// Reads one same-origin Orchestrator endpoint (/api/orchestrator/market-context); every number carries its source and
// age; when the endpoint is missing, answers anything but a usable payload, or the underlying has no options, the block
// is simply absent (no error banner, nothing invented). Server text is written with textContent only; nothing is stored
// in the browser.
(() => {
  const ENDPOINT = '/api/orchestrator/market-context';
  const POLL_MS = 30000;
  const real = v => typeof v === 'number' && Number.isFinite(v);
  const fmt = (v, d = 2) => real(v) ? v.toLocaleString('en-IN', {maximumFractionDigits: d}) : '—';
  const signed = (v, d = 2) => real(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toLocaleString('en-IN', {maximumFractionDigits: d})}` : '—';
  const words = s => String(s || '').toLowerCase().replaceAll('_', ' ');
  const BIAS_TONE = {BULLISH: 'up', BEARISH: 'down'};
  const F = require('./desk-format.js');
  // T-1144 (owner 20 Oct): the old :4173 Insight UI is retired; every visitor (this PC or the tailnet) opens the app's
  // own Market insights page, same origin.
  const insightLink = () => ({href: '/market-insight', text: 'Open Market insights ↗'});
  const urlFor = spec => {
    const q = new URLSearchParams({symbol: spec.symbol});
    if (spec.side) { q.set('side', spec.side); q.set('action', spec.action === 'SELL' ? 'SELL' : 'BUY'); if (real(spec.strike)) q.set('strike', String(spec.strike)); }
    return `${ENDPOINT}?${q}`;
  };

  function whenText(iso) {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return 'time unknown';
    const dateKey = F.istDay(d), todayKey = F.todayIst();
    const days = Math.round((Date.parse(`${todayKey}T00:00:00Z`) - Date.parse(`${dateKey}T00:00:00Z`)) / 86400000);
    const time = F.hhmm(d);
    return days <= 0 ? `${time} today` : days === 1 ? `${time} yesterday` : F.stampAt(d);
  }
  const ageText = s => !real(s) ? '' : `${F.ageLabel(s)}${s < 86400 ? ' ago' : ''}`;

  function chipTexts(d) {
    const out = {};
    if (real(d.spot)) out.spot = [`${d.symbol} ${fmt(d.spot)}${real(d.spot_change_pct) ? ` ${signed(d.spot_change_pct)}%` : ''}`, real(d.spot_change_pct) ? (d.spot_change_pct > 0 ? 'up' : d.spot_change_pct < 0 ? 'down' : '') : '',
      `Spot from Insight${real(d.previous_close) ? `; change against the previous close ${fmt(d.previous_close)}` : ''}`];
    if (d.pcr) out.pcr = [`PCR ${d.pcr.value.toFixed(2)} ${words(d.pcr.band)}${d.pcr.bias !== 'NEUTRAL' ? ` · ${words(d.pcr.bias)}` : ''}`, BIAS_TONE[d.pcr.bias] || '',
      `Put/call ratio on open interest. At or above ${d.pcr.bullish_above}: put-heavy, bullish bias. At or below ${d.pcr.bearish_below}: call-heavy, bearish bias. One band with Market Insight (config/insight_signals.yaml votes, UNCALIBRATED).${real(d.pcr_atm5) ? ` Near the money (ATM ±5): ${d.pcr_atm5.toFixed(2)}.` : ''}`];
    const wallText = (w, name) => w && [`${name === 'Support' ? 'Sup' : 'Res'} ${fmt(w.strike, 0)}${real(w.distance_pct) ? ` ${signed(w.distance_pct)}%` : ''}${real(w.distance_atr) ? ` ${signed(w.distance_atr, 1)}ATR` : ''}`, '',
      `${name === 'Support' ? 'Strike with the most put open interest' : 'Strike with the most call open interest'}${real(w.oi) ? ` (${fmt(w.oi, 0)} contracts)` : ''}. Distance is from spot${real(d.atr) ? `; ATR is the engine's ${d.atr_timeframe} ATR(14) = ${fmt(d.atr)}` : '; ATR distance is skipped (engine ATR unavailable)'}.`];
    const sup = wallText(d.walls?.support, 'Support'), res = wallText(d.walls?.resistance, 'Resistance');
    if (sup) out.support = sup;
    if (res) out.resistance = res;
    if (d.max_pain) out.maxpain = [`Max pain ${fmt(d.max_pain.strike, 0)}${real(d.max_pain.distance_pct) ? ` ${signed(d.max_pain.distance_pct)}%` : ''}`, '', `Strike where option writers would pay out least at expiry (${d.max_pain.source}).`];
    if (d.writer_pressure) {
      const w = d.writer_pressure;
      out.writers = [`Writers ${w.dominant === 'BALANCED' ? 'balanced' : w.dominant === 'CALL_WRITERS' ? 'call-heavy' : 'put-heavy'} ${w.call_pct.toFixed(0)}C/${w.put_pct.toFixed(0)}P`, BIAS_TONE[w.bias] || '',
        'Share of fresh option writing on each side. Call writers cap the market (bearish); put writers support it (bullish).'];
    }
    if (d.buildup) {
      const part = (k, side) => d.buildup[k]?.label ? `${side} ${words(d.buildup[k].label).replace(' build-up', ' b/u')}` : null;
      const parts = [part('ce', 'CE'), part('pe', 'PE')].filter(Boolean);
      const net = [d.buildup.ce?.bias, d.buildup.pe?.bias].filter(b => b && b !== 'NEUTRAL');
      out.buildup = [`ATM ${parts.join(' · ')}`, net.length && net.every(b => b === net[0]) ? BIAS_TONE[net[0]] || '' : '',
        `Premium and OI change of the strikes ${d.buildup.strikes?.[0]}-${d.buildup.strikes?.at(-1)} (ATM ±2). Price up + OI up = long build-up; price down + OI up = short build-up; price down + OI down = long unwinding; price up + OI down = short covering. Call short build-up is bearish, put short build-up bullish.`];
    }
    if (d.confluence) {
      const c = d.confluence;
      out.confluence = [`Confluence ${c.bias ? words(c.bias) : ''}${real(c.score) ? ` ${fmt(c.score, 1)}` : ''}`.trim(), BIAS_TONE[c.bias] || '',
        (c.components || []).map(x => `${x.name}: ${real(x.value) ? fmt(x.value, 1) : x.bias ? words(x.bias) : '—'}`).join(' · ') || 'Weighted confluence from Insight.'];
    }
    return out;
  }
  const CHIP_ORDER = ['spot', 'pcr', 'support', 'resistance', 'maxpain', 'writers', 'buildup', 'confluence'];

  // T-1601: the position hint line and the source / age line, one builder for both Desks (createView below, the React
  // Desk's Market context card). {status, label, text, title} | null; the meta line text.
  function hintView(h) {
    if (!h || !Array.isArray(h.reasons)) return null;
    return {status: /^(ALIGNED|CONFLICTING|NEUTRAL)$/.test(h.status) ? h.status : 'NEUTRAL', label: `${h.status}`,
      text: `${h.action === 'SELL' ? 'short' : 'long'} ${h.side}${real(h.strike) ? ` ${fmt(h.strike, 0)}` : ''} (${words(h.direction)}) — ${h.reasons.join('; ')}`,
      title: `${h.reasons.join('\n')}\n\n${h.note || ''}`};
  }
  function sourceText(source) {
    const words = String(source || '?').toLowerCase().replaceAll('_', ' ');
    return words.charAt(0).toUpperCase() + words.slice(1);
  }
  function expiryText(expiry) {
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(expiry || ''));
    if (!match) return '';
    const [, year, month, day] = match;
    const date = new Date(Date.UTC(Number(year), Number(month) - 1, Number(day)));
    if (date.getUTCFullYear() !== Number(year) || date.getUTCMonth() !== Number(month) - 1 || date.getUTCDate() !== Number(day)) return '';
    const weekday = new Intl.DateTimeFormat('en-GB', {weekday: 'short', timeZone: 'UTC'}).format(date);
    const monthName = new Intl.DateTimeFormat('en-GB', {month: 'short', timeZone: 'UTC'}).format(date);
    return `${weekday} ${Number(day)} ${monthName}`;
  }
  function metaText(data) {
    const when = data.as_of ? whenText(data.as_of) : 'time unknown';
    const age = ageText(data.age_seconds);
    const expiry = expiryText(data.expiry);
    return `${sourceText(data.source)} · ${when}${age ? ` · ${age}` : ''}${expiry ? ` · exp ${expiry}` : ''} · information only, not yet calibrated`;
  }
  // T-836: say why (not live / too old / last refresh failed), never a bare STALE
  const staleText = (data, closed = false) => (data.stale ? (closed
    ? `as of ${data.as_of ? F.hhmm(new Date(data.as_of)) : 'time unknown'}`
    : data.stale_reason ? `STALE · ${data.stale_reason}` : 'STALE') : '');
  // What the case file's Market context card asks for (desk-v2.js contextCard): the idea's contract underlying (its side and
  // strike), the row's underlying, NIFTY for the plan and watch rows, the pick's symbol; null = no symbol for this row.
  function rowSpec(row, M) {
    if (!row) return null;
    const c = row.kind === 'idea' && M && typeof M.levelsOfItem === 'function' ? M.levelsOfItem(row.src, row.idea).c : null;
    const symbol = (c && c.underlying) || (row.src && row.src.underlying) || (row.kind === 'plan' || row.kind === 'watch' ? 'NIFTY' : row.kind === 'pick' ? row.symbol : null);
    return symbol ? {symbol, side: c ? c.option_type : undefined, strike: Number(c ? c.strike : undefined), action: 'BUY'} : null;
  }
  const usable = data => Boolean(data && typeof data === 'object' && data.available === true);
  const CONTEXT_WAIT_MS = 6000;   // Insight usually answers in < 1 s; after this the card says unavailable
  // T-1559 / T-1326: the one wait rule of both Desks' Market context card. An answer ends the wait at once: usable = ok,
  // anything else (available:false NO_OPTION_DATA, an HTTP error, no network) = none with its reason. With no answer yet
  // it is loading until waitedMs (since the FIRST ask of this URL, not since the card was drawn) reaches CONTEXT_WAIT_MS.
  // answer: the parsed body or {available: false, reason}; undefined = not answered yet.
  function waitState(answer, waitedMs) {
    if (usable(answer)) return {state: 'ok', reason: null, leftMs: 0};
    if (answer && typeof answer === 'object') return {state: 'none', reason: answer.reason || 'UNAVAILABLE', leftMs: 0};
    return waitedMs >= CONTEXT_WAIT_MS ? {state: 'none', reason: 'NO_ANSWER', leftMs: 0} : {state: 'loading', reason: null, leftMs: CONTEXT_WAIT_MS - Math.max(0, waitedMs)};
  }
  const api = {insightLink, urlFor, chipTexts, CHIP_ORDER, hintView, metaText, staleText, rowSpec, usable, waitState, whenText, CONTEXT_WAIT_MS, POLL_MS, ENDPOINT};
  module.exports = api;
})();
