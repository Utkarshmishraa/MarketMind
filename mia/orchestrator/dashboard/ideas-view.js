"use strict";
(() => {
  const host = document.getElementById('triggered-ideas');
  if (!host) return;
  let mode = 'live';
  try { mode = localStorage.getItem('ideas-mode') === 'replay' ? 'replay' : 'live'; } catch {}
  let testMode = null;
  const charts = new Map();

  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  // User 5 Oct: names as Zerodha Kite shows them, and the exact Kite tradingsymbol one click from the clipboard.
  const kiteName = c => (c && (c.display_name || c.label)) || '';
  const kiteExpiry = iso => {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ''));
    if (!m) return null;
    const day = Number(m[3]);
    const suffix = day % 100 >= 11 && day % 100 <= 13 ? 'th' : ({1: 'st', 2: 'nd', 3: 'rd'}[day % 10] || 'th');
    return `${day}${suffix} ${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][Number(m[2]) - 1]}`;
  };
  function kiteSymbolBits(c) {
    const symbol = c?.tradingsymbol;
    if (!symbol) return [];
    const code = el('code', 'kite-symbol', symbol);
    code.title = `Kite tradingsymbol · exchange ${c.exchange || 'NFO'}`;
    code.style.cssText = 'font-family:Consolas,"Courier New",monospace;font-size:11px;opacity:.8;user-select:all;';
    const button = el('button', 'kite-copy', 'Copy');
    button.type = 'button';
    button.title = 'Copy the Kite symbol — paste into Kite search';
    button.setAttribute('aria-label', `Copy Kite symbol ${symbol}`);
    button.style.cssText = 'font-size:10.5px;padding:1px 7px;border-radius:6px;cursor:pointer;';
    const settle = text => { button.textContent = text; setTimeout(() => { button.textContent = 'Copy'; }, 1500); };
    const selectText = () => {
      const range = document.createRange();
      range.selectNodeContents(code);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      settle('Selected — Ctrl+C');
    };
    button.addEventListener('click', event => {
      event.preventDefault();  // inside <summary>: copy without toggling the card
      event.stopPropagation();
      try {
        if (navigator.clipboard?.writeText) navigator.clipboard.writeText(symbol).then(() => settle('Copied'), selectText);
        else selectText();
      } catch { selectText(); }
    });
    return [code, button];
  }
  const money = v => (typeof v === 'number' && Number.isFinite(v)) ? `₹${v.toLocaleString('en-IN', {maximumFractionDigits: 2})}` : '—';
  const ist = iso => new Date(iso).toLocaleString('en-IN', {timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false});

  const header = el('div', 'ideas-header');
  const title = el('h2', null, 'Trade monitor');
  const toggle = el('div', 'ideas-mode');
  const liveBtn = el('button', 'btn', 'Live');
  const replayBtn = el('button', 'btn', 'Replay');
  replayBtn.title = 'TEST / HISTORICAL REPLAY — recorded sessions only, never forwarded';
  const runBtn = el('button', 'btn btn-primary icon-btn', '▶');
  runBtn.title = 'Run historical replay';
  runBtn.setAttribute('aria-label', runBtn.title);
  const trackedLabel = el('label', 'ideas-tracked');
  trackedLabel.title = 'Also show triggered ideas not yet sent to the Trade Tracker';
  const trackedBox = el('input');
  trackedBox.type = 'checkbox';
  trackedLabel.append(trackedBox, document.createTextNode(' Untracked'));
  trackedBox.addEventListener('change', () => refresh());
  const shortsLabel = el('label', 'ideas-tracked');
  shortsLabel.title = 'SELL ideas on stocks mean short selling (intraday only in the cash market, unlimited risk if the price rises). '
    + 'Hidden by default because you do not hold these stocks. Bearish F&O ideas (buying a PE) are always shown.';
  const shortsBox = el('input');
  shortsBox.type = 'checkbox';
  try { shortsBox.checked = localStorage.getItem('ideas-show-shorts') === '1'; } catch {}
  shortsLabel.append(shortsBox, document.createTextNode(' Short stock ideas'));
  shortsBox.addEventListener('change', () => {
    try { localStorage.setItem('ideas-show-shorts', shortsBox.checked ? '1' : '0'); } catch {}
    render(); renderPending(lastIdeas.filter(i => ideaSegment(i) === segment));
  });
  liveBtn.type = replayBtn.type = runBtn.type = 'button';
  toggle.append(liveBtn, replayBtn, runBtn, trackedLabel, shortsLabel);
  header.append(title, toggle);

  // Stocks (cash equity) and F&O (stock and index options) never share a column or an inbox list.
  // The old preference defaulted to STOCK without recording user intent. Migrate once
  // to F&O; subsequent explicit selections survive reloads under the versioned key.
  let segment = 'FNO';
  try { segment = localStorage.getItem('ideas-segment-v2') === 'STOCK' ? 'STOCK' : 'FNO'; } catch {}
  const SEGMENT_TEXT = {STOCK: ['Stocks', 'Cash equity · Flash and Short Term ideas'],
    FNO: ['F&O', 'Stock and index options · watchlist → idea → activated']};
  const segBar = el('div', 'ideas-segments');
  segBar.setAttribute('role', 'group');
  segBar.setAttribute('aria-label', 'Instrument segment');
  const segButtons = {};
  for (const key of ['FNO', 'STOCK']) {
    const button = el('button', `segment-btn segment-${key.toLowerCase()}`);
    button.type = 'button';
    button.title = SEGMENT_TEXT[key][1];
    button.append(el('strong', null, SEGMENT_TEXT[key][0]), el('span', 'segment-count', '…'));
    button.addEventListener('click', () => {
      if (segment === key) return;
      segment = key;
      inboxCategory = 'ALL';
      try { localStorage.setItem('ideas-segment-v2', key); } catch {}
      render();
    });
    segButtons[key] = button;
    segBar.appendChild(button);
  }
  const ideaSegment = idea => idea.segment || (idea.kind === 'OPTION' ? 'FNO' : 'STOCK');
  const itemSegment = item => item.segment || (item.category === 'STOCK_IDEA' ? 'STOCK' : 'FNO');
  // T-018: sector (industry) and market-cap bucket on stock cards, from /ideas/stock-profiles (cached official
  // niftyindices member lists; display only). Unknown values show "—" / "cap bucket unknown", never a guess.
  const profiles = new Map();
  let profileNote = '', profilesComplete = false;
  async function loadProfiles(symbols) {
    if (!profilesComplete) profiles.clear();   // lists not cached yet: ask again on the next refresh
    const wanted = [...new Set(symbols.filter(Boolean).map(s => String(s).toUpperCase()))].filter(s => !profiles.has(s));
    for (let i = 0; i < wanted.length; i += 150) {
      try {
        const response = await fetch(`/api/orchestrator/ideas/stock-profiles?symbols=${encodeURIComponent(wanted.slice(i, i + 150).join(','))}`);
        if (!response.ok) return;
        const data = await response.json();
        profilesComplete = Boolean(data.cap_bucket_available);
        profileNote = data.cap_bucket_available ? 'Market-cap bucket from NIFTY 100 / Midcap 150 / Smallcap 250 membership (SEBI/AMFI ranking: 1-100 large, 101-250 mid, 251+ small; Micro = outside the Smallcap 250)'
          : `Cap bucket unknown: index member lists not cached yet (${(data.missing || []).join(', ')})`;
        Object.entries(data.profiles || {}).forEach(([symbol, profile]) => profiles.set(symbol, profile));
      } catch { return; }
    }
  }
  function profileChips(symbol) {
    const p = profiles.get(String(symbol || '').toUpperCase()) || {};
    const sector = el('span', 'idea-chip idea-sector', p.industry || 'Sector —');
    sector.title = p.industry ? `Sector (NSE industry)${p.company ? ` · ${p.company}` : ''}` : 'Sector unknown';
    const cap = el('span', 'idea-chip idea-cap', p.cap_bucket ? `${p.cap_bucket} cap` : 'cap bucket unknown');
    cap.title = profileNote || 'Market-cap bucket unavailable';
    return [sector, cap];
  }
  const stockSymbols = () => [
    ...lastIdeas.filter(i => i.kind !== 'OPTION').map(i => i.symbol),
    ...['buy', 'sell'].flatMap(key => (lastTop?.stocks?.[key] || []).map(r => r.symbol)),
    ...(lastInbox?.items || []).filter(i => itemSegment(i) === 'STOCK' && !i.payload?.contract).map(i => i.payload?.symbol)];
  const banner = el('div', 'ideas-banner');
  const report = el('div', 'ideas-report');
  const pendingDetails = el('details', 'ideas-watch-details');
  const pendingSummary = el('summary', null, 'Watchlist & pending setups');
  const pendingStrip = el('div', 'ideas-pending');
  pendingDetails.append(pendingSummary, pendingStrip);
  const filters = el('div', 'ideas-filters');
  filters.setAttribute('role', 'group');
  filters.setAttribute('aria-label', 'Trade lifecycle filter');
  const monitorNote = el('p', 'ideas-monitor-note');
  let lifecycleFilter = 'ALL';
  const filterButtons = {};
  for (const [key, name] of [['ALL', 'Priority view'], ['ACTIVE', 'Active'], ['TARGET', 'Target hits'],
    ['STOP', 'Stop approaching'], ['CLOSED', 'Closed / other']]) {
    const button = el('button', 'btn idea-filter', name);
    button.type = 'button';
    button.addEventListener('click', () => { lifecycleFilter = key; render(); });
    filterButtons[key] = {button, name};
    filters.appendChild(button);
  }
  const layout = el('div', 'ideas-layout');
  const columns = el('div', 'ideas-groups');
  const inbox = el('aside', 'ideas-inbox');
  layout.append(columns, inbox);
  header.replaceChildren(title, segBar, filters, toggle);
  // Watchlist / approaching setups sit right under the KPI cards and open by default (they were a collapsed
  // section at the bottom of the page, out of sight). The open/closed choice is remembered per browser.
  try { pendingDetails.open = localStorage.getItem('ideas-watch-open') !== '0'; } catch { pendingDetails.open = true; }
  pendingDetails.addEventListener('toggle', () => { try { localStorage.setItem('ideas-watch-open', pendingDetails.open ? '1' : '0'); } catch {} });
  host.replaceChildren(header, banner, pendingDetails, monitorNote, report, layout);

  function setMode(next) {
    mode = next;
    lastIdeas = []; lastTop = null; lastInbox = null; quotes.clear();
    columns.replaceChildren(el('p', 'idea-empty', 'Loading ideas…'));
    inbox.replaceChildren(el('p', 'idea-empty', 'Loading approval inbox…'));
    pendingStrip.replaceChildren();
    try { localStorage.setItem('ideas-mode', mode); } catch {}
    charts.forEach(list => list.forEach(chart => chart.remove()));
    charts.clear();
    refresh();
  }
  liveBtn.addEventListener('click', () => setMode('live'));
  replayBtn.addEventListener('click', () => setMode('replay'));
  runBtn.addEventListener('click', async () => {
    runBtn.disabled = true;
    runBtn.textContent = 'Replaying…';
    try {
      const sessions = testMode?.replay?.default_sessions || [];
      const response = await fetch('/api/orchestrator/replay/ideas', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({sessions})});
      const data = await window.readMarketJson(response);
      if (!response.ok) throw new Error(data.detail || 'Replay failed');
      setMode('replay');
    } catch (error) { banner.textContent = `Replay failed: ${error.message}`; }
    finally { runBtn.disabled = false; runBtn.textContent = 'Run replay'; }
  });

  function stockShort(idea) {
    return ideaSegment(idea) === 'STOCK' && side(idea) === 'SELL';
  }
  function visible(idea) {
    return shortsBox.checked || !stockShort(idea);
  }

  function side(idea) {
    if (idea.kind === 'OPTION') return 'BUY';
    return idea.side || 'UNKNOWN';
  }

  // Display-only proximity, never a lifecycle transition or approval/risk rule.
  const STOP_NEAR_PERCENT = 5;
  const quotes = new Map();
  const active = idea => idea.status === 'ACTIVE';
  const targetHit = idea => (idea.events || []).some(e => /^TARGET(?:_\d+)?_HIT$/.test(e.type));
  function quoteState(idea, now = Date.now()) {
    if (idea.kind !== 'OPTION') return {text: 'Current stock quote unavailable · stop proximity unavailable'};
    if (!active(idea)) return {text: 'Closed idea · current premium not monitored'};
    if (mode !== 'live') return {text: 'Past session replayed from Kite · live premium is shown in Live mode during market hours'};
    const q = quotes.get(idea.idea_id), c = idea.contract;
    const stamp = q?.observed_at;
    const age = now - Date.parse(stamp);
    const valid = c && q?.quality === 'VALID' && q.mode === 'LIVE'
      && String(q.instrument_token) === String(c.instrument_token)
      && q.provider_symbol === `NFO:${c.tradingsymbol}` && q.underlying === c.underlying
      && typeof stamp === 'string' && /(?:Z|[+-]\d{2}:\d{2})$/.test(stamp)
      && age >= 0 && age <= 60000 && Date.parse(stamp) >= Date.parse(idea.entry_at)
      && typeof q.premium === 'number' && Number.isFinite(q.premium) && q.premium > 0;
    if (!valid) return {text: 'Current premium unavailable · stop proximity unavailable (missing, stale or unverified quote)'};
    const prefix = `Premium ${money(q.premium)} · quote ${ist(stamp)}`;
    if (typeof idea.stop !== 'number' || !Number.isFinite(idea.stop) || idea.stop <= 0)
      return {fresh: true, text: `${prefix} · stop unavailable`};
    const distance = (q.premium - idea.stop) / idea.stop * 100;
    const near = distance <= STOP_NEAR_PERCENT;
    return {fresh: true, near, distance, text: `${prefix} · ${distance <= 0
      ? 'at / below recorded stop — lifecycle confirmation pending'
      : `${distance.toFixed(1)}% above stop${near ? ' · STOP APPROACHING' : ''}`}`};
  }

  async function refreshQuotes(ideas, requestedMode, generation) {
    const pending = ideas.filter(i => i.kind === 'OPTION' && active(i) && triggered(i));
    const next = new Map();
    if (requestedMode === 'live') await Promise.all(Array.from({length: Math.min(4, pending.length)}, async () => {
      while (pending.length && generation === refreshGeneration) {
        const idea = pending.shift(), c = idea.contract;
        if (!c?.instrument_token || !c.tradingsymbol || !c.underlying || !c.expiry || !['CE', 'PE'].includes(c.option_type)) continue;
        try {
          const params = new URLSearchParams({instrument_token: c.instrument_token, provider_symbol: `NFO:${c.tradingsymbol}`,
            underlying: c.underlying, option_type: c.option_type, expiry: c.expiry});
          const response = await fetch(`/api/orchestrator/tracker-quote?${params}`, {signal: AbortSignal.timeout(8000)});
          if (response.ok) next.set(idea.idea_id, await window.readMarketJson(response));
        } catch { /* Missing evidence is rendered as unavailable, never replaced by an entry or candle price. */ }
      }
    }));
    if (generation !== refreshGeneration || mode !== requestedMode) return;
    quotes.clear(); next.forEach((value, key) => quotes.set(key, value));
    render();
  }

  function identityText(idea) {
    const c = idea.contract;
    if (c) return `NFO:${c.tradingsymbol} · underlying ${c.underlying} · expiry ${c.expiry_display} · strike ${c.strike_display} · ${c.option_type} · lot ${c.lot_size}`;
    return `NSE:${idea.symbol} · cash equity · ${idea.horizon === 'SHORT_TERM' ? 'Short Term (1-3 months)' : 'Flash Trade (0-10 days)'}`;
  }

  function invalidationText(idea) {
    if (idea.kind === 'OPTION') {
      const pe = idea.contract?.option_type === 'PE';
      const initial = idea.events[0]?.detail?.stop ?? idea.stop;
      return `${idea.symbol} trading ${pe ? 'back above' : 'back below'} ${money(idea.underlying_invalidation)}, or the premium falling to the stop ${money(initial)}. After Target 1 the stop moves to cost; after Target 2 to Target 1.`;
    }
    return `${idea.side === 'BUY' ? 'A trade below' : 'A trade above'} ${money(idea.stop)} (current stop). A flash trade converts to Short Term only while the daily trend holds; the flash loss is then recorded.`;
  }

  function chartBox(card, idea, instrument, caption) {
    const chartMode = mode;
    const box = el('figure', 'idea-chart');
    const cap = el('figcaption', null, caption);
    const area = el('div', 'idea-chart-area');
    const status = el('div', 'idea-chart-status', 'Loading chart…');
    box.append(cap, area, status);
    card.appendChild(box);
    (async () => {
      try {
        const response = await fetch(`/api/orchestrator/ideas/${encodeURIComponent(idea.idea_id)}/chart?mode=${chartMode}&instrument=${instrument}&timeframe=${instrument === 'contract' ? '5m' : '15m'}`);
        const data = await window.readMarketJson(response);
        if (!card.isConnected || chartMode !== mode) return;
        if (!response.ok) throw new Error(data.detail || 'unavailable');
        if (!window.LightweightCharts) throw new Error('chart library unavailable');
        const chart = LightweightCharts.createChart(area, {height: 260, autoSize: true,
          layout: {background: {color: '#13131e'}, textColor: '#dce6f2'},
          grid: {vertLines: {color: '#263044'}, horzLines: {color: '#263044'}},
          timeScale: {timeVisible: true, secondsVisible: false, tickMarkFormatter: window.MIA_IST.tick},
          localization: {locale: 'en-IN', timeFormatter: t => new Date(Number(t) * 1000).toLocaleString('en-IN', {timeZone: 'Asia/Kolkata', hour12: false})}});
        const list = charts.get(idea.idea_id) || [];
        list.push(chart);
        charts.set(idea.idea_id, list);
        const series = chart.addCandlestickSeries();
        series.setData(data.candles);
        const vwap = chart.addLineSeries({color: '#ffffff', lineWidth: 1, priceLineVisible: false, lastValueVisible: false});
        vwap.setData(data.vwap);
        window.MIA_OVERLAYS.add(chart, data.candles, box);   // EMA 7/9/20/50/100 + Supertrend with a toggle legend
        const levels = data.premium_levels || data.price_levels || {};
        Object.entries(levels).forEach(([key, value]) => {
          if (typeof value === 'number' && Number.isFinite(value)) series.createPriceLine({price: value, lineWidth: 2,
            color: ['trailing_stop', 'current_stop'].includes(key) ? '#f59e0b' : key.includes('stop') ? '#ef4444'
              : key === 'initial_target' ? '#64748b' : key.includes('target') ? '#22c55e' : '#38bdf8',
            title: key.replaceAll('_', ' ').toUpperCase(), axisLabelVisible: true});
        });
        if (instrument === 'underlying' && idea.underlying_invalidation) series.createPriceLine({price: idea.underlying_invalidation,
          color: '#f59e0b', lineWidth: 2, lineStyle: 2, title: 'INVALIDATION', axisLabelVisible: true});
        series.setMarkers(window.MIA_OVERLAYS.markers(data.markers));   // entry ▲ / stop, target, exit ▼ on every idea chart
        chart.timeScale().fitContent();
        status.textContent = `${data.mode === 'REPLAY' ? 'TEST / HISTORICAL REPLAY · ' : ''}${data.timeframe} closed candles · ${data.price_axis === 'OPTION_PREMIUM' ? 'option premium axis' : 'underlying price axis'}`;
      } catch (error) { status.textContent = `Chart unavailable: ${error.message}`; }
    })();
  }

  function ideaCard(idea) {
    const details = el('details', `idea-card idea-${side(idea).toLowerCase()} idea-${idea.status.toLowerCase()}`);
    details.dataset.id = idea.idea_id;
    const last = idea.events.at(-1);
    const label = idea.contract ? kiteName(idea.contract) : idea.symbol;
    const summary = el('summary');
    const optionType = idea.contract?.option_type;
    const action = idea.kind === 'OPTION' ? (['CE', 'PE'].includes(optionType)
      ? `BUY ${optionType} · ${optionType === 'PE' ? 'bearish' : 'bullish'}` : 'Option type unavailable')
      : side(idea) === 'BUY' ? 'BUY · stock' : side(idea) === 'SELL' ? 'SELL · stock idea' : 'Stock side unavailable';
    if (optionType === 'PE') details.classList.add('idea-put');
    // T-179 card layout: clear rows instead of inline text that ran together ("10:05Entry …").
    const head = el('div', 'idea-row idea-head-row');
    head.append(el('span', 'idea-side', action), el('strong', 'idea-label', label), ...kiteSymbolBits(idea.contract));
    const chips = el('div', 'idea-row idea-chips');
    chips.append(el('span', 'idea-status', `${idea.status}${last?.type ? ` · ${last.type.replaceAll('_', ' ')}` : ''}`),
      el('span', `idea-notify ${notified(idea) ? 'is-notified' : 'is-tracked'}`, notified(idea) ? 'INBOX EVENT' : 'TRACKED ONLY'));
    if (idea.horizon) chips.appendChild(el('span', 'idea-chip', idea.horizon.replaceAll('_', ' ')));
    if (idea.kind !== 'OPTION') chips.append(...profileChips(idea.symbol));
    if (targetHit(idea) && !/^TARGET(?:_\d+)?_HIT$/.test(last?.type || '')) {
      const target = idea.events.filter(e => /^TARGET(?:_\d+)?_HIT$/.test(e.type)).at(-1);
      chips.appendChild(el('span', 'idea-target', `Recorded ${target.type.replaceAll('_', ' ')}`));
    }
    chips.appendChild(el('span', 'idea-when', `Triggered ${ist(idea.entry_at)}`));
    const kpis = el('div', 'idea-kpis');
    for (const [name, value] of [['Entry', money(idea.entry)], ['Stop', money(idea.stop)],
      ['Targets', (idea.targets || []).map(money).join(' / ') || '—'], ['Score', idea.score != null ? String(idea.score) : '—']]) {
      const cell = el('div', 'idea-kpi');
      cell.append(el('span', 'idea-kpi-label', name), el('span', 'idea-kpi-value', value));
      kpis.appendChild(cell);
    }
    const quote = quoteState(idea);
    details.dataset.quoteFresh = String(Boolean(quote.fresh));
    details.classList.toggle('idea-stop-near', Boolean(quote.near));
    summary.append(head, chips, kpis, el('div', 'idea-quote', quote.text), el('div', 'idea-expand', 'Evidence, lifecycle & charts ›'));
    details.appendChild(summary);
    const identity = el('p', 'idea-identity', `Instrument: ${identityText(idea)}`);
    const opened = idea.events[0]?.detail || {};
    const initialStop = opened.stop ?? idea.stop;
    const stopText = initialStop === idea.stop ? money(idea.stop) : `${money(initialStop)} (now ${money(idea.stop)})`;
    const targets = (idea.horizon === 'SHORT_TERM' && opened.targets) ? `${opened.targets.map(money).join(' / ')} → revised ${idea.targets.map(money).join(' / ')}` : idea.targets.map(money).join(' / ');
    const levels = el('p', 'idea-levels', `Entry ${money(idea.entry)} · Stop ${stopText} · Target${idea.targets.length > 1 ? 's' : ''} ${targets}`);
    const why = el('div', 'idea-commentary');
    why.append(el('h4', null, 'Why it triggered'));
    const reasons = el('ul');
    (idea.events[0]?.detail?.reasons || idea.reasons).forEach(r => reasons.appendChild(el('li', null, r)));
    why.append(reasons, el('h4', null, 'What invalidates it'), el('p', null, invalidationText(idea)), el('h4', null, 'Lifecycle'));
    const timeline = el('ol', 'idea-timeline');
    idea.events.forEach(e => timeline.appendChild(el('li', null, `${ist(e.at)} · ${e.type.replaceAll('_', ' ')} at ${money(e.price)}`)));
    why.appendChild(timeline);
    const review = el('div', 'idea-review');
    const reviewBtn = el('button', 'btn', 'Review this idea');
    const explainBtn = el('button', 'btn', 'Explain with local AI');
    reviewBtn.type = explainBtn.type = 'button';
    const reviewOut = el('div', 'idea-review-out');
    review.append(el('h4', null, 'Trade review'), reviewBtn, explainBtn, reviewOut);
    async function runReview(narrative) {
      reviewOut.textContent = narrative ? 'Asking AIAD’s local model (answers only from this idea’s evidence; up to ~1 min)…' : 'Computing review…';
      try {
        const response = await fetch(`/api/orchestrator/ideas/${encodeURIComponent(idea.idea_id)}/review?mode=${mode}&narrative=${narrative}`);
        const r = await window.readMarketJson(response);
        if (!response.ok) throw new Error(r.detail || 'Review unavailable');
        if (['NOT_ENTERED', 'INSUFFICIENT_EVIDENCE'].includes(r.outcome)) {
          reviewOut.replaceChildren(el('p', null, r.outcome === 'NOT_ENTERED'
            ? 'Not entered · no recorded trade activation. Returns and risk are not calculated.'
            : 'Review unavailable · recorded trade evidence is incomplete.'));
          (r.flags || []).forEach(flag => reviewOut.appendChild(el('p', null, flag)));
          return;
        }
        const pct = v => (typeof v === 'number' ? `${v > 0 ? '+' : ''}${v}%` : '—');
        const lines = [`Outcome ${r.outcome.replaceAll('_', ' ')}${r.result_pct != null ? ` (${pct(r.result_pct)})` : ''}`,
          `Best move ${pct(r.max_favourable_excursion_pct)} · worst move ${pct(r.max_adverse_excursion_pct)} · initial risk ${r.initial_risk_pct}%`,
          r.minutes_in_trade != null ? `Time in trade ${r.minutes_in_trade} min` : 'Still open',
          r.converted ? `Converted: legs ${r.realised_legs.map(l => `${l.horizon} ${pct(l.return_pct)}`).join(', ')}` : null];
        reviewOut.replaceChildren(...lines.filter(Boolean).map(t => el('p', null, t)));
        const flags = el('ul', 'idea-flags');
        (r.flags.length ? r.flags : ['No avoidable-failure flags from the deterministic checks.']).forEach(f => flags.appendChild(el('li', null, f)));
        reviewOut.appendChild(flags);
        if (r.narrative) reviewOut.append(el('p', 'idea-narrative', r.narrative), el('small', null, r.narrative_model));
        if (r.narrative_error) reviewOut.appendChild(el('p', 'idea-narrative', r.narrative_error));
      } catch (error) { reviewOut.textContent = `Review unavailable: ${error.message}`; }
    }
    reviewBtn.addEventListener('click', () => runReview(false));
    explainBtn.addEventListener('click', () => runReview(true));
    details.append(identity, levels, why, review);
    let loaded = false;
    details.addEventListener('toggle', () => {
      if (!details.open || loaded) return;
      loaded = true;
      if (idea.kind === 'OPTION') {
        chartBox(details, idea, 'contract', `Option premium · NFO:${idea.contract.tradingsymbol} (${kiteName(idea.contract)}) · 5m`);
        chartBox(details, idea, 'underlying', `Underlying · NSE:${idea.symbol} · 15m · invalidation ${money(idea.underlying_invalidation)}`);
      } else {
        chartBox(details, idea, 'underlying', `Equity · NSE:${idea.symbol} · 15m`);
      }
    });
    return details;
  }

  const triggered = idea => (idea.events || []).some(e => e.type === 'ACTIVATED' || e.type === 'NEW_IDEA');
  // Mirrors /ideas?notified_only: an inbox event is not proof of Telegram delivery.
  const notified = idea => idea.notify !== false && (idea.events || []).some(e => !(idea.silent_events || []).includes(e.event_id));

  function renderApproaching() {
    const rows = ['buy', 'sell'].flatMap(key => (lastTop?.stocks?.[key] || []).filter(r => r.status === 'APPROACHING'));
    const scanDay = lastTop?.scan?.as_of || lastTop?.as_of;
    pendingStrip.replaceChildren(el('h3', null, `Approaching stock setups (not triggered) · ${mode === 'live' ? rows.length : '—'}`
      + (mode === 'live' && scanDay ? ` · from the ${scanDay} close scan — trigger levels to watch, not live signals` : '')));
    if (mode !== 'live') {
      pendingStrip.appendChild(el('span', 'idea-empty', 'Approaching setups come from the live daily scan; the replay lists triggered ideas only.'));
      return;
    }
    if (!rows.length) {
      pendingStrip.appendChild(el('span', 'idea-empty', lastTop ? 'No approaching setups in the last daily scan.' : 'Daily scan unavailable.'));
      return;
    }
    const list = el('div', 'pending-chips');
    const hiddenShorts = shortsBox.checked ? 0 : rows.filter(r => r.side === 'SELL').length;
    if (hiddenShorts) list.appendChild(el('span', 'idea-empty', `${hiddenShorts} short (SELL) stock setup(s) hidden — tick "Short stock ideas" to show.`));
    rows.filter(r => shortsBox.checked || r.side !== 'SELL').forEach(r => {
      const buy = r.side === 'BUY';
      const chip = el('span', `pending-chip is-watch ${buy ? 'is-buy' : 'is-sell'}`,
        `${buy ? '▲ BUY' : '▼ SELL'} ${r.symbol} ${buy ? 'above' : 'below'} ${money(r.trigger)} · ${r.distance_atr} ATR away`);
      const p = profiles.get(String(r.symbol || '').toUpperCase()) || {};
      chip.textContent += ` · ${r.industry || p.industry || 'Sector —'} · ${p.cap_bucket ? `${p.cap_bucket} cap` : 'cap bucket unknown'}`;
      chip.title = [r.company, r.industry, `scan ${r.as_of}`, ...(r.reasons || []), profileNote].filter(Boolean).join(' · ');
      list.appendChild(chip);
    });
    pendingStrip.appendChild(list);
  }

  let showExpired = false;
  function renderPending(all) {
    if (segment === 'STOCK') { renderApproaching(); return; }
    const all_ = all.filter(i => !triggered(i) && (trackedBox.checked || notified(i)));
    const expired = all_.filter(i => i.events.at(-1)?.type === 'IDEA_EXPIRED');
    const rows = showExpired ? all_ : all_.filter(i => !expired.includes(i));
    pendingStrip.replaceChildren(el('h3', null, `F&O watchlist & pending ideas · ${all_.length - expired.length} open${expired.length ? ` · ${expired.length} expired` : ''}`));
    const list = el('div', 'pending-chips');
    if (expired.length) {
      const more = el('button', 'btn pending-more', showExpired ? 'Hide expired' : `Show ${expired.length} expired`);
      more.type = 'button';
      more.addEventListener('click', () => { showExpired = !showExpired; renderPending(all); pendingSummary.textContent = pendingStrip.querySelector('h3')?.textContent; });
      list.appendChild(more);
    }
    if (!rows.length) { list.appendChild(el('span', 'idea-empty', 'Nothing open on watch.')); pendingStrip.appendChild(list); return; }
    rows.forEach(idea => {
      const last = idea.events.at(-1);
      const idea_ = idea.events.find(e => e.type === 'IDEA');
      const when = ist(idea.events[0].at);
      const text = idea_ ? `${kiteName(idea.contract)} · BUY ${idea_.detail.condition || 'above'} ${money(idea_.price)}`
        + (last.type === 'IDEA_EXPIRED' ? ' · expired' : ' · pending') : `${kiteName(idea.contract)} · watch since ${when}`;
      const chip = el('span', `pending-chip ${last.type === 'IDEA_EXPIRED' ? 'is-expired' : idea_ ? 'is-pending' : 'is-watch'}`, text);
      chip.title = (idea.events[0].detail.reasons || idea.reasons || []).join(' · ');
      list.appendChild(chip);
    });
    pendingStrip.appendChild(list);
  }

  function renderColumns(source) {
    renderPending(source);
    pendingSummary.textContent = pendingStrip.querySelector('h3')?.textContent || 'Watchlist & pending setups';
    const all = source.filter(triggered);
    const items = trackedBox.checked ? all : all.filter(notified);
    trackedLabel.lastChild.textContent = ` Untracked (${all.filter(i => !notified(i)).length})`;
    const matches = {ALL: () => true, ACTIVE: active, TARGET: targetHit,
      STOP: i => active(i) && Boolean(quoteState(i).near), CLOSED: i => !active(i)};
    for (const [key, {button, name}] of Object.entries(filterButtons)) {
      const n = items.filter(matches[key]).length;
      button.replaceChildren(el('span', 'kpi-num', String(n)), el('span', 'kpi-label', key === 'ALL' ? 'All · priority view' : name));
      button.classList.add('kpi-card');
      button.classList.toggle('kpi-alert', key === 'STOP' && n > 0);
      button.setAttribute('aria-pressed', String(lifecycleFilter === key));
    }
    const unavailable = items.filter(i => active(i) && !quoteState(i).fresh).length;
    monitorNote.textContent = `Recorded ideas, not broker executions. ${segment === 'FNO'
      ? `CE and PE are bought options. Stop approaching: within ${STOP_NEAR_PERCENT}% above the recorded stop, including breaches; verified live quotes ≤60s only. ${unavailable} active idea(s) lack a current quote.`
      : 'Stock sell ideas are separate from options; review existing holdings, not an instruction to open a short. Current stock quote / stop proximity unavailable.'}`;
    monitorNote.title = monitorNote.textContent;
    monitorNote.textContent = segment === 'FNO'
      ? `Recorded ideas, not broker executions · bought CE/PE only${unavailable ? ` · ${unavailable} without a current quote` : ''} · hover for details`
      : 'Recorded ideas, not broker executions · hover for details';
    const empty = mode !== 'live' ? 'No replay triggers in this segment. Run the replay.'
      : segment === 'STOCK' ? 'No stock triggers in this response. Approaching setups are below.'
        : 'No option triggers in this response. Watchlists and pending ideas are below.';
    columns.dataset.segment = segment;
    columns.dataset.priority = String(lifecycleFilter === 'ALL');
    columns.replaceChildren();
    const selected = items.filter(matches[lifecycleFilter]);
    const groups = lifecycleFilter === 'ALL'
      ? [['Stop approaching', i => active(i) && Boolean(quoteState(i).near)],
        ['Active trades', i => active(i) && !quoteState(i).near && !targetHit(i)],
        ['Target hits', i => targetHit(i) && !(active(i) && quoteState(i).near)],
        ['Other recorded outcomes', i => !active(i) && !targetHit(i)]]
      : [[filterButtons[lifecycleFilter].name, () => true]];
    let shownGroups = 0;
    for (const [name, match] of groups) {
      const rows = selected.filter(match).sort((a, b) => Number(Boolean(quoteState(b).near)) - Number(Boolean(quoteState(a).near))
        || (Date.parse(b.events.at(-1)?.at) || 0) - (Date.parse(a.events.at(-1)?.at) || 0));
      if (!rows.length && (name === 'Other recorded outcomes' || lifecycleFilter === 'ALL')) continue;   // no empty boxes
      shownGroups += 1;
      const group = el('section', 'idea-group');
      group.appendChild(el('h3', null, `${name} · ${rows.length}`));
      const grid = el('div', 'ideas-columns');
      rows.forEach(idea => grid.appendChild(ideaCard(idea)));
      group.appendChild(grid);
      columns.appendChild(group);
      if (!rows.length) {
        const message = name === 'Stop approaching'
          ? 'None verified · stale quotes cannot show proximity'
          : name === 'Active trades' || name === 'Target hits' ? 'None'
          : !items.length ? empty : 'No recorded ideas match this filter.';
        group.appendChild(el('p', 'idea-empty', message));
      }
    }
    if (!shownGroups) columns.appendChild(el('p', 'idea-empty', !items.length ? empty
      : 'No active, stop-approaching or target-hit trades right now.'));
  }

  let lastIdeas = [], lastTop = null;

  function render() {
    for (const [key, button] of Object.entries(segButtons)) {
      button.setAttribute('aria-pressed', String(segment === key));
      const live = lastIdeas.filter(i => ideaSegment(i) === key && triggered(i) && visible(i) && (trackedBox.checked || notified(i)));
      const pending = lastInbox?.pending_by_segment?.[key]
        ?? (lastInbox?.items || []).filter(i => itemSegment(i) === key && i.status === 'PENDING_APPROVAL').length;
      button.querySelector('.segment-count').textContent = `${live.length} live · ${pending} to approve`;
      button.classList.toggle('has-pending', pending > 0);
    }
    const openIds = new Set([...host.querySelectorAll('details.idea-card[open]')].map(d => d.dataset.id));
    charts.forEach(list => list.forEach(chart => chart.remove()));
    charts.clear();
    renderColumns(lastIdeas.filter(i => ideaSegment(i) === segment && visible(i)));
    host.querySelectorAll('details.idea-card').forEach(d => { if (openIds.has(d.dataset.id)) d.open = true; });
    if (lastInbox) renderInbox(lastInbox);
  }

  async function decide(item, action, row, overrideReason = '') {
    try {
    const response = await fetch(`/api/orchestrator/inbox/${encodeURIComponent(item.event_id)}/${action}?mode=${mode}`,
      {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({note: '', override_reason: overrideReason})});
    const data = await window.readMarketJson(response);
    const state = row.querySelector('.inbox-state');
    if (response.ok) {
      // Say what happened: the buttons grey out on success, which alone looked like "nothing happened" (user, 5 Oct).
      const sent = data.forward_status ? ` · ${data.forward_status}` : '';
      const why = item.category === 'PERSONAL_TRADE' ? 'acknowledged — your own position, nothing is sent or traded'
        : mode === 'replay' ? 'recorded — TEST item, never forwarded' : 'recorded — Telegram forwarding is OFF, nothing was sent';
      state.textContent = `✓ ${data.status || action.toUpperCase()}${sent} · ${why}`;
      state.classList.add(action === 'approve' ? 'is-done' : 'is-rejected');
      row.querySelectorAll('.inbox-actions button, .override-box button').forEach(b => b.remove());
      row.querySelector('.override-box')?.remove();
    } else state.textContent = `✗ ${data.detail || `${action} failed (${response.status})`}`;
    } catch (error) {
      row.querySelector('.inbox-state').textContent = `Request failed: ${error.message}. You can retry.`;
    }
  }

  let inboxCategory = 'ALL', inboxOrder = mode === 'replay' ? 'timeline' : 'newest', lastInbox = null;
  const CATEGORIES = [['ALL', 'All'], ['INDEX_PLAN', 'Index plan'], ['WATCHLIST', 'Watchlist'],
    ['OPTION_IDEA', 'Option ideas'], ['STOCK_IDEA', 'Stock ideas'], ['TRADE', 'Trades'], ['PERSONAL_TRADE', 'Personal trades'],
    ['MATCH', 'Matches external']];

  // T-179 approval card: contract, levels, 1-lot risk against the daily loss limit, reasons, invalidation and
  // the idea chart (entry/stop/targets, EMAs, Supertrend), so a pending item can be judged in one look.
  // Decision support only: the numbers come from the recorded idea; nothing here places or sizes an order.
  // Limits come from risk.yaml via /ideas/config (never duplicated here); missing means "not configured".
  let riskLimits = {}, ideasConfigVersion = null, backtestGateConfig = null;
  fetch('/api/orchestrator/ideas/config').then(r => r.ok ? r.json() : null)
    .then(c => { riskLimits = c?.risk_limits || {}; ideasConfigVersion = c?.config_version || null; backtestGateConfig = c?.backtest_gate || null; if (lastInbox) renderInbox(lastInbox); }).catch(() => {});

  // T-225 backtest gate chip: the verdict stored when this event was accepted (never recomputed here). In shadow
  // mode it is shown only: a HOLD card is still pending and approvable exactly as before.
  function backtestGateBlock(item) {
    const v = item.payload?.backtest_gate;
    if (!v || v.verdict === 'N/A') return null;
    const shadow = (v.mode || backtestGateConfig?.mode) !== 'enforce' || v.routing === 'UNCHANGED';
    const box = el('div', `approval-gate gate-${v.verdict === 'ELIGIBLE' ? 'pass' : shadow ? 'na' : 'block'}`);
    const head = el('div', 'idea-row');
    head.appendChild(el('span', 'gate-chip', v.verdict === 'ELIGIBLE' ? 'Backtest gate: ELIGIBLE'
      : `Backtest gate: HOLD — ${v.reason || v.code || 'no reason recorded'}`));
    if (shadow) head.appendChild(el('span', 'gate-config', 'shadow · not enforced'));
    const fmt = n => typeof n === 'number' ? money(n) : '—';
    const cell = v.cell || {};
    const r = v.regime || {};
    const lines = [
      `Backtest gate ${v.verdict} (${v.code || ''}) · mode ${v.mode || '?'} · routing ${v.routing || '?'} · thresholds ${v.thresholds || 'UNCALIBRATED'}`,
      `Layer: ${v.layer || '—'}`,
      `Cell: ${v.symbol || '?'} ${v.family || '?'} ${v.side || '?'} · ${r.regime_key || '—'}${cell.source ? ` · ${cell.source === 'PEER' ? cell.peer_source : 'own trades'}` : ''}`,
      `n ${v.n ?? '—'} · expectancy ${fmt(v.expectancy)}/lot · CI${v.ci_level ? ` ${Math.round(v.ci_level * 100)}%` : ''} [${fmt(v.ci_low)}, ${fmt(v.ci_high)}]`
        + ` · stressed ${fmt(v.stressed_expectancy)} · max DD ${fmt(v.max_dd)} · T1 ${typeof v.t1_rate === 'number' ? `${Math.round(v.t1_rate * 100)}%` : '—'}`
        + ` · wf+ ${v.wf_positive_share ?? '—'}`,
      `Certification: ${v.certification?.verdict || 'none'} · regime as of ${r.as_of_previous_close || '—'}`,
      `Config version ${v.config_version || '—'} (cache ${v.cache_config_version || '—'}, covers to ${v.cache_covered_through || '—'})`,
      `Evaluated ${v.evaluated_at || '—'}; frozen at accept, never recomputed.`];
    if ((v.reasons || []).length > 1) lines.push('', 'All reasons:', ...v.reasons.map(x => `  ${x.code}: ${x.detail}`));
    if (shadow) lines.push('', 'Shadow mode: shown only. Routing, the risk gate and approval are unchanged.');
    box.title = lines.join('\n');
    box.appendChild(head);
    return box;
  }

  // T-181 risk gate (phase 1 annotates, never hides): verdict from the server (risk.yaml), failed checks with
  // value vs limit. Advisory checks (need a live quote) are listed but do not decide the verdict.
  const gateValue = (v, unit) => v == null ? '—' : unit === 'rupees' ? money(v) : unit === 'percent' ? `${v}%`
    : unit === 'ratio' && typeof v === 'number' ? v.toFixed(2) : `${typeof v === 'number' ? v.toLocaleString('en-IN') : v}${unit && unit !== 'IST' ? ` ${unit}` : ''}`;
  function gateBlock(item) {
    const g = item.risk_gate;
    if (!g || g.verdict === 'N/A') return null;
    const box = el('div', `approval-gate gate-${g.verdict === 'BLOCK' ? 'block' : g.verdict === 'PASS' ? 'pass' : 'na'}`);
    const head = el('div', 'idea-row');
    head.appendChild(el('span', 'gate-chip', `Risk gate ${g.verdict}`));
    const checks = g.checks || [];
    const passed = checks.filter(c => c.status === 'PASS');
    if (passed.length) head.appendChild(Object.assign(el('span', 'idea-chip', `${passed.length}/${checks.length} checks pass`),
      {title: passed.map(c => `${c.label}: ${c.reason}`).join('\n')}));
    const versions = [ideasConfigVersion && `ideas ${ideasConfigVersion}`, g.config_source?.version && `risk ${g.config_source.version}`,
      g.config_source?.mode && `mode ${g.config_source.mode}`].filter(Boolean).join(' · ');
    if (versions) head.appendChild(Object.assign(el('span', 'gate-config', versions), {title: 'Config versions this verdict was computed with (config/ideas.yaml, config/risk.yaml idea_gate)'}));
    box.appendChild(head);
    const advisory = new Set(riskLimits.idea_gate?.advisory_checks || []);
    const shown = checks.filter(c => c.status === 'FAIL' || c.status === 'UNAVAILABLE');
    if (shown.length) {
      const ul = el('ul', 'gate-checks');
      shown.forEach(c => {
        const li = el('li', c.non_blocking ? 'is-advisory' : c.status === 'FAIL' ? 'is-fail' : advisory.has(c.name) ? 'is-advisory' : 'is-unavailable',
          `${c.status === 'FAIL' ? '✗' : '?'} ${c.label}: ${c.value != null ? `${gateValue(c.value, c.unit)} vs limit ${gateValue(c.limit, c.unit)} · ` : ''}${c.reason}`);
        if (c.non_blocking) li.title = 'Advisory (risk.yaml idea_gate.non_blocking_checks): shown, never decides the verdict';
        ul.appendChild(li);
      });
      box.appendChild(ul);
    } else if (!checks.length && (g.reasons || []).length) {
      box.appendChild(el('p', 'approval-invalid', g.reasons.join(' · ')));
    }
    return box;
  }
  // T-190 backtest row: precomputed history for this symbol + family (replay_lab/backtest, docs/BACKTEST.md).
  // REAL_OPTION and MODELLED numbers are never mixed; development sessions shown, holdout in the tooltip.
  const BT_LAYER = {'REAL_OPTION|minute': 'Real option 1m', 'MODELLED|5minute': 'Modelled 5m', 'MODELLED|minute': 'Modelled 1m'};
  const btMonth = d => d ? new Date(`${d}T00:00:00`).toLocaleDateString('en-IN', {month: 'short', year: '2-digit'}) : '?';
  const btStats = s => s && s.n ? `n ${s.n} · T1 ${Math.round(s.t1_rate * 100)}% · ${money(s.expectancy_rupees)}/lot` : 'n 0';
  function backtestBlock(item) {
    const b = item.backtest;
    if (!b) return null;
    const box = el('div', 'approval-backtest');
    const key = b.primary || Object.keys(b.layers || {})[0];
    const layer = key ? b.layers[key] : null;
    const mine = layer?.symbol?.development, fam = layer?.universe?.development;
    box.appendChild(el('span', `bt-chip bt-${layer?.layer === 'REAL_OPTION' ? 'real' : layer ? 'model' : 'na'}`,
      layer ? `Backtest · ${BT_LAYER[key] || key}` : 'Backtest'));
    if (!layer) {
      box.appendChild(el('span', 'bt-text', b.reason || 'unavailable'));
      return box;
    }
    const text = mine?.n
      ? `${btMonth(mine.from)}–${btMonth(mine.to)} · ${btStats(mine)} · worst ${money(mine.worst_trade_rupees)}`
      : 'no trades for this symbol';
    const cell = el('span', `bt-text${mine?.n && mine.expectancy_rupees < 0 ? ' is-neg' : ''}`, text);
    box.appendChild(cell);
    if (fam?.n) box.appendChild(el('span', 'bt-family', `all ${b.family?.replaceAll('_', ' ').toLowerCase()} ${b.side}: ${btStats(fam)}`));
    if (b.status === 'STALE') box.appendChild(el('span', 'bt-family', 'stale'));
    const lines = [`${b.symbol} ${b.family} ${b.side} — 1 lot after costs (config/costs.yaml), T1 or stop first,`,
      `ambiguous bars count as stops, horizon ${b.horizon_sessions ?? '?'} sessions. Evidence only; it never approves or blocks.`, ''];
    for (const [k, l] of Object.entries(b.layers || {})) {
      const d = l.symbol?.development, h = l.symbol?.holdout, u = l.universe?.development;
      lines.push(`${BT_LAYER[k] || k}${k === key ? ' (shown)' : ''}: ${l.explain || ''}`);
      lines.push(`  symbol dev  ${d?.n ? `${d.from}..${d.to} ${btStats(d)} · worst ${money(d.worst_trade_rupees)} · worst day ${money(d.worst_day_rupees)} · max DD ${money(d.max_drawdown_rupees)} · T1 in ${d.avg_time_to_t1_minutes ?? '—'} min` : 'n 0'}`);
      lines.push(`  symbol holdout ${h?.n ? `${h.from}..${h.to} ${btStats(h)}` : 'n 0'}`);
      lines.push(`  universe dev ${u?.n ? `${btStats(u)} · worst ${money(u.worst_trade_rupees)}` : 'n 0'}`);
    }
    lines.push('', 'REAL_OPTION = real Kite option candles (live contracts only; Kite keeps no history for expired contracts).',
      'MODELLED = the same entry rules on the underlying over a long period with Black-Scholes premiums (IV proxy) — not real prices.');
    box.title = lines.join('\n');
    return box;
  }
  function approvalBody(row, item) {
    const pay = item.payload || {};
    const idea = lastIdeas.find(i => i.idea_id === pay.idea_id);
    const c = pay.contract || idea?.contract;
    const d = pay.detail || {};
    // Personal trades (T-218): entry is the average price; stop/targets are MIA rule levels from the Tracker.
    const personal = item.category === 'PERSONAL_TRADE';
    const entry = personal ? (pay.avg_price ?? pay.price) : (idea?.entry ?? pay.price);
    const stop = personal ? (pay.current_stop ?? pay.levels?.stop) : (d.stop ?? idea?.stop);
    const targets = personal ? (pay.levels?.targets || []) : (d.targets ?? idea?.targets ?? []);
    const box = el('div', 'approval');
    const head = el('div', 'idea-row');
    if (personal && c?.option_type) head.appendChild(el('span', 'idea-side', `${pay.side || 'BUY'} ${c.option_type} · personal trade`));
    else if (c?.option_type) head.appendChild(el('span', 'idea-side', `BUY ${c.option_type} · ${c.option_type === 'PE' ? 'bearish' : 'bullish'}`));
    else if (pay.side) head.appendChild(el('span', 'idea-side', `${pay.side} · stock`));
    if (!c && !personal && pay.symbol && itemSegment(item) === 'STOCK') head.append(...profileChips(pay.symbol));
    if (c?.tradingsymbol) head.append(el('strong', 'idea-label', kiteName(c) || c.tradingsymbol), ...kiteSymbolBits(c));
    head.appendChild(el('span', 'idea-chip', (pay.event_type || item.category || '').replaceAll('_', ' ')));
    const expiry = kiteExpiry(c?.expiry) || c?.expiry_display;
    if (expiry) head.appendChild(el('span', 'idea-chip', `exp ${expiry}${c.lot_size ? ` · lot ${c.lot_size}` : ''}`));
    box.appendChild(head);
    const gate = gateBlock(item);
    if (gate) box.appendChild(gate);
    const backtest = backtestBlock(item);
    if (backtest) box.appendChild(backtest);
    const backtestGate = backtestGateBlock(item);
    if (backtestGate) box.appendChild(backtestGate);
    const num = v => typeof v === 'number' && Number.isFinite(v);
    if (num(entry) || num(stop) || targets.length) {
      const kpis = el('div', 'idea-kpis');
      const rr = num(entry) && num(stop) && num(targets[0]) && entry !== stop ? Math.abs(targets[0] - entry) / Math.abs(entry - stop) : null;
      const lotRisk = num(entry) && num(stop) && c?.lot_size ? Math.abs(entry - stop) * c.lot_size : null;
      const minRR = riskLimits.min_risk_reward;
      for (const [name, value] of [['Entry', num(entry) ? money(entry) : '—'], ['Stop', num(stop) ? money(stop) : '—'],
        ['Targets', targets.map(money).join(' / ') || '—'], ['Reward : risk', rr ? `${rr.toFixed(2)} (T1)` : '—']]) {
        const cell = el('div', 'idea-kpi');
        cell.append(el('span', 'idea-kpi-label', name), el('span', 'idea-kpi-value', value));
        if (name === 'Reward : risk' && rr && num(minRR) && rr < minRR) {
          cell.classList.add('is-over');
          cell.title = `Below the configured minimum ${minRR} (risk.yaml entry.min_risk_reward)`;
        }
        kpis.appendChild(cell);
      }
      box.appendChild(kpis);
      if (lotRisk != null) {
        const limit = riskLimits.max_daily_loss_rupees;
        const over = num(limit) && lotRisk > limit;
        box.appendChild(el('p', `approval-risk${over || !num(limit) ? ' is-over' : ''}`, `1 lot risks ${money(lotRisk)} to the stop`
          + (num(entry) && c?.lot_size ? ` · capital ${money(entry * c.lot_size)}` : '')
          + (!num(limit) ? ' · daily loss limit not configured'
            : over ? ` · exceeds the ${money(limit)} daily loss limit` : ` · within the ${money(limit)} daily limit`)));
      }
    }
    if (typeof pay.bullish_above === 'number') {   // NIFTY levels plan: which CE / PE each level refers to
      const plan = el('div', 'idea-kpis');
      for (const [side, word, level, path] of [['CE', 'Above', pay.bullish_above, pay.upside], ['PE', 'Below', pay.bearish_below, pay.downside]]) {
        const cell = el('div', 'idea-kpi');
        const k = pay.contracts?.[side];
        cell.append(el('span', 'idea-kpi-label', `${word} ${money(level)} · ${side === 'CE' ? 'bullish' : 'bearish'}`),
          el('span', 'idea-kpi-value', k ? `Watch ${kiteName(k)}` : `${side} not named (rerun replay)`),
          el('span', 'idea-kpi-label', `path ${(path || []).map(v => v.toLocaleString('en-IN')).join(' → ')}${k ? ` · lot ${k.lot_size}` : ''}`));
        if (k?.tradingsymbol) {
          const copy = el('span', 'idea-kpi-label');
          copy.append(...kiteSymbolBits(k));
          cell.appendChild(copy);
        }
        plan.appendChild(cell);
      }
      box.append(plan, el('p', 'approval-invalid', 'A watch, not an entry: the entry alert follows only if the break sustains.'));
    }
    const reasons = d.reasons || idea?.reasons || [];
    if (reasons.length) {
      const ul = el('ul', 'approval-why');
      reasons.slice(0, 5).forEach(r => ul.appendChild(el('li', null, r)));
      box.appendChild(ul);
    }
    if (idea) box.appendChild(el('p', 'approval-invalid', `Invalid if: ${invalidationText(idea)}`));
    const raw = el('details', 'approval-raw');
    raw.append(el('summary', null, 'Notification text'), el('pre', 'inbox-message', item.message));
    row.append(box, raw);
    if (pay.idea_id) {
      const chartIdea = idea || {idea_id: pay.idea_id, kind: pay.kind};
      let drawn = false;
      const draw = () => {   // chart only when the card is open; placed above the notification text
        if (!row.open || drawn) return;
        drawn = true;
        chartBox(row, chartIdea, c ? 'contract' : 'underlying', c ? `${kiteName(c)} · premium` : `${pay.symbol} · price`);
        row.insertBefore(row.lastElementChild, raw);
      };
      row.addEventListener('toggle', draw);
      queueMicrotask(draw);
    }
  }

  function renderInbox(data) {
    lastInbox = data;
    const items = data.items.filter(i => itemSegment(i) === segment);
    // T-198: with idea_gate.mode 'enforce' (risk.yaml) BLOCKed ideas are not pending approval; they sit in their
    // own 'Blocked by risk gate' list and approving one needs a written override reason.
    const enforce = riskLimits?.idea_gate?.mode === 'enforce';
    const gateBlocked = i => enforce && i.status === 'PENDING_APPROVAL' && i.risk_gate?.verdict === 'BLOCK';
    const blockedCount = items.filter(gateBlocked).length;
    // T-225 Batch 3 (risk.yaml backtest_gate.mode 'enforce' only): HELD_BACKTEST items were held before approval;
    // they are never pending and sit in their own 'Held by backtest gate' list with the reason. With the committed
    // shadow config no item has this status, so nothing below changes the inbox.
    const btHeld = i => i.status === 'HELD_BACKTEST';
    const heldCount = items.filter(btHeld).length;
    const pending = Math.max(0, (data.pending_by_segment?.[segment] ?? items.filter(i => i.status === 'PENDING_APPROVAL').length) - blockedCount);
    const controls = el('div', 'inbox-controls');
    CATEGORIES.forEach(([key, text]) => {
      const count = key === 'ALL' ? items.length : key === 'MATCH'
        ? items.filter(i => i.title.includes('matches external')).length
        : items.filter(i => i.category === key).length;
      if (!count && key !== 'ALL') return;
      if (key === 'ALL' && enforce && blockedCount) {
        const chip = el('button', `btn inbox-filter${inboxCategory === 'GATE_BLOCKED' ? ' is-on' : ''}`, `Blocked by risk gate ${blockedCount}`);
        chip.type = 'button';
        chip.title = 'Ideas the risk gate blocks (limits from risk.yaml). Not pending approval; approving one needs a reason.';
        chip.addEventListener('click', () => { inboxCategory = 'GATE_BLOCKED'; renderInbox(lastInbox); });
        controls.appendChild(chip);
      }
      if (key === 'ALL' && heldCount) {
        const chip = el('button', `btn inbox-filter${inboxCategory === 'BT_HELD' ? ' is-on' : ''}`, `Held by backtest gate ${heldCount}`);
        chip.type = 'button';
        chip.title = 'Ideas the backtest gate held before approval (risk.yaml backtest_gate, mode enforce): no regime-matched backtest met the minimums. Not pending; '
          + (backtestGateConfig?.allow_override === true ? 'approving one needs a written reason.' : 'they cannot be approved (allow_override false).');
        chip.addEventListener('click', () => { inboxCategory = 'BT_HELD'; renderInbox(lastInbox); });
        controls.appendChild(chip);
      }
      const chip = el('button', `btn inbox-filter${inboxCategory === key ? ' is-on' : ''}`, `${text} ${count}`);
      chip.type = 'button';
      chip.addEventListener('click', () => { inboxCategory = key; renderInbox(lastInbox); });
      controls.appendChild(chip);
    });
    const order = el('button', 'btn inbox-filter', inboxOrder === 'timeline' ? '↕ Timeline' : '↕ Newest');
    order.type = 'button';
    order.title = inboxOrder === 'timeline' ? 'Ordered by session timeline · click for newest first' : 'Newest first · click for session timeline';
    order.addEventListener('click', () => { inboxOrder = inboxOrder === 'timeline' ? 'newest' : 'timeline'; renderInbox(lastInbox); });
    controls.appendChild(order);
    inbox.replaceChildren(el('h3', null, `${segment === 'STOCK' ? 'Stock' : 'F&O'} approval inbox · ${pending} pending${enforce && blockedCount ? ` · ${blockedCount} blocked by risk gate` : ''}${heldCount ? ` · ${heldCount} held by backtest gate` : ''}`),
      Object.assign(el('p', 'inbox-note', mode === 'replay' ? 'TEST · never forwarded'
        : data.forwarding_enabled ? 'Telegram forwarding ON' : 'Telegram forwarding OFF · approval recorded only'), {
        title: mode === 'replay' ? 'TEST items can be approved for review but are never forwarded to Telegram.'
          : data.forwarding_enabled ? 'Approved items are forwarded to the Telegram notifier.'
            : 'Forwarding is controlled by NOTIFICATION_FORWARDING_ENABLED and is OFF.'}), controls);
    const chosen = items.filter(i => inboxCategory === 'GATE_BLOCKED' ? gateBlocked(i)
      : inboxCategory === 'BT_HELD' ? btHeld(i)
      : gateBlocked(i) || btHeld(i) ? false
        : inboxCategory === 'ALL' || (inboxCategory === 'MATCH' ? i.title.includes('matches external') : i.category === inboxCategory));
    if (!chosen.length) inbox.appendChild(el('p', 'idea-empty', segment === 'STOCK'
      ? 'No stock notifications yet.' : 'No F&O notifications yet.'));
    const stamp = i => i.event_at || i.received_at;
    chosen.sort((a, b) => inboxOrder === 'timeline' ? stamp(a).localeCompare(stamp(b)) : stamp(b).localeCompare(stamp(a)));
    chosen.slice(0, 150).forEach(item => {
      const row = el('details', `inbox-item inbox-${item.status.toLowerCase()}`);
      row.open = item.status === 'PENDING_APPROVAL' && inbox.querySelectorAll('details[open]').length < 3;
      const when = item.event_at ? `${ist(item.event_at)} · ` : '';
      row.append(el('summary', null, `${when}${item.title}`));
      approvalBody(row, item);
      const actions = el('div', 'inbox-actions');
      actions.appendChild(el('span', 'inbox-state', item.status + (item.forward_status ? ` · ${item.forward_status}` : '')));
      if (item.status === 'PENDING_APPROVAL') {
        const blocked = item.risk_gate?.verdict === 'BLOCK';
        const approve = el('button', `btn btn-primary${blocked ? ' gate-override' : ''}`, blocked ? 'Approve anyway' : 'Approve');
        if (blocked) approve.title = `Risk gate BLOCK:\n${(item.risk_gate.reasons || []).join('\n')}`;
        const reject = el('button', 'btn', 'Reject');
        approve.type = reject.type = 'button';
        if (blocked && enforce) {
          approve.textContent = 'Approve anyway…';
          approve.addEventListener('click', () => {
            if (row.querySelector('.override-box')) return;
            const box = el('div', 'override-box');
            const input = el('input');
            input.type = 'text'; input.maxLength = 500; input.placeholder = 'Why approve despite the risk gate? (required)';
            const confirm = el('button', 'btn gate-override', 'Confirm override');
            confirm.type = 'button';
            confirm.addEventListener('click', () => decide(item, 'approve', row, input.value.trim()));
            box.append(input, confirm);
            actions.after(box);
            input.focus();
          });
        } else approve.addEventListener('click', () => decide(item, 'approve', row));
        reject.addEventListener('click', () => decide(item, 'reject', row));
        actions.append(approve, reject);
      } else if (btHeld(item)) {
        const hold = item.payload?.backtest_hold || {};
        actions.appendChild(el('span', 'gate-config', `Held by backtest gate: ${hold.reason || hold.code || 'no reason recorded'}`));
        if (backtestGateConfig?.allow_override === true) {
          const approve = el('button', 'btn btn-primary gate-override', 'Approve anyway…');
          approve.type = 'button';
          approve.addEventListener('click', () => {
            if (row.querySelector('.override-box')) return;
            const box = el('div', 'override-box');
            const input = el('input');
            input.type = 'text'; input.maxLength = 500; input.placeholder = 'Why approve despite the backtest gate? (required)';
            const confirm = el('button', 'btn gate-override', 'Confirm override');
            confirm.type = 'button';
            confirm.addEventListener('click', () => decide(item, 'approve', row, input.value.trim()));
            box.append(input, confirm);
            actions.after(box);
            input.focus();
          });
          actions.appendChild(approve);
        }
      } else if (item.status === 'INFO_ONLY') {
        actions.appendChild(el('span', 'gate-config', 'Information only · not an approvable trade (no backtest yet)'));
      }
      row.appendChild(actions);
      inbox.appendChild(row);
    });
  }

  async function refresh() {
    try {
      testMode = await (await fetch('/api/orchestrator/test-mode')).json();
      if (!testMode.enabled && mode === 'replay') mode = 'live';
      replayBtn.hidden = !testMode.enabled;
      runBtn.hidden = mode !== 'replay' || !testMode.active;
      liveBtn.setAttribute('aria-pressed', String(mode === 'live'));
      replayBtn.setAttribute('aria-pressed', String(mode === 'replay'));
      banner.hidden = mode !== 'replay';
      banner.textContent = `${testMode.label} — signals replayed from Kite historical candles (${(testMode.replay?.default_sessions || []).join(', ')}). Not live recommendations; never forwarded. Disable in ${testMode.settings_file}.`;
      const [ideasResponse, inboxResponse, topResponse] = await Promise.all([
        fetch(`/api/orchestrator/ideas?mode=${mode}&limit=400&notified_only=${!trackedBox.checked}`),
        fetch(`/api/orchestrator/inbox?mode=${mode}&limit=500`),
        mode === 'live' ? fetch('/api/orchestrator/ideas/top?n=10').catch(() => null) : Promise.resolve(null)]);
      const ideas = await ideasResponse.json();
      if (!ideasResponse.ok) throw new Error(ideas.detail || 'Ideas unavailable');
      lastIdeas = ideas.items;
      lastTop = topResponse && topResponse.ok ? await topResponse.json() : null;
      lastInbox = inboxResponse.ok ? await inboxResponse.json() : null;
      if (!lastInbox) inbox.replaceChildren(el('p', 'idea-empty', 'Approval inbox unavailable.'));
      await loadProfiles(stockSymbols());
      render();
      report.replaceChildren();
      if (mode === 'replay') {
        const r = await fetch('/api/orchestrator/replay/ideas/report');
        if (r.ok) {
          const data = await r.json();
          const v = data.validation || {};
          const reproduced = (data.reference_comparison || []).filter(x => x.reproduced).length;
          const fmt = obj => Object.entries(obj || {}).sort(([a], [b]) => a.localeCompare(b)).map(([k, n]) => `${k.replaceAll('_', ' ').toLowerCase()} ${n}`).join(' · ');
          const totalIdeas = Object.values(data.new_ideas_per_session || {}).reduce((a, b) => a + b, 0);
          report.textContent = `Replay ${data.sessions.join(', ')} · ${data.symbols_with_data} stocks · ${totalIdeas} ideas · reference alerts ${reproduced}/${(data.reference_comparison || []).length} reproduced · missed triggers ${(v.missed_triggers || []).length}`;
          report.title = `New ideas per session: ${fmt(data.new_ideas_per_session)}\nOutcomes: ${fmt(data.outcomes)}\nPoint-in-time problems ${(v.point_in_time_and_ordering_problems || []).length} · duplicates ${(v.duplicate_ideas || []).length}`;
        }
      }
    } catch (error) {
      columns.replaceChildren(el('p', 'idea-empty', `Ideas unavailable: ${error.message}. Retry when the service is available.`));
      inbox.replaceChildren(el('p', 'idea-empty', 'Approval inbox unavailable. No approval status is inferred.'));
    }
  }
  refresh();
  setInterval(() => { if (!document.hidden && !host.hidden) refresh(); }, 60000);
})();
