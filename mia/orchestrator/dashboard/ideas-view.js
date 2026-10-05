"use strict";
// T-229 batch 2 (R-074): the Triggered tab shows what the user holds first. One poll of /api/orchestrator/monitor
// (version hash: an unchanged poll does no DOM work) feeds Active trades, Approved - waiting for entry, the approval
// queue and the alerts feed. Rows are keyed and patched in place; order comes from immutable keys (entry time, event
// time), never from P&L, verdict or the last event. MIA's own ideas are paper ideas in a collapsed section below.
// Decision support only: no order buttons; the browser calls same-origin Orchestrator APIs only.
(() => {
  const host = document.getElementById('triggered-ideas');
  if (!host) return;
  let mode = 'live';
  try { mode = localStorage.getItem('ideas-mode') === 'replay' ? 'replay' : 'live'; } catch {}
  let testMode = null;

  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const setText = (node, text, title) => {
    if (node.textContent !== text) node.textContent = text;
    if (title !== undefined && node.title !== title) node.title = title;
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
  const num = v => typeof v === 'number' && Number.isFinite(v);
  const money = v => num(v) ? `₹${v.toLocaleString('en-IN', {maximumFractionDigits: 2})}` : '—';
  const price = v => num(v) ? v.toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2}) : '—';
  const signedMoney = v => num(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}₹${Math.abs(v).toLocaleString('en-IN', {maximumFractionDigits: 0})}` : '—';
  const ist = iso => new Date(iso).toLocaleString('en-IN', {timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false});
  const hhmm = iso => (iso && !Number.isNaN(Date.parse(iso)))
    ? new Date(iso).toLocaleTimeString('en-IN', {timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false}) : '—';
  const words = s => String(s || '').replaceAll('_', ' ');
  // UI preferences only (open/closed sections); never trade or account data.
  const pref = (key, fallback) => { try { const v = localStorage.getItem(key); return v === null ? fallback : v === '1'; } catch { return fallback; } };
  const setPref = (key, on) => { try { localStorage.setItem(key, on ? '1' : '0'); } catch {} };
  // Rows the user opened stay open for this page session (memory only); nothing auto-opens or auto-collapses.
  const openState = new Map();

  // ── header: title, segment, Live / Replay ─────────────────────────────────────────────────────────────────────────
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
  trackedLabel.title = 'Also show MIA paper ideas not yet sent to the Trade Tracker';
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
  shortsBox.addEventListener('change', () => { setPref('ideas-show-shorts', shortsBox.checked); renderIdeas(false); });
  liveBtn.type = replayBtn.type = runBtn.type = 'button';
  toggle.append(liveBtn, replayBtn, runBtn, trackedLabel, shortsLabel);

  // Stocks (cash equity) and F&O (stock and index options) never share a queue or an ideas list.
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
      try { localStorage.setItem('ideas-segment-v2', key); } catch {}
      clearCards();
      renderIdeas(false);
      renderQueue();
      renderCounts();
    });
    segButtons[key] = button;
    segBar.appendChild(button);
  }
  header.append(title, segBar, toggle);
  const ideaSegment = idea => idea.segment || (idea.kind === 'OPTION' ? 'FNO' : 'STOCK');
  const itemSegment = item => item.segment || (item.category === 'STOCK_IDEA' ? 'STOCK' : 'FNO');
  const banner = el('div', 'ideas-banner');
  const report = el('div', 'ideas-report');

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
  const queueSource = () => mode === 'live' ? (monitor?.queue || null) : replayQueue;
  const stockSymbols = () => {
    const q = queueSource();
    return [
      ...lastIdeas.filter(i => i.kind !== 'OPTION').map(i => i.symbol),
      ...['buy', 'sell'].flatMap(key => (lastTop?.stocks?.[key] || []).map(r => r.symbol)),
      ...[...(q?.items || []), ...(q?.blocked || []), ...(q?.held || [])]
        .filter(i => itemSegment(i) === 'STOCK' && !i.payload?.contract).map(i => i.payload?.symbol)];
  };

  // ── monitor DOM ───────────────────────────────────────────────────────────────────────────────────────────────────
  const monitorBox = el('div', 'monitor');
  const sectionHead = (cls, text) => {
    const head = el('div', `mon-head ${cls || ''}`);
    const h = el('h3', null, text);
    const meta = el('span', 'mon-meta');
    head.append(h, meta);
    return {head, h, meta};
  };

  // Active trades: open personal positions (enriched when linked to an approved idea). Never MIA paper ideas.
  const activeSec = el('section', 'mon-section mon-active');
  activeSec.setAttribute('aria-label', 'Active trades');
  const activeH = sectionHead('', 'Active trades');
  const activeNote = el('p', 'mon-note');
  activeNote.hidden = true;
  const tableWrap = el('div', 'mon-table-wrap');
  const table = el('table', 'mon-table');
  const COLS = [['Name', 'col-name'], ['Side', 'col-side'], ['Qty · avg', 'col-qty'], ['LTP', 'col-ltp'], ['P&L', 'col-pnl'],
    ['SL now / trail', 'col-sl'], ['T1 / T2', 'col-tg'], ['Verdict', 'col-verdict'], ['Last alert', 'col-last']];
  const thead = el('thead');
  const headRow = el('tr');
  COLS.forEach(([name, cls]) => headRow.appendChild(el('th', cls, name)));
  thead.appendChild(headRow);
  const tbody = el('tbody');
  table.append(thead, tbody);
  tableWrap.appendChild(table);
  tableWrap.hidden = true;
  activeSec.append(activeH.head, activeNote, tableWrap);

  // Approved - waiting for entry: approved F&O ideas the user has not bought yet ("I took this" / Skip).
  const waitSec = el('section', 'mon-section mon-waiting');
  waitSec.setAttribute('aria-label', 'Approved ideas waiting for entry');
  const waitH = sectionHead('', 'Approved — waiting for entry');
  const waitList = el('div', 'wait-list');
  waitSec.append(waitH.head, waitList);
  waitSec.hidden = true;

  // Approval queue (ideas only, oldest first) and the alerts feed side by side.
  const split = el('div', 'mon-split');
  const queueSec = el('section', 'mon-section mon-queue');
  queueSec.setAttribute('aria-label', 'Approval queue');
  const queueH = sectionHead('', 'Approval queue');
  const queueChips = el('span', 'queue-chips');
  queueH.head.insertBefore(queueChips, queueH.meta);
  const queueNote = el('p', 'mon-note queue-note');
  const queueList = el('div', 'queue-list');
  const queueEmpty = el('p', 'idea-empty', 'Loading approval queue…');
  const blockedBox = el('details', 'queue-sub queue-blocked');
  const blockedSummary = el('summary');
  const blockedList = el('div', 'queue-list');
  blockedBox.append(blockedSummary, blockedList);
  blockedBox.hidden = true;
  const heldBox = el('details', 'queue-sub queue-held');
  const heldSummary = el('summary');
  const heldList = el('div', 'queue-list');
  heldBox.append(heldSummary, heldList);
  heldBox.hidden = true;
  const historyBox = el('details', 'queue-sub queue-history');
  const historySummary = el('summary', null, 'Decided & lapsed (history)');
  const historyList = el('div', 'queue-history-list');
  historyBox.append(historySummary, historyList);
  queueSec.append(queueH.head, queueNote, queueEmpty, queueList, blockedBox, heldBox, historyBox);

  const alertsSec = el('details', 'mon-section mon-alerts');
  alertsSec.open = pref('monitor-alerts-open', true);
  alertsSec.addEventListener('toggle', () => setPref('monitor-alerts-open', alertsSec.open));
  const alertsSummary = el('summary', null, 'Alerts');
  const alertsFeed = el('div', 'alerts-feed');
  alertsFeed.setAttribute('aria-live', 'off');
  const alertsEmpty = el('p', 'idea-empty', 'No alerts yet.');
  alertsFeed.appendChild(alertsEmpty);
  alertsSec.append(alertsSummary, alertsFeed);
  split.append(queueSec, alertsSec);
  const replayOnly = el('p', 'mon-note replay-only', 'TEST / HISTORICAL REPLAY · Active trades, approved-waiting links and alerts are live-only; nothing here can link a position.');
  monitorBox.append(activeSec, waitSec, replayOnly, split);

  // ── MIA ideas (paper) ─────────────────────────────────────────────────────────────────────────────────────────────
  const ideasSec = el('details', 'mon-section mon-ideas');
  ideasSec.open = pref('monitor-ideas-open', false);
  ideasSec.addEventListener('toggle', () => {
    setPref('monitor-ideas-open', ideasSec.open);
    if (ideasSec.open) requestAnimationFrame(() => window.dispatchEvent(new Event('resize')));
  });
  const ideasSummary = el('summary', null, 'MIA ideas (paper)');
  const ideasTools = el('div', 'ideas-tools');
  const historyBtn = el('button', 'btn idea-filter', 'History');
  historyBtn.type = 'button';
  historyBtn.title = 'Closed, target, stop, expired and invalid-contract ideas (with the reason). Hidden from the live list.';
  let showHistory = false;
  historyBtn.setAttribute('aria-pressed', 'false');
  historyBtn.addEventListener('click', () => {
    showHistory = !showHistory;
    historyBtn.setAttribute('aria-pressed', String(showHistory));
    historyGroup.hidden = !showHistory;
  });
  const monitorNote = el('p', 'ideas-monitor-note');
  ideasTools.append(historyBtn, monitorNote);
  const pendingDetails = el('details', 'ideas-watch-details');
  const pendingSummary = el('summary', null, 'Watchlist & pending setups');
  const pendingStrip = el('div', 'ideas-pending');
  pendingDetails.append(pendingSummary, pendingStrip);
  pendingDetails.open = pref('ideas-watch-open', false);
  pendingDetails.addEventListener('toggle', () => setPref('ideas-watch-open', pendingDetails.open));
  const liveGroup = el('section', 'idea-group');
  const liveHead = el('h3', null, 'Triggered (paper)');
  const liveGrid = el('div', 'ideas-columns');
  const liveEmpty = el('p', 'idea-empty');
  liveGroup.append(liveHead, liveEmpty, liveGrid);
  const historyGroup = el('section', 'idea-group idea-history');
  const historyHead = el('h3', null, 'History (paper)');
  const historyGrid = el('div', 'ideas-columns');
  const historyEmpty = el('p', 'idea-empty');
  historyGroup.append(historyHead, historyEmpty, historyGrid);
  historyGroup.hidden = true;
  ideasSec.append(ideasSummary, ideasTools, pendingDetails, liveGroup, historyGroup);

  host.replaceChildren(header, banner, monitorBox, ideasSec, report);

  // ── charts: created once, data updated in place; removed only with their row/card or on a mode switch ────────────
  function chartBox(container, idea, instrument, caption, before = null) {
    const chartMode = mode;
    const box = el('figure', 'idea-chart');
    const cap = el('figcaption', null, caption);
    const area = el('div', 'idea-chart-area');
    const status = el('div', 'idea-chart-status', 'Loading chart…');
    box.append(cap, area, status);
    container.insertBefore(box, before && before.parentNode === container ? before : null);
    const handle = {box, chart: null, series: null, vwap: null, overlays: null, lines: [], busy: false, removed: false};
    handle.remove = () => {
      handle.removed = true;
      if (handle.chart) { try { handle.chart.remove(); } catch {} handle.chart = null; }
      box.remove();
    };
    handle.reload = async () => {
      if (handle.busy || handle.removed) return;
      handle.busy = true;
      try {
        const response = await fetch(`/api/orchestrator/ideas/${encodeURIComponent(idea.idea_id)}/chart?mode=${chartMode}&instrument=${instrument}&timeframe=${instrument === 'contract' ? '5m' : '15m'}`);
        const data = await window.readMarketJson(response);
        if (handle.removed || !box.isConnected || chartMode !== mode) return;
        if (!response.ok) throw new Error(data.detail || 'unavailable');
        if (!window.LightweightCharts) throw new Error('chart library unavailable');
        const first = !handle.chart;
        if (first) {
          handle.chart = LightweightCharts.createChart(area, {height: 260, autoSize: true,
            layout: {background: {color: '#13131e'}, textColor: '#dce6f2'},
            grid: {vertLines: {color: '#263044'}, horzLines: {color: '#263044'}},
            timeScale: {timeVisible: true, secondsVisible: false, tickMarkFormatter: window.MIA_IST.tick},
            localization: {locale: 'en-IN', timeFormatter: t => new Date(Number(t) * 1000).toLocaleString('en-IN', {timeZone: 'Asia/Kolkata', hour12: false})}});
          handle.series = handle.chart.addCandlestickSeries();
          handle.vwap = handle.chart.addLineSeries({color: '#ffffff', lineWidth: 1, priceLineVisible: false, lastValueVisible: false});
          handle.overlays = window.MIA_OVERLAYS.add(handle.chart, [], box);   // EMA 7/9/20/50/100 + Supertrend legend
        }
        handle.series.setData(data.candles);
        handle.vwap.setData(data.vwap);
        window.MIA_OVERLAYS.update(handle.overlays, data.candles);
        handle.lines.forEach(line => { try { handle.series.removePriceLine(line); } catch {} });
        handle.lines = [];
        const levels = data.premium_levels || data.price_levels || {};
        Object.entries(levels).forEach(([key, value]) => {
          if (num(value)) handle.lines.push(handle.series.createPriceLine({price: value, lineWidth: 2,
            color: ['trailing_stop', 'current_stop'].includes(key) ? '#f59e0b' : key.includes('stop') ? '#ef4444'
              : key === 'initial_target' ? '#64748b' : key.includes('target') ? '#22c55e' : '#38bdf8',
            title: key.replaceAll('_', ' ').toUpperCase(), axisLabelVisible: true}));
        });
        if (instrument === 'underlying' && num(idea.underlying_invalidation)) handle.lines.push(handle.series.createPriceLine({
          price: idea.underlying_invalidation, color: '#f59e0b', lineWidth: 2, lineStyle: 2, title: 'INVALIDATION', axisLabelVisible: true}));
        handle.series.setMarkers(window.MIA_OVERLAYS.markers(data.markers));   // entry ▲ / stop, target, exit ▼
        if (first) handle.chart.timeScale().fitContent();
        status.textContent = `${data.mode === 'REPLAY' ? 'TEST / HISTORICAL REPLAY · ' : ''}${data.timeframe} closed candles · ${data.price_axis === 'OPTION_PREMIUM' ? 'option premium axis' : 'underlying price axis'}`;
      } catch (error) { status.textContent = `Chart unavailable: ${error.message}`; }
      finally { handle.busy = false; }
    };
    handle.reload();
    return handle;
  }
  const dropCharts = list => { (list || []).forEach(h => h.remove()); if (list) list.length = 0; };

  // ── MIA paper idea cards ──────────────────────────────────────────────────────────────────────────────────────────
  function stockShort(idea) { return ideaSegment(idea) === 'STOCK' && side(idea) === 'SELL'; }
  function visible(idea) { return shortsBox.checked || !stockShort(idea); }
  function side(idea) { return idea.kind === 'OPTION' ? 'BUY' : (idea.side || 'UNKNOWN'); }
  const targetHit = idea => (idea.events || []).some(e => /^TARGET(?:_\d+)?_HIT$/.test(e.type));
  const triggered = idea => (idea.events || []).some(e => e.type === 'ACTIVATED' || e.type === 'NEW_IDEA');
  // Mirrors /ideas?notified_only: an inbox event is not proof of Telegram delivery.
  const notified = idea => idea.notify !== false && (idea.events || []).some(e => !(idea.silent_events || []).includes(e.event_id));
  const NOT_LIVE = new Set(['EXPIRED', 'INVALID_CONTRACT']);

  function identityText(idea) {
    const c = idea.contract;
    if (c) return `NFO:${c.tradingsymbol} · underlying ${c.underlying} · expiry ${c.expiry_display} · strike ${c.strike_display} · ${c.option_type} · lot ${c.lot_size}`;
    return `NSE:${idea.symbol} · cash equity · ${idea.horizon === 'SHORT_TERM' ? 'Short Term (1-3 months)' : 'Flash Trade (0-10 days)'}`;
  }
  function invalidationText(idea) {
    if (idea.kind === 'OPTION') {
      const pe = idea.contract?.option_type === 'PE';
      const initial = idea.events?.[0]?.detail?.stop ?? idea.stop;
      return `${idea.symbol} trading ${pe ? 'back above' : 'back below'} ${money(idea.underlying_invalidation)}, or the premium falling to the stop ${money(initial)}. After Target 1 the stop moves to cost; after Target 2 to Target 1.`;
    }
    return `${idea.side === 'BUY' ? 'A trade below' : 'A trade above'} ${money(idea.stop)} (current stop). A flash trade converts to Short Term only while the daily trend holds; the flash loss is then recorded.`;
  }
  const cardSig = idea => JSON.stringify([idea.status, idea.stored_status, idea.contract_state, idea.contract_reason,
    (idea.events || []).length, idea.events?.at(-1)?.event_id, idea.stop, idea.targets, idea.approval, notified(idea), idea.score]);

  function cardSummary(idea) {
    const last = idea.events.at(-1);
    const label = idea.contract ? kiteName(idea.contract) : idea.symbol;
    const summary = el('summary');
    const optionType = idea.contract?.option_type;
    const action = idea.kind === 'OPTION' ? (['CE', 'PE'].includes(optionType)
      ? `BUY ${optionType} · ${optionType === 'PE' ? 'bearish' : 'bullish'}` : 'Option type unavailable')
      : side(idea) === 'BUY' ? 'BUY · stock' : side(idea) === 'SELL' ? 'SELL · stock idea' : 'Stock side unavailable';
    const head = el('div', 'idea-row idea-head-row');
    head.append(el('span', 'idea-side', action), el('strong', 'idea-label', label), ...kiteSymbolBits(idea.contract));
    const chips = el('div', 'idea-row idea-chips');
    chips.append(el('span', 'idea-chip idea-paper', 'PAPER · not your trade'),
      el('span', 'idea-status', `${idea.status}${last?.type ? ` · ${words(last.type)}` : ''}`),
      el('span', `idea-notify ${notified(idea) ? 'is-notified' : 'is-tracked'}`, notified(idea) ? 'INBOX EVENT' : 'TRACKED ONLY'));
    if (NOT_LIVE.has(idea.status) || NOT_LIVE.has(idea.contract_state)) {
      chips.appendChild(Object.assign(el('span', 'idea-chip is-invalid', `contract ${words(idea.contract_state || idea.status).toLowerCase()}`),
        {title: idea.contract_reason || 'Contract no longer listed'}));
    } else if (idea.contract_state === 'UNVERIFIED') {
      chips.appendChild(Object.assign(el('span', 'idea-chip is-unverified', 'contract not verified'),
        {title: idea.contract_reason || 'Instrument list unavailable (no Kite session)'}));
    }
    const ap = idea.approval || {};
    if (ap.link_state) chips.appendChild(el('span', 'idea-chip', `approved · ${words(ap.link_state).toLowerCase()}`));
    else if (ap.inbox_status && ap.inbox_status !== 'PENDING_APPROVAL') chips.appendChild(el('span', 'idea-chip', words(ap.inbox_status).toLowerCase()));
    if (idea.horizon) chips.appendChild(el('span', 'idea-chip', words(idea.horizon)));
    if (idea.kind !== 'OPTION') chips.append(...profileChips(idea.symbol));
    if (targetHit(idea) && !/^TARGET(?:_\d+)?_HIT$/.test(last?.type || '')) {
      const target = idea.events.filter(e => /^TARGET(?:_\d+)?_HIT$/.test(e.type)).at(-1);
      chips.appendChild(el('span', 'idea-target', `Recorded ${words(target.type)}`));
    }
    chips.appendChild(el('span', 'idea-when', `Triggered ${ist(idea.entry_at)}`));
    const kpis = el('div', 'idea-kpis');
    for (const [name, value] of [['Entry', money(idea.entry)], ['Stop', money(idea.stop)],
      ['Targets', (idea.targets || []).map(money).join(' / ') || '—'], ['Score', idea.score != null ? String(idea.score) : '—']]) {
      const cell = el('div', 'idea-kpi');
      cell.append(el('span', 'idea-kpi-label', name), el('span', 'idea-kpi-value', value));
      kpis.appendChild(cell);
    }
    summary.append(head, chips, kpis, el('div', 'idea-expand', 'Evidence, lifecycle & charts ›'));
    return summary;
  }
  function cardInfo(idea) {
    const info = el('div', 'idea-info');
    const identity = el('p', 'idea-identity', `Instrument: ${identityText(idea)}`);
    const opened = idea.events[0]?.detail || {};
    const initialStop = opened.stop ?? idea.stop;
    const stopText = initialStop === idea.stop ? money(idea.stop) : `${money(initialStop)} (now ${money(idea.stop)})`;
    const targets = (idea.horizon === 'SHORT_TERM' && opened.targets) ? `${opened.targets.map(money).join(' / ')} → revised ${idea.targets.map(money).join(' / ')}` : (idea.targets || []).map(money).join(' / ');
    const levels = el('p', 'idea-levels', `Entry ${money(idea.entry)} · Stop ${stopText} · Target${(idea.targets || []).length > 1 ? 's' : ''} ${targets}`);
    const why = el('div', 'idea-commentary');
    if (NOT_LIVE.has(idea.status)) why.appendChild(el('p', 'approval-invalid', `Not live: ${idea.contract_reason || words(idea.status).toLowerCase()} (stored status ${idea.stored_status || '—'}).`));
    why.append(el('h4', null, 'Why it triggered'));
    const reasons = el('ul');
    (idea.events[0]?.detail?.reasons || idea.reasons || []).forEach(r => reasons.appendChild(el('li', null, r)));
    why.append(reasons, el('h4', null, 'What invalidates it'), el('p', null, invalidationText(idea)), el('h4', null, 'Lifecycle'));
    const timeline = el('ol', 'idea-timeline');
    idea.events.forEach(e => timeline.appendChild(el('li', null, `${ist(e.at)} · ${words(e.type)} at ${money(e.price)}`)));
    why.appendChild(timeline);
    info.append(identity, levels, why);
    return info;
  }
  const cards = new Map();   // idea_id -> {node, summary, info, chartsBox, charts, sig, idea}
  function createCard(idea) {
    const node = el('details');
    node.dataset.id = idea.idea_id;
    const entry = {node, summary: null, info: null, charts: [], sig: null, idea};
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
        const lines = [`Outcome ${words(r.outcome)}${r.result_pct != null ? ` (${pct(r.result_pct)})` : ''}`,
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
    entry.review = review;
    entry.chartsBox = el('div', 'idea-charts');
    node.append(review, entry.chartsBox);
    node.addEventListener('toggle', () => {
      openState.set(`idea:${idea.idea_id}`, node.open);
      if (!node.open || entry.charts.length) return;
      const current = entry.idea;
      if (current.kind === 'OPTION' && current.contract) {
        entry.charts.push(chartBox(entry.chartsBox, current, 'contract', `Option premium · NFO:${current.contract.tradingsymbol} (${kiteName(current.contract)}) · 5m`));
        entry.charts.push(chartBox(entry.chartsBox, current, 'underlying', `Underlying · NSE:${current.symbol} · 15m · invalidation ${money(current.underlying_invalidation)}`));
      } else {
        entry.charts.push(chartBox(entry.chartsBox, current, 'underlying', `Equity · NSE:${current.symbol} · 15m`));
      }
    });
    fillCard(entry, idea);
    if (openState.get(`idea:${idea.idea_id}`)) node.open = true;
    cards.set(idea.idea_id, entry);
    return entry;
  }
  function fillCard(entry, idea) {
    entry.idea = idea;
    entry.sig = cardSig(idea);
    entry.node.className = `idea-card idea-${side(idea).toLowerCase()} idea-${String(idea.status).toLowerCase()}${idea.contract?.option_type === 'PE' ? ' idea-put' : ''}`;
    const summary = cardSummary(idea), info = cardInfo(idea);
    if (entry.summary) entry.summary.replaceWith(summary); else entry.node.prepend(summary);
    if (entry.info) entry.info.replaceWith(info); else summary.after(info);
    entry.summary = summary;
    entry.info = info;
  }
  function clearCards() {
    cards.forEach(entry => { dropCharts(entry.charts); entry.node.remove(); });
    cards.clear();
  }
  function placeCards(grid, list, reloadCharts) {
    let anchor = null;
    for (const idea of list) {
      let entry = cards.get(idea.idea_id);
      if (!entry) entry = createCard(idea);
      else if (entry.sig !== cardSig(idea)) {
        fillCard(entry, idea);
        if (entry.node.open) entry.charts.forEach(h => h.reload());
      } else if (reloadCharts && entry.node.open && mode === 'live' && idea.status === 'ACTIVE') entry.charts.forEach(h => h.reload());
      const next = anchor ? anchor.nextSibling : grid.firstChild;
      if (next !== entry.node) grid.insertBefore(entry.node, next);
      anchor = entry.node;
    }
  }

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
    // Expired by time or by contract (T-229): never shown as live; listed behind a button with the reason.
    const isExpired = i => i.events.at(-1)?.type === 'IDEA_EXPIRED' || NOT_LIVE.has(i.status);
    const expired = all_.filter(isExpired);
    const rows = showExpired ? all_ : all_.filter(i => !isExpired(i));
    pendingStrip.replaceChildren(el('h3', null, `F&O watchlist & pending ideas (paper) · ${all_.length - expired.length} open${expired.length ? ` · ${expired.length} expired` : ''}`));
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
      const gone = isExpired(idea);
      const why = NOT_LIVE.has(idea.status) ? ` · ${(idea.contract_reason || words(idea.status)).toLowerCase()}` : gone ? ' · expired' : ' · pending';
      const text = idea_ ? `${kiteName(idea.contract)} · BUY ${idea_.detail?.condition || 'above'} ${money(idea_.price)}${why}`
        : `${kiteName(idea.contract)} · watch since ${when}${gone ? why : ''}`;
      const chip = el('span', `pending-chip ${gone ? 'is-expired' : idea_ ? 'is-pending' : 'is-watch'}`, text);
      chip.title = (idea.events[0].detail?.reasons || idea.reasons || []).join(' · ') + (last ? ` · last ${words(last.type)}` : '');
      list.appendChild(chip);
    });
    pendingStrip.appendChild(list);
  }

  let lastIdeas = [], lastTop = null;
  function ideaLists() {
    const source = lastIdeas.filter(i => ideaSegment(i) === segment && visible(i));
    const all = source.filter(triggered);
    const trig = trackedBox.checked ? all : all.filter(notified);
    const byEntry = (a, b) => (Date.parse(a.entry_at) || 0) - (Date.parse(b.entry_at) || 0) || String(a.idea_id).localeCompare(String(b.idea_id));
    return {source, all, live: trig.filter(i => i.status === 'ACTIVE').sort(byEntry), history: trig.filter(i => i.status !== 'ACTIVE').sort(byEntry)};
  }
  function renderIdeas(reloadCharts) {
    const {source, all, live, history} = ideaLists();
    renderPending(source);
    pendingSummary.textContent = pendingStrip.querySelector('h3')?.textContent || 'Watchlist & pending setups';
    setText(trackedLabel.lastChild, ` Untracked (${all.filter(i => !notified(i)).length})`);
    setText(ideasSummary, `MIA ideas (paper) · ${live.length} open · ${history.length} in history — MIA's recorded rule ideas, not your trades`);
    setText(liveHead, `Triggered (paper) · ${live.length} · fixed order by trigger time`);
    setText(historyHead, `History (paper) · ${history.length} · closed, target, stop, expired or invalid contract`);
    setText(historyBtn, `History (${history.length})`);
    monitorNote.title = `Recorded ideas, not broker executions. ${segment === 'FNO' ? 'CE and PE are bought options.' : 'Stock sell ideas are separate from options; review existing holdings, not an instruction to open a short.'}`
      + ' Ideas on an expired or unlisted contract leave the live list (shown in History with the reason).';
    setText(monitorNote, 'Recorded ideas, not broker executions · hover for details');
    const wanted = new Set([...live, ...history].map(i => i.idea_id));
    cards.forEach((entry, id) => { if (!wanted.has(id)) { dropCharts(entry.charts); entry.node.remove(); cards.delete(id); } });
    placeCards(liveGrid, live, reloadCharts);
    placeCards(historyGrid, history, false);
    const empty = mode !== 'live' ? 'No replay triggers in this segment. Run the replay.'
      : segment === 'STOCK' ? 'No open stock paper ideas.' : 'No open option paper ideas.';
    setText(liveEmpty, empty);
    liveEmpty.hidden = live.length > 0;
    setText(historyEmpty, 'No paper ideas in history.');
    historyEmpty.hidden = history.length > 0;
    renderCounts();
  }

  // ── approval queue ────────────────────────────────────────────────────────────────────────────────────────────────
  // Limits come from risk.yaml via /ideas/config (never duplicated here); missing means "not configured".
  let riskLimits = {}, ideasConfigVersion = null, backtestGateConfig = null;
  fetch('/api/orchestrator/ideas/config').then(r => r.ok ? r.json() : null)
    .then(c => { riskLimits = c?.risk_limits || {}; ideasConfigVersion = c?.config_version || null; backtestGateConfig = c?.backtest_gate || null; renderQueue(true); }).catch(() => {});
  const enforce = () => riskLimits?.idea_gate?.mode === 'enforce';

  // T-225 backtest gate chip: the verdict stored when this event was accepted (never recomputed here). In shadow
  // mode it is shown only: a HOLD card is still pending and approvable exactly as before.
  const btShadow = v => (v.mode || backtestGateConfig?.mode) !== 'enforce' || v.routing === 'UNCHANGED';
  function backtestGateBlock(item) {
    const v = item.payload?.backtest_gate;
    if (!v || v.verdict === 'N/A') return null;
    const shadow = btShadow(v);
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

  // T-181 / T-198 risk gate: verdict from the server (risk.yaml), failed checks with value vs limit. Advisory checks
  // (need a live quote) are listed but do not decide the verdict.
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
    box.appendChild(el('span', `bt-text${mine?.n && mine.expectancy_rupees < 0 ? ' is-neg' : ''}`, text));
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
  // The numbers a queue row shows on its one line and on the expanded card (recorded idea; nothing sized or placed).
  function itemLevels(item) {
    const pay = item.payload || {};
    const idea = lastIdeas.find(i => i.idea_id === pay.idea_id);
    const c = pay.contract || idea?.contract;
    const d = pay.detail || {};
    const entry = idea?.entry ?? pay.price;
    const stop = d.stop ?? idea?.stop;
    const targets = d.targets ?? idea?.targets ?? [];
    const rr = num(entry) && num(stop) && num(targets[0]) && entry !== stop ? Math.abs(targets[0] - entry) / Math.abs(entry - stop) : null;
    return {pay, idea, c, d, entry, stop, targets, rr};
  }
  // T-179 approval card: contract, levels, 1-lot risk against the daily loss limit, reasons, invalidation and the
  // idea chart. Built only when the row is opened.
  function approvalBody(row, item, handles) {
    const {pay, idea, c, d, entry, stop, targets, rr} = itemLevels(item);
    const box = el('div', 'approval');
    const head = el('div', 'idea-row');
    if (c?.option_type) head.appendChild(el('span', 'idea-side', `BUY ${c.option_type} · ${c.option_type === 'PE' ? 'bearish' : 'bullish'}`));
    else if (pay.side) head.appendChild(el('span', 'idea-side', `${pay.side} · stock`));
    if (!c && pay.symbol && itemSegment(item) === 'STOCK') head.append(...profileChips(pay.symbol));
    if (c?.tradingsymbol) head.append(el('strong', 'idea-label', kiteName(c) || c.tradingsymbol));
    head.appendChild(el('span', 'idea-chip', words(pay.event_type || item.category)));
    const expiry = kiteExpiry(c?.expiry) || c?.expiry_display;
    if (expiry) head.appendChild(el('span', 'idea-chip', `exp ${expiry}${c.lot_size ? ` · lot ${c.lot_size}` : ''}`));
    if (item.contract_state && item.contract_state !== 'VALID') head.appendChild(el('span', `idea-chip ${item.contract_state === 'UNVERIFIED' ? 'is-unverified' : 'is-invalid'}`,
      item.contract_state === 'UNVERIFIED' ? 'contract not verified' : `contract ${words(item.contract_state).toLowerCase()}`));
    box.appendChild(head);
    const gate = gateBlock(item);
    if (gate) box.appendChild(gate);
    const backtest = backtestBlock(item);
    if (backtest) box.appendChild(backtest);
    const backtestGate = backtestGateBlock(item);
    if (backtestGate) box.appendChild(backtestGate);
    if (num(entry) || num(stop) || targets.length) {
      const kpis = el('div', 'idea-kpis');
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
      for (const [optSide, word, level, path] of [['CE', 'Above', pay.bullish_above, pay.upside], ['PE', 'Below', pay.bearish_below, pay.downside]]) {
        const cell = el('div', 'idea-kpi');
        const k = pay.contracts?.[optSide];
        cell.append(el('span', 'idea-kpi-label', `${word} ${money(level)} · ${optSide === 'CE' ? 'bullish' : 'bearish'}`),
          el('span', 'idea-kpi-value', k ? `Watch ${kiteName(k)}` : `${optSide} not named (rerun replay)`),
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
      handles.push(chartBox(row, chartIdea, c ? 'contract' : 'underlying', c ? `${kiteName(c)} · premium` : `${pay.symbol} · price`, raw));
    }
  }

  const queueRows = new Map();   // event_id -> {row, summary, state, sig, charts, built, done, list}
  let queueLoaded = false;
  const queueSig = (item, kind) => JSON.stringify([kind, item.status, item.title, item.contract_state, item.risk_gate?.verdict,
    (item.risk_gate?.reasons || []).join('|'), item.payload?.backtest_gate?.verdict, item.payload?.backtest_hold?.code,
    item.payload?.event_type, item.payload?.price, item.payload?.detail?.stop, item.payload?.detail?.targets]);

  function overrideBox(entry, item, label) {
    if (entry.row.querySelector('.override-box')) return;
    const box = el('div', 'override-box');
    const input = el('input');
    input.type = 'text'; input.maxLength = 500; input.placeholder = `Why approve despite the ${label}? (required)`;
    const confirm = el('button', 'btn gate-override', 'Confirm override');
    confirm.type = 'button';
    confirm.disabled = true;   // a reason is required: enabled only once one is typed (the server also checks)
    input.addEventListener('input', () => { confirm.disabled = !input.value.trim(); });
    confirm.addEventListener('click', () => { if (input.value.trim()) decide(item, 'approve', entry, input.value.trim()); });
    box.append(input, confirm);
    entry.row.open = true;
    entry.summary.after(box);
    input.focus();
  }
  function queueSummary(entry, item, kind) {
    const {pay, c, entry: entryPrice, stop, targets, rr} = itemLevels(item);
    const s = entry.summary;
    const parts = [el('span', 'q-time', hhmm(item.event_at || item.received_at))];
    const name = el('strong', 'q-name', (c && (kiteName(c) || c.tradingsymbol)) || pay.symbol || item.symbol || item.title);
    name.title = item.title || '';
    parts.push(name);
    if (c?.tradingsymbol) parts.push(...kiteSymbolBits(c));
    const sideText = c?.option_type ? `BUY ${c.option_type}` : pay.side ? `${pay.side} stock` : words(item.category).toLowerCase();
    parts.push(el('span', `q-side${c?.option_type === 'PE' ? ' is-pe' : ''}`, sideText));
    if (pay.event_type) parts.push(el('span', 'idea-chip', words(pay.event_type)));
    const lv = [num(entryPrice) && `E ${price(entryPrice)}`, num(stop) && `SL ${price(stop)}`, num(targets[0]) && `T1 ${price(targets[0])}`].filter(Boolean).join(' · ');
    if (lv) parts.push(el('span', 'q-levels', lv));
    if (rr) {
      const minRR = riskLimits.min_risk_reward;
      const low = num(minRR) && rr < minRR;
      parts.push(Object.assign(el('span', `q-rr${low ? ' is-over' : ''}`, `R:R ${rr.toFixed(2)}`),
        {title: low ? `Below the configured minimum ${minRR} (risk.yaml entry.min_risk_reward)` : 'Reward to risk at Target 1'}));
    }
    const g = item.risk_gate;
    if (g && g.verdict !== 'N/A') {
      const failed = (g.checks || []).filter(x => x.status === 'FAIL').map(x => `✗ ${x.label}: ${x.reason}`);
      parts.push(Object.assign(el('span', `q-gate gate-${g.verdict === 'BLOCK' ? 'block' : g.verdict === 'PASS' ? 'pass' : 'na'}`, `Risk ${g.verdict}`),
        {title: [...failed, ...(failed.length ? [] : g.reasons || [])].join('\n') || `Risk gate ${g.verdict}`}));
    }
    const v = pay.backtest_gate;
    if (v && v.verdict !== 'N/A') {
      const shadow = btShadow(v);
      parts.push(Object.assign(el('span', `q-gate gate-${v.verdict === 'ELIGIBLE' ? 'pass' : shadow ? 'na' : 'block'}`,
        `BT ${v.verdict}${shadow ? ' · shadow' : ''}`), {title: `Backtest gate ${v.verdict}: ${v.reason || v.code || 'no reason recorded'}`}));
    }
    if (kind === 'held') {
      const hold = pay.backtest_hold || {};
      parts.push(Object.assign(el('span', 'q-gate gate-block', 'HELD'), {title: `Held by backtest gate: ${hold.reason || hold.code || 'no reason recorded'}`}));
    }
    if (item.contract_state && item.contract_state !== 'VALID') {
      parts.push(Object.assign(el('span', `idea-chip ${item.contract_state === 'UNVERIFIED' ? 'is-unverified' : 'is-invalid'}`,
        item.contract_state === 'UNVERIFIED' ? 'contract not verified' : `contract ${words(item.contract_state).toLowerCase()}`),
      {title: item.contract_state === 'UNVERIFIED' ? 'Instrument list unavailable (no Kite session): not verified, not assumed valid' : ''}));
    }
    if (mode === 'replay') parts.push(el('span', 'idea-chip is-test', 'TEST'));
    const actions = el('span', 'q-actions');
    if (!entry.done && item.status === 'PENDING_APPROVAL') {
      const blocked = item.risk_gate?.verdict === 'BLOCK';
      const approve = el('button', `btn btn-primary${blocked ? ' gate-override' : ''}`, blocked && enforce() ? 'Approve anyway…' : blocked ? 'Approve anyway' : 'Approve');
      if (blocked) approve.title = `Risk gate BLOCK:\n${(item.risk_gate.reasons || []).join('\n')}`;
      const reject = el('button', 'btn', 'Reject');
      approve.type = reject.type = 'button';
      approve.addEventListener('click', event => {
        event.preventDefault(); event.stopPropagation();
        if (blocked && enforce()) overrideBox(entry, item, 'risk gate'); else decide(item, 'approve', entry);
      });
      reject.addEventListener('click', event => { event.preventDefault(); event.stopPropagation(); decide(item, 'reject', entry); });
      actions.append(approve, reject);
    } else if (!entry.done && kind === 'held' && backtestGateConfig?.allow_override === true) {
      const approve = el('button', 'btn btn-primary gate-override', 'Approve anyway…');
      approve.type = 'button';
      approve.addEventListener('click', event => { event.preventDefault(); event.stopPropagation(); overrideBox(entry, item, 'backtest gate'); });
      actions.appendChild(approve);
    }
    actions.appendChild(entry.state);
    parts.push(actions);
    s.replaceChildren(...parts);
  }
  function makeQueueRow(item, kind) {
    const row = el('details', 'inbox-item queue-row');
    const summary = el('summary');
    row.appendChild(summary);
    const entry = {row, summary, state: el('span', 'inbox-state'), sig: null, charts: [], built: false, done: false, item};
    row.dataset.key = item.event_id;
    row.addEventListener('toggle', () => {
      openState.set(`queue:${item.event_id}`, row.open);
      if (row.open && !entry.built) {
        entry.built = true;
        approvalBody(row, entry.item, entry.charts);
      }
    });
    if (openState.get(`queue:${item.event_id}`)) row.open = true;
    queueRows.set(item.event_id, entry);
    return entry;
  }
  function patchQueueList(list, items, kind) {
    let anchor = null;
    for (const item of items) {
      let entry = queueRows.get(item.event_id);
      const fresh = !entry;
      if (!entry) entry = makeQueueRow(item, kind);
      const sig = queueSig(item, kind);
      if (entry.sig !== sig) {
        entry.item = item;
        entry.sig = sig;
        queueSummary(entry, item, kind);
        if (entry.built && !entry.row.open) {   // stale card body: rebuilt the next time it is opened
          dropCharts(entry.charts);
          [...entry.row.children].forEach(child => { if (child !== entry.summary) child.remove(); });
          entry.built = false;
        }
      }
      entry.row.classList.toggle('is-blocked', kind === 'blocked');
      const next = anchor ? anchor.nextSibling : list.firstChild;
      if (next !== entry.row) list.insertBefore(entry.row, next);
      anchor = entry.row;
      if (fresh && queueLoaded) {   // a new pending row is highlighted, never auto-opened
        entry.row.classList.add('is-new');
        setTimeout(() => entry.row.classList.remove('is-new'), 10000);
      }
    }
  }
  function renderQueue(force = false) {
    const src = queueSource();
    queueH.h.textContent = `${segment === 'STOCK' ? 'Stock' : 'F&O'} approval queue`;
    if (!src) { if (!force) queueEmpty.hidden = false; return; }
    if (force) queueRows.forEach(entry => { entry.sig = null; });   // config arrived: relabel every row once
    const inSeg = list => (list || []).filter(i => itemSegment(i) === segment);
    let items = inSeg(src.items), blocked = inSeg(src.blocked), held = inSeg(src.held);
    if (mode === 'replay' && enforce()) {   // live: the server already splits BLOCK out of the queue
      blocked = items.filter(i => i.risk_gate?.verdict === 'BLOCK');
      items = items.filter(i => i.risk_gate?.verdict !== 'BLOCK');
    }
    const wanted = new Set([...items, ...blocked, ...held].map(i => i.event_id));
    queueRows.forEach((entry, id) => {
      if (!wanted.has(id)) { dropCharts(entry.charts); entry.row.remove(); queueRows.delete(id); }
    });
    patchQueueList(queueList, items, 'pending');
    patchQueueList(blockedList, blocked, 'blocked');
    patchQueueList(heldList, held, 'held');
    queueLoaded = true;
    setText(queueH.meta, `${items.length} pending · oldest first`);
    queueChips.replaceChildren();
    const chip = (text, cls, target, why) => {
      const b = el('button', `q-chip ${cls}`, text);
      b.type = 'button';
      b.title = why;
      b.addEventListener('click', () => { target.open = !target.open; if (target.open) target.scrollIntoView({block: 'nearest'}); });
      queueChips.appendChild(b);
    };
    if (blocked.length) chip(`Blocked ${blocked.length}`, 'gate-block', blockedBox, `Blocked by the risk gate (risk.yaml):\n${blocked.map(i => `${i.title}: ${(i.risk_gate?.reasons || []).join('; ')}`).join('\n')}`
      + (enforce() ? '\nNot pending; approving one needs a written reason.' : ''));
    if (held.length) chip(`Held ${held.length}`, 'gate-na', heldBox, `Held by the backtest gate before approval:\n${held.map(i => `${i.title}: ${i.payload?.backtest_hold?.reason || i.payload?.backtest_hold?.code || 'no reason recorded'}`).join('\n')}`);
    blockedBox.hidden = !blocked.length;
    heldBox.hidden = !held.length;
    setText(blockedSummary, `Blocked by risk gate · ${blocked.length}${enforce() ? ' · approving needs a reason' : ''}`);
    setText(heldSummary, `Held by backtest gate · ${held.length}${backtestGateConfig?.allow_override === true ? ' · approving needs a reason' : ' · cannot be approved'}`);
    queueEmpty.hidden = items.length > 0;
    setText(queueEmpty, mode === 'live' ? `No ${segment === 'STOCK' ? 'stock' : 'F&O'} ideas waiting for approval. Personal-trade events are alerts, never approvals.`
      : 'No TEST items pending in this segment.');
    setText(queueNote, mode === 'replay' ? 'TEST · never forwarded'
      : (forwarding === true ? 'Telegram forwarding ON' : forwarding === false ? 'Telegram forwarding OFF · approval recorded only'
        : 'Telegram forwarding status unknown') + ' · an approved F&O idea waits above until you buy it',
    mode === 'replay' ? 'TEST items can be approved for review but are never forwarded to Telegram; they never create live links.'
      : 'Forwarding is controlled by NOTIFICATION_FORWARDING_ENABLED. Approving records your decision; nothing is ordered.');
    renderCounts();
  }

  async function decide(item, action, entry, overrideReason = '') {
    const state = entry.state;
    state.textContent = '…';
    try {
      const response = await fetch(`/api/orchestrator/inbox/${encodeURIComponent(item.event_id)}/${action}?mode=${mode}`,
        {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({note: '', override_reason: overrideReason})});
      const data = await window.readMarketJson(response);
      if (response.ok) {
        // Say what happened: greyed buttons alone looked like "nothing happened" (user, 5 Oct).
        const sent = data.forward_status ? ` · ${data.forward_status}` : '';
        const why = mode === 'replay' ? 'TEST item, never forwarded'
          : data.link ? 'now in "Approved — waiting for entry"' : 'Telegram forwarding is OFF, nothing was sent';
        entry.done = true;
        state.textContent = `✓ ${data.status || action.toUpperCase()}${sent} · ${why}`;
        state.classList.add(action === 'approve' ? 'is-done' : 'is-rejected');
        entry.row.querySelectorAll('.q-actions button, .override-box').forEach(b => b.remove());
        entry.row.querySelector('.q-actions')?.appendChild(state);
        setTimeout(() => { if (mode === 'live') pollMonitor(true); else loadReplayQueue(); }, 1500);
      } else state.textContent = `✗ ${data.detail || `${action} failed (${response.status})`}`;
    } catch (error) {
      state.textContent = `Request failed: ${error.message}. You can retry.`;
    }
  }

  historyBox.addEventListener('toggle', async () => {
    if (!historyBox.open) return;
    historyList.replaceChildren(el('p', 'idea-empty', 'Loading…'));
    try {
      const response = await fetch(`/api/orchestrator/inbox?mode=${mode}&limit=200&segment=${segment}`);
      const data = await window.readMarketJson(response);
      if (!response.ok) throw new Error(data.detail || 'unavailable');
      const rows = (data.items || []).filter(i => i.status !== 'PENDING_APPROVAL' && !['PERSONAL_TRADE', 'TRADE'].includes(i.category));
      historyList.replaceChildren(...(rows.length ? rows.map(i => Object.assign(el('div', `history-row status-${String(i.status).toLowerCase()}`,
        `${i.event_at ? ist(i.event_at) : '—'} · ${i.title} · ${words(i.status)}${i.decision_note ? ` — ${i.decision_note}` : ''}`), {title: i.message || ''}))
        : [el('p', 'idea-empty', 'No decided or lapsed items.')]));
    } catch (error) { historyList.replaceChildren(el('p', 'idea-empty', `History unavailable: ${error.message}`)); }
  });

  // ── Active trades ─────────────────────────────────────────────────────────────────────────────────────────────────
  let monitor = null, monitorVersion = null, monitorTimer = null, monitorError = null, polling = false;
  let forwarding = null;   // from /inbox (the monitor body does not carry it); unknown is shown as unknown
  const activeRows = new Map();   // position_id -> {tr, detail, dtd, cells, sig, detailSig, row}
  const VERDICT_TONE = {EXIT: 'bad', BOOK: 'good', TIGHTEN: 'warn', HOLD: 'hold'};
  const ageText = s => num(s) ? (s < 90 ? `${Math.round(s)}s` : `${Math.round(s / 60)}m`) : '';

  function activeCells(r) {
    const lots = num(r.lots) ? ` (${r.lots} lot${r.lots === 1 ? '' : 's'})` : '';
    const stopNow = r.current_stop ?? r.stop;
    const t = r.targets || [];
    const v = r.verdict;
    const last = r.last_alert;
    return {
      side: [r.side || '—', r.side === 'SELL' ? 'sell' : 'buy', `${r.kind || ''} ${r.side || ''}`.trim()],
      qty: [`${num(r.quantity) ? r.quantity : '—'}${lots} · ${price(r.avg_price)}`, '', `Quantity as the Tracker reports it${num(r.lot_size) ? ` · lot size ${r.lot_size}` : ''} · average price ${price(r.avg_price)}`],
      pnl: [`${signedMoney(r.pnl)}${num(r.pnl_pct) ? ` · ${r.pnl_pct > 0 ? '+' : ''}${r.pnl_pct.toFixed(1)}%` : ''}`,
        num(r.pnl) ? (r.pnl > 0 ? 'pos' : r.pnl < 0 ? 'neg' : '') : '', 'Open P&L from the Tracker (gross, costs not included)'],
      sl: [`${price(stopNow)} / ${num(r.trailing_stop) ? price(r.trailing_stop) : '—'}`, '',
        `Rule stop ${price(r.stop)} · current ${price(r.current_stop)} · trailing ${num(r.trailing_stop) ? price(r.trailing_stop) : 'not moved'}${r.levels_status ? ` · levels ${r.levels_status}` : ''}`],
      tg: [`${price(t[0])} / ${price(t[1])}`, '', t.length ? `Targets ${t.map(price).join(' / ')}` : 'No MIA targets for this position'],
      last: [last ? `${words(last.type)} ${hhmm(last.at)}` : '—', '', last ? `${words(last.type)} at ${ist(last.at)}` : 'No alert yet'],
      verdict: r.closing ? ['CLOSED', 'closed', 'Closed · leaves the table shortly']
        : v ? [v.action, VERDICT_TONE[v.action] || v.tone || '', v.headline || ''] : ['—', 'na', 'Verdict unavailable: needs LTP, average price and a stop'],
      headline: r.closing ? 'Position closed' : v?.headline || '',
    };
  }
  function makeActiveRow(r) {
    const tr = el('tr', 'mon-row');
    tr.dataset.key = r.key;
    const cells = {};
    const nameTd = el('td', 'col-name');
    const expand = el('button', 'mon-expand', '▸');
    expand.type = 'button';
    expand.setAttribute('aria-label', `Details for ${r.name}`);
    const name = el('button', 'mon-name');
    name.type = 'button';
    const src = el('span', 'mon-chip mon-src');
    const contract = el('span', 'mon-chip mon-contract');
    const copy = el('span', 'mon-copy');
    copy.append(...kiteSymbolBits({tradingsymbol: r.tradingsymbol, exchange: r.exchange}));
    nameTd.append(expand, name, copy, src, contract);
    tr.appendChild(nameTd);
    for (const [, cls] of COLS.slice(1)) {
      const td = el('td', cls);
      tr.appendChild(td);
      cells[cls.slice(4)] = td;
    }
    const verdictChip = el('span', 'verdict-chip');
    const verdictText = el('span', 'verdict-text');
    cells.verdict.append(verdictChip, verdictText);
    const ltp = el('span', 'ltp-val'), age = el('span', 'ltp-age');
    cells.ltp.append(ltp, age);
    const detail = el('tr', 'mon-detail');
    const dtd = el('td');
    dtd.colSpan = COLS.length;
    detail.appendChild(dtd);
    const entry = {tr, detail, dtd, cells, name, src, contract, expand, verdictChip, verdictText, ltp, age, sig: null, detailSig: null, row: r};
    const open = Boolean(openState.get(`active:${r.key}`));
    detail.hidden = !open;
    expand.textContent = open ? '▾' : '▸';
    expand.setAttribute('aria-expanded', String(open));
    const flip = () => {
      const now = detail.hidden;
      detail.hidden = !now;
      openState.set(`active:${r.key}`, now);
      expand.textContent = now ? '▾' : '▸';
      expand.setAttribute('aria-expanded', String(now));
      if (now) fillActiveDetail(entry, true);
    };
    expand.addEventListener('click', flip);
    name.addEventListener('click', flip);
    activeRows.set(r.key, entry);
    return entry;
  }
  function patchActiveRow(entry, r) {
    entry.row = r;
    setText(entry.name, r.name || r.tradingsymbol || '—', `${r.name || ''} · ${r.tradingsymbol || ''} · ${r.exchange || ''}`);
    const linked = r.source === 'MIA_IDEA';
    setText(entry.src, linked ? r.source_label : r.hint ? 'Personal · matches MIA idea' : 'Personal',
      linked ? `Linked to MIA idea ${r.idea?.name || r.link?.idea_id || ''} (${r.link?.basis === 'AUTO_SYMBOL' ? 'auto: exact Kite symbol' : 'you selected it'})`
        : r.hint ? `${r.hint.note}: ${r.hint.idea_ids.join(', ')} — not approved, so not linked` : 'Your own Kite position');
    entry.src.dataset.tone = linked ? 'linked' : r.hint ? 'hint' : '';
    const cs = r.contract_state;
    const showContract = cs && cs !== 'VALID';
    entry.contract.hidden = !showContract && !(r.link_candidates || []).length;
    setText(entry.contract, showContract ? (cs === 'UNVERIFIED' ? 'not verified' : words(cs).toLowerCase())
      : (r.link_candidates || []).length ? `link? ${r.link_candidates.length} ideas` : '',
    showContract ? (r.contract_reason || cs) : 'More than one approved idea matches this contract: choose with "I took this" in the waiting list');
    entry.contract.dataset.tone = cs === 'UNVERIFIED' ? 'warn' : showContract ? 'bad' : 'warn';
    const c = activeCells(r);
    for (const key of ['side', 'qty', 'pnl', 'sl', 'tg', 'last']) {
      const [text, tone, tip] = c[key];
      setText(entry.cells[key], text, tip);
      if ((entry.cells[key].dataset.tone || '') !== tone) entry.cells[key].dataset.tone = tone;
    }
    const [vText, vTone, vTip] = c.verdict;
    setText(entry.verdictChip, vText, vTip);
    entry.verdictChip.dataset.tone = vTone;
    setText(entry.verdictText, c.headline, c.headline);
    setText(entry.ltp, price(r.ltp));
    entry.tr.classList.toggle('is-closing', Boolean(r.closing));
    entry.tr.dataset.verdict = r.closing ? 'CLOSED' : r.verdict?.action || '';
    patchAge(entry, r);
    if (!entry.detail.hidden) fillActiveDetail(entry, false);
  }
  function patchAge(entry, r) {
    const stale = r.quote_stale;
    setText(entry.age, stale ? 'stale' : ageText(r.quote_age_seconds),
      `Tracker sync ${num(r.quote_age_seconds) ? `${Math.round(r.quote_age_seconds)} s ago` : 'time unknown'}${stale ? ` · older than ${monitor?.config?.quote_stale_seconds ?? '?'} s: do not trust this LTP` : ''}`);
    entry.age.dataset.tone = stale ? 'warn' : '';
  }
  function fillActiveDetail(entry, force) {
    const r = entry.row;
    const sig = JSON.stringify({...r, quote_age_seconds: null});
    if (!force && sig === entry.detailSig) return;
    entry.detailSig = sig;
    const parts = [];
    const v = r.verdict;
    parts.push(el('p', `mon-verdict-line tone-${VERDICT_TONE[v?.action] || 'na'}`, r.closing ? 'Closed · this row leaves the table shortly.'
      : v ? `${v.action} — ${v.headline}` : 'Verdict unavailable: the Tracker needs LTP, average price and a stop. Nothing is inferred.'));
    const facts = [
      `Opened ${r.opened_at ? ist(r.opened_at) : r.first_seen ? `before ${ist(r.first_seen)} (carried from an earlier session)` : '—'}`,
      `Stops: rule ${price(r.stop)} · current ${price(r.current_stop)} · trailing ${num(r.trailing_stop) ? price(r.trailing_stop) : 'not moved'}`,
      `Targets ${(r.targets || []).map(price).join(' / ') || '—'}${r.levels_status ? ` · levels ${r.levels_status}` : ''}`];
    if (r.contract_state && r.contract_state !== 'VALID') facts.push(`Contract ${words(r.contract_state).toLowerCase()}: ${r.contract_reason || ''}`);
    parts.push(el('p', 'mon-facts', facts.join(' · ')));
    if (r.link) {
      const line = el('div', 'mon-link');
      line.append(el('span', null, `Linked to MIA idea ${r.idea?.name || r.link.idea_id} · ${r.link.basis === 'AUTO_SYMBOL' ? 'auto (exact Kite symbol)' : 'selected by you'} · ${r.link.entered_at ? ist(r.link.entered_at) : ''}`));
      const unlink = el('button', 'btn btn-small', 'Unlink');
      unlink.type = 'button';
      unlink.title = 'Wrong link? The idea goes back to "waiting for entry" and this position is never auto-linked to it again. Bookkeeping only.';
      const state = el('span', 'inbox-state');
      unlink.addEventListener('click', () => {
        if (!window.confirm(`Unlink ${r.name} from the MIA idea? The idea returns to "waiting for entry". Nothing is ordered.`)) return;
        postLink(r.link.link_id, 'unlink', {note: ''}, state);
      });
      line.append(unlink, state);
      parts.push(line);
      if (r.idea) {
        if ((r.idea.reasons || []).length) {
          const ul = el('ul', 'approval-why');
          r.idea.reasons.slice(0, 4).forEach(x => ul.appendChild(el('li', null, x)));
          parts.push(ul);
        }
        if (num(r.idea.underlying_invalidation)) parts.push(el('p', 'approval-invalid', `Idea invalid if ${r.idea.symbol} crosses back through ${money(r.idea.underlying_invalidation)} (underlying).`));
      }
    } else if (r.hint) {
      parts.push(el('p', 'mon-facts', `${r.hint.note} (${r.hint.idea_ids.join(', ')}). It is not linked because you did not approve it.`));
    }
    if ((r.link_candidates || []).length) parts.push(el('p', 'mon-facts', `${r.link_candidates.length} approved ideas match this contract — nothing was linked automatically. Use "I took this" on the right waiting row.`));
    const alerts = (r.alerts || []).slice().reverse();
    const log = el('ol', 'mon-alert-log');
    alerts.slice(0, 30).forEach(a => log.appendChild(Object.assign(el('li', null, `${hhmm(a.at)} · ${words(a.type)}${num(a.price) ? ` at ${price(a.price)}` : ''}`), {title: a.message || ''})));
    parts.push(el('h4', null, `Alert log · ${alerts.length}`), alerts.length ? log : el('p', 'idea-empty', 'No alerts for this position yet.'));
    const charts = el('button', 'btn btn-small', 'Charts (Markets tab)');
    charts.type = 'button';
    charts.title = 'Open the 1m / 5m / 15m / 1h charts of this position on the Markets tab';
    charts.addEventListener('click', () => {
      window.dispatchEvent(new CustomEvent('workspace-select', {detail: 'Markets'}));
      window.dispatchEvent(new CustomEvent('focus-position-chart', {detail: {position_id: r.position_id}}));
    });
    parts.push(charts);
    entry.dtd.replaceChildren(...parts);
  }
  function renderActive(data) {
    const rows = data.active;
    const closed = data.closed_today;
    if (rows == null) {   // Tracker down: never shown as "no positions"; the last known rows stay, marked stale
      activeNote.hidden = false;
      activeNote.dataset.tone = 'bad';
      setText(activeNote, `Trade Tracker unavailable — ${data.active_reason || 'no reason given'}. Your open positions are unknown right now${activeRows.size ? '; rows below are the last known and may be out of date' : ''}.`);
      tableWrap.classList.add('is-stale');
      setText(activeH.meta, 'positions unknown');
      return;
    }
    tableWrap.classList.remove('is-stale');
    const wanted = new Set(rows.map(r => r.key));
    activeRows.forEach((entry, key) => {
      if (!wanted.has(key)) { entry.tr.remove(); entry.detail.remove(); activeRows.delete(key); }
    });
    let anchor = null;
    for (const r of rows) {   // server order: carried first, then entry time; new rows append, nothing moves
      let entry = activeRows.get(r.key);
      const fresh = !entry;
      if (!entry) entry = makeActiveRow(r);
      const sig = JSON.stringify({...r, quote_age_seconds: null});
      if (fresh || entry.sig !== sig) { entry.sig = sig; patchActiveRow(entry, r); }
      const next = anchor ? anchor.nextSibling : tbody.firstChild;
      if (next !== entry.tr) { tbody.insertBefore(entry.tr, next); }
      if (entry.tr.nextSibling !== entry.detail) entry.tr.after(entry.detail);
      anchor = entry.detail;
    }
    tableWrap.hidden = !rows.length;
    const open = data.counts?.active ?? rows.length;
    const net = rows.filter(r => !r.closing && num(r.pnl)).reduce((a, r) => a + r.pnl, 0);
    const closedText = closed ? ` · ${closed.count} closed today${num(closed.gross_pnl) ? ` (gross ${signedMoney(closed.gross_pnl)})` : ''} → Athena · Personal trades` : '';
    setText(activeH.meta, `${open} open${rows.length ? ` · open P&L ${signedMoney(net)}` : ''}${closedText}`,
      closed?.basis ? `Closed today: ${closed.basis}` : '');
    if (!rows.length) {
      activeNote.hidden = false;
      activeNote.dataset.tone = '';
      setText(activeNote, `No open positions in Kite · ${data.counts?.waiting ?? 0} approved idea(s) waiting for entry.`);
    } else activeNote.hidden = true;
  }

  // ── Approved - waiting for entry ──────────────────────────────────────────────────────────────────────────────────
  const waitRows = new Map();
  const leftText = iso => {
    const t = Date.parse(iso);
    if (Number.isNaN(t)) return 'no lapse time';
    const mins = Math.round((t - Date.now()) / 60000);
    return mins > 0 ? `lapses ${hhmm(iso)} · ${mins >= 60 ? `${Math.floor(mins / 60)}h ${mins % 60}m` : `${mins} min`} left` : `lapses ${hhmm(iso)} · due now`;
  };
  async function postLink(linkId, action, body, stateNode) {
    if (mode !== 'live') { stateNode.textContent = 'Links are live-only'; return false; }
    stateNode.textContent = '…';
    try {
      const response = await fetch(`/api/orchestrator/links/${encodeURIComponent(linkId)}/${action}?mode=live`,
        {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
      const data = await window.readMarketJson(response);
      if (!response.ok) { stateNode.textContent = `✗ ${data.detail || `${action} failed (${response.status})`}`; return false; }
      stateNode.textContent = `✓ ${words(data.state || action)} · bookkeeping only, nothing ordered`;
      setTimeout(() => pollMonitor(true), 800);
      return true;
    } catch (error) { stateNode.textContent = `Request failed: ${error.message}`; return false; }
  }
  function openChooser(entry) {
    const w = entry.w;
    const chooser = entry.chooser;
    if (!chooser.hidden) { chooser.hidden = true; return; }
    chooser.hidden = false;
    const open = (monitor?.active || []).filter(a => !a.closing && !a.link);
    const same = new Set(w.candidates?.same_contract || []), under = new Set(w.candidates?.same_underlying || []);
    if (!open.length) {
      chooser.replaceChildren(el('span', 'mon-facts', 'No unlinked open position in Kite. Buy first: a buy of the exact contract links automatically; otherwise choose it here.'));
      return;
    }
    const select = el('select');
    const groups = [['Same contract', open.filter(a => same.has(a.position_id))], ['Same underlying', open.filter(a => under.has(a.position_id))],
      ['Other open positions', open.filter(a => !same.has(a.position_id) && !under.has(a.position_id))]];
    for (const [label, list] of groups) {
      if (!list.length) continue;
      const g = el('optgroup');
      g.label = label;
      list.forEach(a => { const o = el('option', null, `${a.name} · ${a.side} ${a.quantity ?? ''} @ ${price(a.avg_price)}`); o.value = a.position_id; g.appendChild(o); });
      select.appendChild(g);
    }
    const confirm = el('button', 'btn btn-primary btn-small', 'Link position');
    const cancel = el('button', 'btn btn-small', 'Cancel');
    confirm.type = cancel.type = 'button';
    const state = el('span', 'inbox-state');
    confirm.addEventListener('click', async () => {
      if (await postLink(w.link_id, 'enter', {position_id: select.value, note: ''}, state)) confirm.disabled = true;
    });
    cancel.addEventListener('click', () => { chooser.hidden = true; });
    chooser.replaceChildren(el('span', 'mon-facts', 'Which of your open positions is this trade?'), select, confirm, cancel, state);
  }
  function makeWaitRow(w) {
    const row = el('div', 'wait-row');
    row.dataset.key = w.key;
    const line = el('div', 'wait-line');
    const name = el('strong', 'wait-name');
    const copy = el('span', 'mon-copy');
    copy.append(...kiteSymbolBits({tradingsymbol: w.tradingsymbol, exchange: 'NFO'}));
    const cond = el('span', 'wait-cond'), when = el('span', 'wait-when'), left = el('span', 'wait-left'), chip = el('span', 'mon-chip');
    const took = el('button', 'btn btn-primary btn-small', 'I took this');
    const skip = el('button', 'btn btn-small', 'Skip');
    took.type = skip.type = 'button';
    took.title = 'Link this approved idea to the position you bought in Kite (bookkeeping; nothing is ordered)';
    skip.title = 'You will not take this idea: it leaves this list (kept in history)';
    const state = el('span', 'inbox-state');
    line.append(name, copy, cond, when, left, chip, took, skip, state);
    const chooser = el('div', 'wait-chooser');
    chooser.hidden = true;
    row.append(line, chooser);
    const entry = {row, name, cond, when, left, chip, chooser, state, w, sig: null};
    took.addEventListener('click', () => openChooser(entry));
    skip.addEventListener('click', () => {
      if (!window.confirm(`Skip ${entry.w.idea?.name || entry.w.tradingsymbol}? It leaves the waiting list (kept in history).`)) return;
      postLink(entry.w.link_id, 'skip', {note: ''}, state);
    });
    waitRows.set(w.key, entry);
    return entry;
  }
  function renderWaiting(list) {
    const wanted = new Set(list.map(w => w.key));
    waitRows.forEach((entry, key) => { if (!wanted.has(key)) { entry.row.remove(); waitRows.delete(key); } });
    let anchor = null;
    for (const w of list) {
      const entry = waitRows.get(w.key) || makeWaitRow(w);
      entry.w = w;
      const sig = JSON.stringify(w);
      if (entry.sig !== sig) {
        entry.sig = sig;
        setText(entry.name, w.idea?.name || w.tradingsymbol || w.idea_id);
        setText(entry.cond, w.entry_condition || '', (w.idea?.reasons || []).join(' · '));
        setText(entry.when, `approved ${hhmm(w.approved_at)}`);
        const cs = w.contract_state;
        const chipText = cs && cs !== 'VALID' ? (cs === 'UNVERIFIED' ? 'contract not verified' : `contract ${words(cs).toLowerCase()}`)
          : w.ambiguous ? `${w.candidates.same_contract.length} positions match — choose` : '';
        setText(entry.chip, chipText, w.contract_reason || '');
        entry.chip.hidden = !chipText;
        entry.chip.dataset.tone = cs === 'UNVERIFIED' || w.ambiguous ? 'warn' : 'bad';
      }
      entry.left.dataset.lapse = w.lapse_at || '';
      setText(entry.left, leftText(w.lapse_at));
      const next = anchor ? anchor.nextSibling : waitList.firstChild;
      if (next !== entry.row) waitList.insertBefore(entry.row, next);
      anchor = entry.row;
    }
    waitSec.hidden = !list.length;
    setText(waitH.meta, `${list.length} · buy in Kite, then it moves to Active trades (exact symbol links automatically)`);
  }

  // ── alerts feed: newest first, capped by the server; prepends without moving the rest of the page ────────────────
  const alertRows = new Map();
  let alertsLoaded = false;
  function renderAlerts(list) {
    const wanted = new Set(list.map(a => a.event_id));
    alertRows.forEach((node, id) => { if (!wanted.has(id)) { node.remove(); alertRows.delete(id); } });
    const before = alertsFeed.scrollHeight, top = alertsFeed.scrollTop;
    let anchor = null;
    for (const a of list) {
      let node = alertRows.get(a.event_id);
      if (!node) {
        node = el('div', `alert-row cat-${String(a.category).toLowerCase()}`);
        const kind = a.category === 'PERSONAL_TRADE' ? 'personal' : a.category === 'TRADE' ? 'trade' : words(a.category).toLowerCase();
        node.append(el('span', 'alert-time', hhmm(a.event_at)), el('span', 'alert-type', words(a.event_type || '')),
          el('span', 'alert-name', a.tradingsymbol || a.symbol || ''), el('span', 'mon-chip', kind));
        node.title = `${a.title || ''}${a.event_at ? ` · ${ist(a.event_at)}` : ''} · alert only, nothing to approve`;
        if (a.position_id) {
          node.classList.add('is-link');
          node.addEventListener('click', () => {
            const entry = activeRows.get(a.position_id);
            if (!entry) return;
            if (entry.detail.hidden) entry.expand.click();
            entry.tr.scrollIntoView({block: 'nearest'});
          });
        }
        alertRows.set(a.event_id, node);
        if (alertsLoaded) { node.classList.add('is-new'); setTimeout(() => node.classList.remove('is-new'), 10000); }
      }
      const next = anchor ? anchor.nextSibling : alertsFeed.firstChild;
      if (next !== node) alertsFeed.insertBefore(node, next);
      anchor = node;
    }
    if (top > 0) alertsFeed.scrollTop = top + (alertsFeed.scrollHeight - before);   // the user's place stays put
    alertsEmpty.hidden = list.length > 0;
    if (!list.length && alertsEmpty.parentNode !== alertsFeed) alertsFeed.appendChild(alertsEmpty);
    alertsLoaded = true;
    setText(alertsSummary, `Alerts · ${list.length} newest · your positions' stop / target / trail / limit events (not approvals)`);
  }

  function renderCounts() {
    for (const [key, button] of Object.entries(segButtons)) {
      button.setAttribute('aria-pressed', String(segment === key));
      const q = queueSource();
      const pending = mode === 'live' ? (q?.counts?.pending_by_segment?.[key] ?? null)
        : q ? (q.items || []).filter(i => itemSegment(i) === key).length : null;
      const paper = lastIdeas.filter(i => ideaSegment(i) === key && triggered(i) && i.status === 'ACTIVE' && visible(i) && (trackedBox.checked || notified(i))).length;
      setText(button.querySelector('.segment-count'), `${pending ?? '…'} to approve · ${paper} paper`);
      button.classList.toggle('has-pending', (pending || 0) > 0);
    }
  }

  // ── polling ───────────────────────────────────────────────────────────────────────────────────────────────────────
  function scheduleMonitor() {
    clearTimeout(monitorTimer);
    const seconds = Math.max(5, Number(monitor?.config?.poll_seconds) || 15);
    monitorTimer = setTimeout(() => pollMonitor(false), seconds * 1000);
  }
  async function pollMonitor(force) {
    clearTimeout(monitorTimer);
    if (mode !== 'live') return;
    if (!force && (document.hidden || host.hidden)) { scheduleMonitor(); return; }
    if (polling) return;
    polling = true;
    try {
      const response = await fetch('/api/orchestrator/monitor?mode=live');
      const data = await window.readMarketJson(response);
      if (mode !== 'live') return;
      if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
      if (monitorError) { monitorError = null; monitorVersion = null; }
      window.MIA_MONITOR = {config: data.config};   // read by the Markets tab (closed-panel linger); no trade data
      const changed = data.version !== monitorVersion;
      monitor = data;
      if (changed) {
        monitorVersion = data.version;
        renderActive(data);
        renderWaiting(data.waiting || []);
        renderQueue();
        renderAlerts(data.alerts || []);
      } else {   // unchanged rows: only the quote-age labels move
        (data.active || []).forEach(r => { const entry = activeRows.get(r.key); if (entry) patchAge(entry, r); });
      }
    } catch (error) {
      monitorError = error.message;
      activeNote.hidden = false;
      activeNote.dataset.tone = 'bad';
      setText(activeNote, `Monitor unavailable: ${error.message}. Rows below are the last known${monitor?.as_of ? ` (${hhmm(monitor.as_of)})` : ''}; nothing is inferred.`);
      tableWrap.classList.add('is-stale');
      if (!monitor) setText(queueEmpty, 'Approval queue unavailable. No approval status is inferred.');
    } finally { polling = false; if (mode === 'live') scheduleMonitor(); }
  }
  setInterval(() => waitRows.forEach(entry => setText(entry.left, leftText(entry.left.dataset.lapse))), 30000);

  let replayQueue = null;
  async function loadReplayQueue() {
    try {
      const response = await fetch('/api/orchestrator/inbox?mode=replay&view=queue&limit=500');
      const data = await window.readMarketJson(response);
      if (mode !== 'replay') return;
      if (!response.ok) throw new Error(data.detail || 'unavailable');
      replayQueue = {items: data.items || [], blocked: [], held: [], forwarding_enabled: false};
      renderQueue();
    } catch (error) {
      replayQueue = null;
      queueEmpty.hidden = false;
      setText(queueEmpty, `TEST approval queue unavailable: ${error.message}`);
    }
  }

  function resetMonitorDom() {
    activeRows.forEach(entry => { entry.tr.remove(); entry.detail.remove(); });
    activeRows.clear();
    waitRows.forEach(entry => entry.row.remove());
    waitRows.clear();
    queueRows.forEach(entry => { dropCharts(entry.charts); entry.row.remove(); });
    queueRows.clear();
    alertRows.forEach(node => node.remove());
    alertRows.clear();
    queueLoaded = alertsLoaded = false;
    monitor = null; monitorVersion = null; replayQueue = null;
    tableWrap.hidden = true;
    waitSec.hidden = true;
    queueEmpty.hidden = false;
    setText(queueEmpty, 'Loading approval queue…');
  }
  function applyMode() {
    const live = mode === 'live';
    monitorBox.classList.toggle('is-replay', !live);
    activeSec.hidden = !live;
    alertsSec.hidden = !live;
    replayOnly.hidden = live;
    if (!live) waitSec.hidden = true;
  }
  function setMode(next) {
    mode = next;
    try { localStorage.setItem('ideas-mode', mode); } catch {}
    lastIdeas = []; lastTop = null;
    clearCards();
    resetMonitorDom();
    applyMode();
    refresh();
    if (mode === 'live') pollMonitor(true); else clearTimeout(monitorTimer);
  }
  liveBtn.addEventListener('click', () => { if (mode !== 'live') setMode('live'); });
  replayBtn.addEventListener('click', () => { if (mode !== 'replay') setMode('replay'); });
  runBtn.addEventListener('click', async () => {
    runBtn.disabled = true;
    runBtn.textContent = '…';
    try {
      const sessions = testMode?.replay?.default_sessions || [];
      const response = await fetch('/api/orchestrator/replay/ideas', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({sessions})});
      const data = await window.readMarketJson(response);
      if (!response.ok) throw new Error(data.detail || 'Replay failed');
      setMode('replay');
    } catch (error) { banner.textContent = `Replay failed: ${error.message}`; }
    finally { runBtn.disabled = false; runBtn.textContent = '▶'; }
  });

  async function refresh() {
    try {
      testMode = await (await fetch('/api/orchestrator/test-mode')).json();
      if (!testMode.enabled && mode === 'replay') { setMode('live'); return; }
      replayBtn.hidden = !testMode.enabled;
      runBtn.hidden = mode !== 'replay' || !testMode.active;
      liveBtn.setAttribute('aria-pressed', String(mode === 'live'));
      replayBtn.setAttribute('aria-pressed', String(mode === 'replay'));
      banner.hidden = mode !== 'replay';
      banner.textContent = `${testMode.label} — signals replayed from Kite historical candles (${(testMode.replay?.default_sessions || []).join(', ')}). Not live recommendations; never forwarded. Disable in ${testMode.settings_file}.`;
      const requested = mode;
      const [ideasResponse, topResponse] = await Promise.all([
        fetch(`/api/orchestrator/ideas?mode=${mode}&limit=400&notified_only=${!trackedBox.checked}`),
        mode === 'live' ? fetch('/api/orchestrator/ideas/top?n=10').catch(() => null) : Promise.resolve(null)]);
      const ideas = await ideasResponse.json();
      if (requested !== mode) return;
      if (!ideasResponse.ok) throw new Error(ideas.detail || 'Ideas unavailable');
      lastIdeas = ideas.items;
      lastTop = topResponse && topResponse.ok ? await topResponse.json() : null;
      if (mode === 'replay') await loadReplayQueue();
      else fetch('/api/orchestrator/inbox?mode=live&view=queue&limit=1').then(r => r.ok ? r.json() : null)
        .then(d => { if (d && mode === 'live' && forwarding !== d.forwarding_enabled) { forwarding = Boolean(d.forwarding_enabled); renderQueue(true); } })
        .catch(() => {});
      await loadProfiles(stockSymbols());
      if (requested !== mode) return;
      renderIdeas(true);
      if (mode === 'live' && monitor) renderQueue();   // idea levels for queue rows that arrived before the ideas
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
      liveEmpty.hidden = false;
      setText(liveEmpty, `Ideas unavailable: ${error.message}. Retry when the service is available.`);
    }
  }
  applyMode();
  refresh();
  pollMonitor(true);
  // MIA paper ideas: 60 s, patched by key (charts stay alive). The monitor has its own poll (monitoring.poll_seconds).
  setInterval(() => { if (!document.hidden && !host.hidden) refresh(); }, 60000);
  window.addEventListener('workspace-visible', event => { if (event.detail === 'Triggered' && mode === 'live') pollMonitor(true); });
})();
