"use strict";
// Market context (R-089 / T-314): the Insight analytics condensed beside the chart dock, in idea evidence and as an index
// strip. INFORMATION ONLY: no decision, no alert, no approval, never an order. Reads one same-origin Orchestrator
// endpoint (/api/orchestrator/market-context); every number carries its source and age; when the endpoint is missing,
// answers anything but a usable payload, or the underlying has no options, the block is simply absent (no error
// banner, nothing invented). Server text is written with textContent only; nothing is stored in the browser.
(() => {
  const ENDPOINT = '/api/orchestrator/market-context';
  const POLL_MS = 30000;
  const STRIP_SYMBOLS = ['NIFTY', 'BANKNIFTY'];
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const real = v => typeof v === 'number' && Number.isFinite(v);
  const fmt = (v, d = 2) => real(v) ? v.toLocaleString('en-IN', {maximumFractionDigits: d}) : '—';
  const signed = (v, d = 2) => real(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toLocaleString('en-IN', {maximumFractionDigits: d})}` : '—';
  const words = s => String(s || '').toLowerCase().replaceAll('_', ' ');
  const BIAS_TONE = {BULLISH: 'up', BEARISH: 'down'};
  // Project Insight (:4173) stays loopback-only. Tailscale Serve exposes the MIA client, so remote users go to its
  // same-origin Market insight page instead of a service port that is not shared.
  const LOOPBACK = /^(localhost|127\.0\.0\.1|\[::1\]|::1)$/i;
  const insightLink = loc => (loc && LOOPBACK.test(loc.hostname || ''))
    ? {href: `${loc.protocol}//${loc.hostname}:4173/`, text: 'Open full Insight ↗'}
    : {href: '/market-insight', text: 'Open Market insights ↗'};
  if (typeof module === 'object' && module.exports) { module.exports = {insightLink}; return; }
  if (typeof document === 'undefined') return;

  const style = document.createElement('style');
  style.textContent = `
    .ctx-block{flex:none;display:flex;flex-direction:column;gap:3px;padding:4px 6px;border:1px solid #2b3a55;border-radius:6px;background:#10131c;font-size:12px;
      font-variant-numeric:tabular-nums;min-width:0}
    .ctx-block[hidden],.ctx-strip[hidden],.ctx-chip[hidden],.ctx-hint[hidden]{display:none!important}
    .ctx-title{flex:none;font-weight:700;font-size:11px;color:#e8e8f4}
    .ctx-chips{display:flex;flex-wrap:wrap;align-content:flex-start;gap:3px 6px;min-height:43px}
    .ctx-chip{padding:0 6px;line-height:19px;font-size:11px;border-radius:10px;background:#1a2133;border:1px solid #2b3a55;color:#c8d2e3;white-space:nowrap;cursor:help}
    .ctx-chip.tone-up{border-color:#14532d;color:#86efac}.ctx-chip.tone-down{border-color:#7f1d1d;color:#fca5a5}
    .ctx-hint{margin:0;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;color:#c8d2e3;line-height:1.35;min-height:2.7em}
    .ctx-hint b{padding:0 6px;border-radius:8px;margin-right:6px}
    .ctx-hint .h-ALIGNED{background:#14532d;color:#bbf7d0}.ctx-hint .h-CONFLICTING{background:#7f1d1d;color:#fecaca}.ctx-hint .h-NEUTRAL{background:#3f3f46;color:#e4e4e7}
    .ctx-meta{margin:0;color:#a1aec4;font-size:11px;display:flex;gap:8px;align-items:baseline;white-space:nowrap}
    .ctx-meta .ctx-meta-text{flex:1 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis}.ctx-meta a{flex:none}
    .ctx-meta .ctx-stale{color:#fbbf24;font-weight:700}
    .ctx-meta a{color:#7dd3fc}
    .ctx-evidence{min-height:1px;margin:6px 0}
    .ctx-strip{display:inline-flex;gap:4px 12px;align-items:center;margin-left:auto;font-size:11.5px;color:#a1aec4;white-space:nowrap;font-variant-numeric:tabular-nums}
    .ctx-strip .ctx-idx{cursor:help}.ctx-strip .tone-up{color:#86efac}.ctx-strip .tone-down{color:#fca5a5}.ctx-strip .ctx-stale{color:#fbbf24}
    @media (max-width:480px){.ctx-chip{white-space:normal}}`;
  document.head.appendChild(style);

  // ── what to ask for ──────────────────────────────────────────────────────────────────────────────────────────────
  // Kite option tradingsymbol: NIFTY26O0622550CE (weekly: YY + month letter/digit + DD) or RELIANCE26OCT1500CE (monthly).
  const OPTION = /^([A-Z][A-Z0-9&-]*?)(\d{2})([A-Z]{3}|[1-9OND]\d{2})(\d+(?:\.\d+)?)(CE|PE)$/;
  function specFromDesc(desc) {
    if (!desc || typeof desc !== 'object') return null;
    const ts = String(desc.tradingsymbol || '').toUpperCase();
    const m = OPTION.exec(ts);
    const am = /^(BUY|SELL)\b/i.exec(String(desc.sub || ''));
    const action = am ? am[1].toUpperCase() : 'BUY';
    if (m) return {symbol: m[1], side: m[5], strike: Number(m[4]), action: action === 'SELL' ? 'SELL' : 'BUY'};
    if (desc.kind === 'ext' && ts) return {symbol: ts};
    if (desc.kind === 'watch' || desc.kind === 'idea') {
      const first = String(desc.title || '').trim().split(/\s+/)[0].toUpperCase();
      if (/^[A-Z][A-Z0-9&-]{0,29}$/.test(first)) return {symbol: first};
    }
    if (/^[A-Z][A-Z0-9&-]{0,29}$/.test(ts)) return {symbol: ts};
    return null;
  }
  const urlFor = spec => {
    const q = new URLSearchParams({symbol: spec.symbol});
    if (spec.side) { q.set('side', spec.side); q.set('action', spec.action === 'SELL' ? 'SELL' : 'BUY'); if (real(spec.strike)) q.set('strike', String(spec.strike)); }
    return `${ENDPOINT}?${q}`;
  };

  // One request per URL at a time and a 5 s memo, so the dock, the strip and several cards never multiply the polling.
  const memo = new Map();
  function load(spec) {
    const url = urlFor(spec);
    const hit = memo.get(url);
    if (hit && Date.now() - hit.at < 5000) return hit.promise;
    const promise = fetch(url, {cache: 'no-store'})
      .then(r => (r.ok ? r.json() : null))
      .then(data => (data && typeof data === 'object' && data.available === true ? data : null))
      .catch(() => null);
    memo.set(url, {at: Date.now(), promise});
    return promise;
  }

  // ── rendering ────────────────────────────────────────────────────────────────────────────────────────────────────
  const IST = {timeZone: 'Asia/Kolkata'};
  const istDay = d => d.toLocaleDateString('en-CA', IST);
  function whenText(iso) {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return 'time unknown';
    const hhmm = d.toLocaleTimeString('en-GB', {...IST, hour: '2-digit', minute: '2-digit', hour12: false});
    const days = Math.round((new Date(`${istDay(new Date())}T00:00:00Z`) - new Date(`${istDay(d)}T00:00:00Z`)) / 86400000);
    return days <= 0 ? `${hhmm} today` : days === 1 ? `${hhmm} yesterday` : `${hhmm} ${d.toLocaleDateString('en-GB', {...IST, day: '2-digit', month: 'short'})}`;
  }
  const ageText = s => !real(s) ? '' : s < 90 ? `${s}s ago` : s < 5400 ? `${Math.round(s / 60)} min ago` : '';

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

  // A view owns stable nodes; render() only changes text / hidden, so a refresh never reflows the page.
  function createView(opts = {}) {
    const node = el('div', 'ctx-block');
    node.hidden = true;
    node.setAttribute('aria-label', 'Market context (information only)');
        const title = el('span', 'ctx-title', opts.title || 'Market context');
    const chips = el('div', 'ctx-chips');
    const chipNodes = {};
    for (const k of CHIP_ORDER) { chipNodes[k] = el('span', 'ctx-chip'); chipNodes[k].hidden = true; chips.appendChild(chipNodes[k]); }
    const hint = el('p', 'ctx-hint');
    hint.hidden = true;
    const hintBadge = el('b', 'h-NEUTRAL', '');
    const hintText = el('span', 'ctx-hint-text');
    hint.append(hintBadge, hintText);
    const meta = el('p', 'ctx-meta');
    const metaText = el('span', 'ctx-meta-text');
    const stale = el('span', 'ctx-stale');
    const target = insightLink(location);
    const link = el('a', null, target.text);
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.href = target.href;
    meta.append(title, stale, metaText, link);
    node.append(chips, hint, meta);
    const view = {node, spec: null, last: null, busy: false, opts};
    view.render = data => {
      if (!data) { node.hidden = true; return; }
      view.last = data;
      const texts = chipTexts(data);
      for (const k of CHIP_ORDER) {
        const n = chipNodes[k], t = texts[k];
        if (!t) { n.hidden = true; continue; }
        if (n.textContent !== t[0]) n.textContent = t[0];
        const cls = `ctx-chip${t[1] ? ` tone-${t[1]}` : ''}`;
        if (n.className !== cls) n.className = cls;
        if (n.title !== t[2]) n.title = t[2];
        n.hidden = false;
      }
      const h = data.position_hint;
      if (h && Array.isArray(h.reasons)) {
        const label = `${h.status}`;
        hintBadge.className = `h-${/^(ALIGNED|CONFLICTING|NEUTRAL)$/.test(h.status) ? h.status : 'NEUTRAL'}`;
        if (hintBadge.textContent !== label) hintBadge.textContent = label;
        const text = `${h.action === 'SELL' ? 'short' : 'long'} ${h.side}${real(h.strike) ? ` ${fmt(h.strike, 0)}` : ''} (${words(h.direction)}) — ${h.reasons.join('; ')}`;
        if (hintText.textContent !== text) hintText.textContent = text;
        hint.title = `${h.reasons.join('\n')}\n\n${h.note || ''}`;
        hint.hidden = false;
      } else hint.hidden = true;
      const when = data.as_of ? whenText(data.as_of) : 'time unknown';
      const age = ageText(data.age_seconds);
      const text = `${data.source || '?'} · ${when}${age ? ` · ${age}` : ''}${data.expiry ? ` · exp ${data.expiry}` : ''} · information only, UNCALIBRATED`;
      if (metaText.textContent !== text) { metaText.textContent = text; metaText.title = text; }
      // T-836: say why (not live / too old / last refresh failed), never a bare STALE
      const staleText = data.stale ? (data.stale_reason ? `STALE · ${data.stale_reason}` : 'STALE') : '';
      if (stale.textContent !== staleText) stale.textContent = staleText;
      stale.hidden = !data.stale;
      node.hidden = false;
    };
    view.refresh = async () => {
      if (!view.spec || view.busy) return;
      view.busy = true;
      const spec = view.spec;
      const data = await load(spec);
      view.busy = false;
      if (spec !== view.spec) return;                   // the selection moved on while this was loading
      if (data) view.render(data);
      else if (!view.last) view.node.hidden = true;     // never loaded: absent; loaded before: keep the last answer (its age keeps showing)
    };
    view.setSpec = spec => {
      const changed = JSON.stringify(spec) !== JSON.stringify(view.spec);
      const underlyingChanged = !view.spec || !spec || view.spec.symbol !== spec.symbol;
      view.spec = spec;
      if (!spec) { view.last = null; node.hidden = true; return; }
      if (underlyingChanged) { view.last = null; node.hidden = true; }
      if (changed) view.refresh();
    };
    return view;
  }

  const views = new Set();
  const live = view => view.node.isConnected && !document.hidden;
  setInterval(() => {
    views.forEach(v => { if (v.node.isConnected) v.seen = true; else if (v.seen) views.delete(v); });   // cards that were rebuilt or removed
    views.forEach(v => { if (live(v)) v.refresh(); });
    stripRefresh();
  }, POLL_MS);

  // ── the chart dock: one block next to the chart, for the selected row ──────────────────────────────────────────────
  const dockView = createView({title: 'Market context'});
  views.add(dockView);
  function mountDock() {
    if (dockView.node.isConnected) return true;
    const area = document.querySelector('.mon-dock .dock-chart-area');
    if (!area) return false;
    area.before(dockView.node);
    return true;
  }
  window.addEventListener('dock-desc', event => {
    const desc = event.detail && event.detail.desc;
    if (!mountDock()) return;
    dockView.setSpec(specFromDesc(desc));
  });

  // ── idea evidence: the same condensed context, read when the card / queue row is opened ────────────────────────────
  // (The context is read from the endpoint at READ time: ideas do not store a snapshot of it at creation.)
  function evidence(spec) {
    if (!spec || !spec.symbol) return null;
    const wrap = el('div', 'ctx-evidence');
    const view = createView({title: 'Market context · read now'});
    wrap.appendChild(view.node);
    views.add(view);
    const start = () => { if (!view.spec) view.setSpec({...spec}); };
    if (typeof IntersectionObserver === 'function') {
      const io = new IntersectionObserver(entries => { if (entries.some(e => e.isIntersecting)) { start(); io.disconnect(); } });
      io.observe(wrap);
    } else setTimeout(start, 0);
    return wrap;
  }

  // ── index strip: NIFTY and BANKNIFTY on the Engine strip's row when they fit without growing it ────────────────────
  const strip = el('span', 'ctx-strip');
  strip.hidden = true;
  strip.setAttribute('aria-label', 'Index market context (information only)');
  const idx = {};
  for (const s of STRIP_SYMBOLS) { idx[s] = el('span', 'ctx-idx'); idx[s].hidden = true; strip.appendChild(idx[s]); }
  const idxData = {};
  function fitStrip() {
    const bar = strip.parentElement;
    if (!bar) return;
    if (!STRIP_SYMBOLS.some(s => idxData[s])) { strip.hidden = true; return; }
    strip.hidden = true;
    const before = bar.getBoundingClientRect().height;
    strip.hidden = false;
    if (bar.getBoundingClientRect().height > before + 2) strip.hidden = true;   // no room: the dock still carries the context
  }
  let stripLevel = 0;   // 0 = PCR band + walls, 1 = PCR only (when the Engine strip's row is too full for level 0)
  function paintStrip() {
    for (const s of STRIP_SYMBOLS) {
      const d = idxData[s], n = idx[s];
      if (!d) { n.hidden = true; continue; }
      const sup = d.walls?.support?.strike, res = d.walls?.resistance?.strike;
      const pcr = d.pcr ? `PCR ${d.pcr.value.toFixed(2)} ${words(d.pcr.band).split(' ')[0]}` : '';
      const text = stripLevel === 0 ? `${s} ${pcr}${real(sup) ? ` · S ${fmt(sup, 0)}` : ''}${real(res) ? ` · R ${fmt(res, 0)}` : ''}${d.stale ? ' · stale' : ''}`
        : `${s === 'NIFTY' ? 'PCR NIFTY' : 'BN'} ${d.pcr ? d.pcr.value.toFixed(2) : '—'}${d.stale ? '*' : ''}`;
      if (n.textContent !== text) n.textContent = text;
      n.className = `ctx-idx${d.stale ? '' : d.pcr && BIAS_TONE[d.pcr.bias] ? ` tone-${BIAS_TONE[d.pcr.bias]}` : ''}`;
      n.title = `${s} ${d.pcr ? `PCR ${d.pcr.value.toFixed(2)} (${words(d.pcr.band)})` : ''}; support = most put OI, resistance = most call OI. Source ${d.source} · ${d.as_of ? whenText(d.as_of) : 'time unknown'}${d.stale ? ' · STALE' : ''}. Information only.`;
      n.hidden = false;
    }
  }
  function renderStrip() {
    for (stripLevel = 0; stripLevel <= 1; stripLevel += 1) {
      paintStrip();
      fitStrip();
      if (!strip.hidden) return;
    }
  }
  async function stripRefresh() {
    if (!strip.isConnected || document.hidden) return;
    await Promise.all(STRIP_SYMBOLS.map(async s => { idxData[s] = (await load({symbol: s})) || idxData[s] || null; }));
    renderStrip();
  }
  function mountStrip() {
    if (window.MIA_DESK_V2_ON) return;                 // T-585: the Engine strip is in the hidden old layout; no index reads
    const bar = document.querySelector('.engine-strip');
    if (!bar) return;                                  // no Engine strip on this page: dock only
    bar.appendChild(strip);
    stripRefresh();
    window.addEventListener('resize', () => { if (strip.isConnected) renderStrip(); });
  }

  window.MIA_CONTEXT = {evidence, specFromDesc, createView, refreshAll: () => { views.forEach(v => { if (live(v)) v.refresh(); }); stripRefresh(); }};
  mountDock();
  mountStrip();
})();
