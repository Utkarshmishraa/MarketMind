"use strict";
// T-229 batch 2 (R-074): the Triggered tab shows what the user holds first. One poll of /api/orchestrator/monitor
// (version hash: an unchanged poll does no DOM work) feeds Active trades, Approved - waiting for entry, the approval
// queue and the alerts feed. Rows are keyed and patched in place; order comes from immutable keys (entry time, event
// time), never from P&L, verdict or the last event. MIA's own ideas are paper ideas in a collapsed section below.
// Decision support only: no order buttons; the browser calls same-origin Orchestrator APIs only.
(() => {
  const host = document.getElementById('triggered-ideas');
  if (!host) return;
  // T-254 (FT-05): the page ALWAYS opens in Live. Replay is an explicit excursion that is never remembered, so a
  // reload during or before market hours cannot land on stale TEST data again.
  let mode = 'live';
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
  // T-389.3: the shared formatting helpers live in desk-format.js (loaded first), so the old and the new desk say the same.
  const {num, money, price, signedMoney, ist, hhmm, words, istDay, todayIst, stamp, tsOf, kiteName, kiteExpiry, queueKind, itemTimeIso,
    lotOf, initialStopText, paperStop, newestEntryFirst, levelsIssueText, gateValue, BT_LAYER, btMonth, btStats, approveBlockReason, pctText, lotsText, ageText, leftText,
    kiteSymbolText, COPY_LABEL, COPY_MS, copyPlainText, aiChip} = window.MIA_FMT;
  // User 5 Oct: names as Zerodha Kite shows them, and the exact Kite tradingsymbol one click from the clipboard.
  // T-386 follow-up: the symbol is normalised first (kiteSymbolText: no "NFO:" prefix, no hidden, formatting or
  // non-breaking characters) and copied as plain text by the shared copyPlainText (desk-format.js): navigator.clipboard
  // on a secure page, an off-screen textarea + execCommand('copy') on the plain-HTTP LAN page. Labels are plain ASCII.
  function kiteSymbolBits(c) {
    const symbol = kiteSymbolText(c?.tradingsymbol);
    if (!symbol) return [];
    const code = el('code', 'kite-symbol', symbol);
    code.title = `Kite tradingsymbol · exchange ${c.exchange || 'NFO'}`;
    code.style.cssText = 'font-family:Consolas,"Courier New",monospace;font-size:11px;opacity:.8;user-select:all;';
    const button = el('button', 'kite-copy', COPY_LABEL.idle);
    button.type = 'button';
    button.title = 'Copy the Kite symbol, then paste it into Kite search';
    button.setAttribute('aria-label', `Copy Kite symbol ${symbol}`);
    button.style.cssText = 'font-size:10.5px;padding:1px 7px;border-radius:6px;cursor:pointer;';
    let timer = null;
    const settle = (text, ms) => { button.textContent = text; clearTimeout(timer); timer = setTimeout(() => { button.textContent = COPY_LABEL.idle; }, ms); };
    const selectText = () => {   // both copy paths failed: select the code so Ctrl+C copies it
      try {
        const range = document.createRange();
        range.selectNodeContents(code);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
      } catch { /* the label still says what to do */ }
      settle(COPY_LABEL.failed, COPY_MS.failed);
    };
    button.addEventListener('click', event => {
      event.preventDefault();  // inside <summary>: copy without toggling the card
      event.stopPropagation();
      copyPlainText(symbol, ok => (ok ? settle(COPY_LABEL.done, COPY_MS.done) : selectText()));
    });
    return [code, button];
  }
  // T-254: one date/time vocabulary (IST): stamp / hhmm / ist come from desk-format.js (FT-18).
  // Hover-freeze (T-254 / "things kept jumping"): while the pointer is over a list, rows are not inserted into it or
  // removed from it; the change is applied when the pointer leaves or when the user clicks the "N new" pill.
  let applyNow = false;
  const hovering = () => !applyNow && Boolean(deskLeft.matches(':hover') || queueSec.matches(':hover') || alertsSec.matches(':hover'));   // anywhere in the left column: nothing shifts under the pointer
  const GHOST_MS = 30000;        // a closed position stays greyed in place at least this long (UI minimum when the server linger is 0)
  const QUEUE_GHOST_MS = 10000;  // a decided / lapsed queue row stays greyed in place this long
  // Queue classification: queueKind (desk-format.js) mirrors monitor.queue_kind on the server.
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
  const runBtn = el('button', 'btn btn-primary', '▶ Run test replay');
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

  // ── monitor DOM ─────────────────────────────────────────────────────────────────────────────────────────────────────
  // Desk layout (T-254): left = Active trades, closed today, waiting, approval queue, watch, alerts; right = ONE docked
  // chart that follows the selected row. A small status strip mount sits on top (other agents may fill it).
  const monitorBox = el('div', 'monitor desk');
  const deskLeft = el('div', 'desk-left');
  // Polish (6 Oct): wide screens put the approval queue + alerts + chart dock in a right column (decide on the right, look on the left).
  const deskRight = el('div', 'desk-right');
  const statusStrip = el('div', 'desk-status-strip');
  statusStrip.id = 'desk-status-strip';
  const sectionHead = (cls, text) => {
    const head = el('div', `mon-head ${cls || ''}`);
    const h = el('h3', null, text);
    const meta = el('span', 'mon-meta');
    head.append(h, meta);
    return {head, h, meta};
  };
  const makePill = onClick => {
    const pill = el('button', 'new-pill');
    pill.type = 'button';
    pill.hidden = true;
    pill.addEventListener('click', onClick);
    return pill;
  };

  // Active trades: open personal positions (enriched when linked to an approved idea). Never MIA paper ideas.
  const activeSec = el('section', 'mon-section mon-active');
  activeSec.setAttribute('aria-label', 'Active trades');
  const activeH = sectionHead('', 'Active trades');
  const activePill = makePill(() => thaw());
  activeH.head.appendChild(activePill);
  const activeNote = el('p', 'mon-note');
  activeNote.hidden = true;
  const tableWrap = el('div', 'mon-table-wrap');
  const table = el('table', 'mon-table');
  const COLS = [['Name', 'col-name'], ['Side', 'col-side'], ['Qty · avg', 'col-qty'], ['LTP', 'col-ltp'], ['P&L', 'col-pnl'],
    ['Current stop', 'col-sl'], ['T1', 'col-tg'], ['Verdict', 'col-verdict'], ['Last alert', 'col-last']];
  const thead = el('thead');
  const headRow = el('tr');
  COLS.forEach(([name, cls]) => headRow.appendChild(el('th', cls, name)));
  thead.appendChild(headRow);
  const tbody = el('tbody');
  table.append(thead, tbody);
  tableWrap.appendChild(table);
  tableWrap.hidden = true;
  const closedBox = el('details', 'queue-sub mon-closed');
  closedBox.open = pref('monitor-closed-open', false);
  closedBox.addEventListener('toggle', () => setPref('monitor-closed-open', closedBox.open));
  const closedSummary = el('summary', null, 'Closed today');
  const closedList = el('div', 'closed-list');
  closedBox.append(closedSummary, closedList);
  closedBox.hidden = true;
  activeSec.append(activeH.head, activeNote, tableWrap, closedBox);

  // Approved - waiting for entry: approved F&O ideas the user has not bought yet ("I took this" / Skip).
  const waitSec = el('section', 'mon-section mon-waiting');
  waitSec.setAttribute('aria-label', 'Approved ideas waiting for entry');
  const waitH = sectionHead('', 'Approved — waiting for entry');
  const waitList = el('div', 'wait-list');
  waitSec.append(waitH.head, waitList);
  waitSec.hidden = true;

  // Approval queue: ENTRY ideas only, newest first, one row per idea (lifecycle events live in the idea and the alerts).
  const queueSec = el('section', 'mon-section mon-queue');
  queueSec.setAttribute('aria-label', 'Approval queue');
  const queueH = sectionHead('', 'Approval queue');
  const queueChips = el('span', 'queue-chips');
  queueH.head.insertBefore(queueChips, queueH.meta);
  const queuePill = makePill(() => thaw());
  queueH.head.appendChild(queuePill);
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
  const backlogBox = el('details', 'queue-sub queue-backlog');
  const backlogSummary = el('summary');
  const backlogList = el('div', 'queue-history-list');
  backlogBox.append(backlogSummary, backlogList);
  backlogBox.hidden = true;
  const historyBox = el('details', 'queue-sub queue-history');
  const historySummary = el('summary', null, 'Decided & lapsed today (history)');
  const historyList = el('div', 'queue-history-list');
  historyBox.append(historySummary, historyList);
  const queueMore = el('button', 'btn btn-small queue-more');
  queueMore.type = 'button';
  queueMore.hidden = true;
  queueMore.addEventListener('click', () => {   // the user asked: apply at once, hover-freeze does not hold it back
    queueShowAll = !queueShowAll;
    applyNow = true;
    try { renderQueue(true); } finally { applyNow = false; }
  });
  queueSec.append(queueH.head, queueNote, queueEmpty, queueList, queueMore, blockedBox, heldBox, backlogBox, historyBox);

  // Watch: levels-only notes (the NIFTY index plan). Information: no Approve / Reject (O-4, FT-06).
  const watchSec = el('section', 'mon-section mon-watch');
  watchSec.setAttribute('aria-label', 'Watch');
  const watchH = sectionHead('', 'Watch');
  const watchList = el('div', 'watch-list');
  watchSec.append(watchH.head, watchList);
  watchSec.hidden = true;

  const alertsSec = el('details', 'mon-section mon-alerts');
  alertsSec.open = pref('monitor-alerts-open', true);
  alertsSec.addEventListener('toggle', () => setPref('monitor-alerts-open', alertsSec.open));
  const alertsSummary = el('summary', null, 'Alerts');
  const alertsTools = el('div', 'alerts-tools');
  const soundLabel = el('label', 'alerts-sound');
  soundLabel.title = 'Beep for CRITICAL alerts only (stop hit / exit on a position you hold). Off by default; remembered.';
  const soundBox = el('input');
  soundBox.type = 'checkbox';
  soundBox.checked = pref('alert-sound', false);
  soundLabel.append(soundBox, document.createTextNode(' Sound: critical only'));
  const ackAll = el('button', 'btn btn-small', 'Acknowledge all');
  ackAll.type = 'button';
  const alertsMeter = el('span', 'alerts-meter');
  alertsMeter.hidden = true;
  alertsTools.append(alertsMeter, soundLabel, ackAll);
  const alertsFeed = el('div', 'alerts-feed');
  alertsFeed.setAttribute('aria-live', 'off');
  const alertsEmpty = el('p', 'idea-empty', 'No alerts yet.');
  alertsFeed.appendChild(alertsEmpty);
  const alertsFlood = el('p', 'mon-note alerts-flood');
  alertsFlood.hidden = true;
  alertsSec.append(alertsSummary, alertsTools, alertsFlood, alertsFeed);
  const replayOnly = el('p', 'mon-note replay-only', 'REPLAY / TEST DATA below. Your live positions, approved ideas and alerts stay on top; replay rows never link to a position.');
  // T-345: the waiting strip and the replay note sit ABOVE Active trades so, in the 3/4-column grid, the first column holds
  // everything that needs action (waiting, game plan, active trades) and Today's picks start the second column.
  deskLeft.append(replayOnly, waitSec, activeSec, watchSec);
  deskRight.append(queueSec, alertsSec);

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

  monitorBox.append(statusStrip, deskLeft, deskRight);   // the dock is appended by the chart-dock block below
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
          handle.chart = window.MIA_CHART.create(area, {height: 260, autoSize: true,
            layout: {background: {color: '#13131e'}, textColor: '#dce6f2'},
            grid: {vertLines: {color: '#263044'}, horzLines: {color: '#263044'}},
            timeScale: {timeVisible: true, secondsVisible: false, tickMarkFormatter: window.MIA_IST.tick},
            localization: {locale: 'en-IN', timeFormatter: t => new Date(Number(t) * 1000).toLocaleString('en-IN', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false})}});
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

  // ── chart dock (T-254, O-2 / O-7 / FT-17) ─────────────────────────────────────────────────────────────────────────
  // ONE large chart beside the lists. It follows the SELECTED row (position, waiting idea, queue idea); selecting a row
  // changes nothing else on the page. Level lines (entry / SL with its trail / T1 / T2) are drawn from the row's own
  // figures; the series and the chart instance are reused when the selection changes (setData, no re-create).
  const TFS = [['1m', '1m', null], ['5m', '5m', '5m'], ['15m', '15m', '15m'], ['1h', '60m', '60m'], ['1D', 'day', 'day']];   // label, watch-chart tf, idea-chart tf
  const dock = {desc: null, last: null, tf: '5m', picked: false, chart: null, series: null, vwap: null, overlays: null,
    lines: [], busy: false, again: false, loadedKey: null, expanded: false, sig: null};
  let selectedKey = null, autoPicked = false;
  const dockSec = el('section', 'mon-section mon-dock');
  dockSec.setAttribute('aria-label', 'Chart');
  const dockHead = el('div', 'dock-head');
  const dockTitle = el('strong', 'dock-title', 'Chart');
  const dockSub = el('span', 'dock-sub');
  const dockCopy = el('span', 'mon-copy');
  const dockTabs = el('div', 'dock-tabs');
  dockTabs.setAttribute('role', 'group');
  dockTabs.setAttribute('aria-label', 'Chart timeframe');
  const tfButtons = {};
  for (const [label] of TFS) {
    const b = el('button', 'dock-tf', label);
    b.type = 'button';
    b.addEventListener('click', () => { dock.tf = label; dock.picked = true; syncTabs(); dockLoad(true); });
    tfButtons[label] = b;
    dockTabs.appendChild(b);
  }
  const expandBtn = el('button', 'btn btn-small dock-expand', '⤢ Expand');
  expandBtn.type = 'button';
  expandBtn.title = 'Full window (Esc closes)';
  dockHead.append(dockTitle, dockSub, dockCopy, dockTabs, expandBtn);
  const dockLevels = el('div', 'dock-levels');
  const dockArea = el('div', 'dock-chart-area');
  const dockEmpty = el('p', 'dock-empty', 'Select a trade or an idea to see its chart. Selecting never reorders the lists.');
  dockArea.appendChild(dockEmpty);
  const dockStatus = el('div', 'dock-status');
  const dockLegend = el('div', 'dock-legend');
  const dockDetail = el('div', 'dock-detail');
  dockSec.append(dockHead, dockLevels, dockArea, dockStatus, dockLegend, dockDetail);
  deskRight.appendChild(dockSec);
  const syncTabs = () => { for (const [label, b] of Object.entries(tfButtons)) b.setAttribute('aria-pressed', String(dock.tf === label)); };
  syncTabs();
  function setExpanded(on) {
    dock.expanded = on;
    dockSec.classList.toggle('dock-expanded', on);
    document.body.classList.toggle('dock-open', on);
    expandBtn.textContent = on ? '✕ Close (Esc)' : '⤢ Expand';
    requestAnimationFrame(() => window.dispatchEvent(new Event('resize')));
  }
  expandBtn.addEventListener('click', () => setExpanded(!dock.expanded));
  document.addEventListener('keydown', event => { if (event.key === 'Escape' && dock.expanded) setExpanded(false); });

  // T-323: the additive information-only `sizing` block (risk_budget.item_sizing). Information only: personal limits are advisory (D-006) and decide nothing.
  // T-400.10: a missing figure is UNAVAILABLE, never a number or ₹0. "By risk" is against your 1R available (1R less what today's
  // tracked trades used of the daily budget); "by cash" against Kite live cash; "by capital" against the capital cap.
  const rs = v => (num(v) ? money(v) : 'UNAVAILABLE');
  const sizingText = s => {
    const unit = s.unit === 'shares' ? 'shares' : 'lots', one = unit === 'shares' ? 'share' : 'lot';
    const n = v => (num(v) ? v.toLocaleString('en-IN', {maximumFractionDigits: 1}) : 'UNAVAILABLE');
    const binding = s.binding_text || (Array.isArray(s.binding) ? s.binding.join(' and ') : s.binding);
    if (s.fit === 'DOES_NOT_FIT') return `Sizing (info): does not fit${binding ? ` by ${binding}` : ''} · one ${one} ${rs(s.one_lot_notional)}${s.reason ? ` · ${s.reason}` : ''}`;
    if (s.fit === 'UNAVAILABLE' || !num(s.lots_that_fit)) {
      const atMost = s.at_most && num(s.at_most.lots) ? ` · at most ${s.at_most.lots} ${unit} by ${s.at_most.by}` : '';
      return `Sizing (info): ${s.text || `lots that fit UNAVAILABLE${s.reason ? ` · ${s.reason}` : (s.notes || [])[0] ? ` · ${s.notes[0]}` : ''}${atMost}`}`;
    }
    return `Sizing (info): ${n(s.lots_that_fit)} ${unit} (by risk ${n(s.lots_that_fit_by_risk)} · by cash ${n(s.lots_that_fit_by_cash)} · by capital ${n(s.lots_that_fit_by_capital)}${binding ? ` · binding ${binding}` : ''})`
      + ` · 1R available ${rs(s.one_r_available)}${num(s.one_lot_notional) ? ` · one ${one} ${money(s.one_lot_notional)}` : ''}${num(s.required_reward_risk) ? ` · needs R:R ≥ ${s.required_reward_risk}` : ''}`;
  };
  const isNewSizing = s => s && typeof s === 'object' && ('fit' in s || s.information_only);
  // Personal positions (levels.risk_block): `budget` is 1R (Kite start-of-day cash x your risk_pct), null with budget_reason when unknown.
  const lotsFit = s => (isNewSizing(s) ? sizingText(s) : s && typeof s === 'object'
    ? `Risk at stop ${rs(s.risk_at_stop)} · 1R ${rs(s.budget)}${!num(s.budget) && s.budget_reason ? ` (${s.budget_reason})` : ''} · ${num(s.lots_that_fit) ? `${s.lots_that_fit} lot(s) fit 1R` : 'lots that fit UNAVAILABLE'}${s.size_text ? ` · ${s.size_text}` : s.flag ? ` · ${words(s.flag)}` : ''}` : '');
  // T-331 (R-096): the server's early-exit warning (config/early_exit.yaml), shown as text only; the rule stop is unchanged.
  const earlyExitText = r => {
    const w = !r.closing && r.early_exit && Array.isArray(r.early_exit.active) ? r.early_exit.active[0] : null;
    return w ? `Early-exit warning: review the position (not a stop; uncalibrated): ${w.reason}${r.early_exit.active.length > 1 ? ` (+${r.early_exit.active.length - 1} more)` : ''}` : '';
  };
  // T-335: the idea / position `stop` is the CURRENT stop (it trails to cost and to the previous target); the stop at entry is
  // `initial_stop`. A trailed stop at or above entry is protection, not an error. Text only; no rule is changed here.
  // Contract lot size straight from the payload via lotOf (desk-format.js); never assumed.
  const lotFig = n => (n ? [['Lot', String(n)]] : []);
  function posDesc(r) {
    const t = r.targets || [], now = r.current_stop ?? r.trailing_stop;
    const v = r.verdict;
    return {key: `pos:${r.key}`, kind: 'position', title: r.name || r.tradingsymbol || '—', tradingsymbol: r.tradingsymbol, exchange: r.exchange,
      sub: `${r.side || ''} ${num(r.quantity) ? r.quantity : ''} @ ${price(r.avg_price)}${lotOf(r.lot_size) ? ` · Lot ${lotOf(r.lot_size)}` : ''}${r.closing ? ' · closed' : ''}`,
      token: r.instrument_token, ideaId: r.link?.idea_id || null, instrument: 'contract', optionLike: r.kind === 'OPTION' || r.exchange === 'NFO',
      levels: {entry: r.avg_price, stop: r.stop ?? now, trail: num(now) && num(r.stop) && now !== r.stop ? now : null, targets: t},
      headline: r.closing ? 'Position closed' : v?.action ? `${v.action}${v.headline ? ` — ${v.headline}` : ''}` : 'Verdict unavailable (the Tracker needs LTP, average price and a stop)',
      tone: r.closing ? 'na' : VERDICT_TONE[v?.action] || 'na',
      figures: [['LTP', price(r.ltp)], ['Open P&L', `${signedMoney(r.pnl)}${num(r.pnl_pct) ? ` (${r.pnl_pct > 0 ? '+' : ''}${r.pnl_pct.toFixed(1)}%)` : ''}`],
        ['Avg', price(r.avg_price)], ...lotFig(lotOf(r.lot_size)), ['Current stop', price(now ?? r.stop)], ...(initialStopText(r) ? [['Initial stop', price(r.initial_stop)]] : []),
        ['T1', price(t[0])], ['T2', price(t[1])]],
      lines: [earlyExitText(r), levelsIssueText(r), lotsFit(r.sizing), r.opened_at ? `Opened ${stamp(r.opened_at)}` : 'Carried from an earlier session',
        ...(r.idea?.reasons || []).slice(0, 3)].filter(Boolean), stale: r.quote_stale};
  }
  function waitDesc(w) {
    const idea = w.idea || {};
    return {key: `wait:${w.key}`, kind: 'waiting', title: idea.name || w.tradingsymbol || w.idea_id, tradingsymbol: w.tradingsymbol, exchange: 'NFO',
      sub: `${triggeredTime(idea)} · approved ${stamp(w.approved_at)} · waiting for your entry${lotOf(idea.contract?.lot_size, idea.lot_size) ? ` · Lot ${lotOf(idea.contract?.lot_size, idea.lot_size)}` : ''}`, token: idea.instrument_token, ideaId: w.idea_id, instrument: 'contract', optionLike: true,
      levels: {entry: idea.entry, stop: idea.stop, trail: null, targets: idea.targets || []},
      headline: w.entry_condition || 'Approved — waiting for entry', tone: 'na',
      figures: [['Entry', price(idea.entry)], ['SL', price(idea.stop)], ['T1', price((idea.targets || [])[0])], ['T2', price((idea.targets || [])[1])]],
      lines: [leftText(w.lapse_at), ...(idea.reasons || []).slice(0, 3)]};
  }
  function itemDesc(item, watch) {
    const {pay, c, entry, stop, targets, rr, idea} = itemLevels(item);
    if (watch) {
      const rows = [];
      for (const [side, word, level, path] of [['CE', 'Above', pay.bullish_above, pay.upside], ['PE', 'Below', pay.bearish_below, pay.downside]]) {
        if (num(level)) rows.push(`${word} ${price(level)} → ${(path || []).map(v => price(v)).join(' → ') || 'no path levels'}${pay.contracts?.[side] ? ` · ${kiteName(pay.contracts[side])}` : ''}`);
      }
      return {key: `watch:${item.event_id}`, kind: 'watch', title: `${pay.symbol || item.symbol || 'NIFTY'} levels`, sub: `Watch · ${stamp(itemTimeIso(item))}`,
        note: 'Levels only — nothing to approve. The contract is named at the trigger unless shown.', headline: rows[0] || 'Index levels plan', tone: 'na',
        figures: [], lines: rows};
    }
    return {key: `q:${item.event_id}`, kind: 'idea', title: (c && (kiteName(c) || c.tradingsymbol)) || pay.symbol || item.symbol || item.title, tradingsymbol: c?.tradingsymbol, exchange: c?.exchange || 'NFO',
      sub: `${c?.option_type ? `BUY ${c.option_type}` : pay.side ? `${pay.side} stock` : words(item.category)} · idea ${stamp(itemTimeIso(item))}`,
      token: c?.instrument_token, ideaId: pay.idea_id || null, instrument: c ? 'contract' : 'underlying', optionLike: Boolean(c),
      levels: {entry, stop, trail: null, targets}, headline: `${words(pay.event_type || item.category)} · awaiting your decision`, tone: 'na',
      figures: [['Entry', price(entry)], ['SL', price(stop)], ['T1', price(targets[0])], ['T2', price(targets[1])], ['R:R', rr ? rr.toFixed(2) : '—'],
        ...lotFig(c ? lotOf(c.lot_size, item.liquidity?.lot_size) : null)],
      lines: (pay.detail?.reasons || idea?.reasons || []).slice(0, 3)};
  }
  function resolveDesc(key) {
    const sep = key.indexOf(':'), kind = key.slice(0, sep), id = key.slice(sep + 1);
    if (kind === 'ext') return extDesc && extDesc.key === key ? extDesc : null;   // T-310: a stock picked in the Scanner panel
    if (kind === 'pos') { const r = (monitor?.active || []).find(x => x.key === id); return r ? posDesc(r) : null; }
    if (kind === 'wait') { const w = (monitor?.waiting || []).find(x => x.key === id); return w ? waitDesc(w) : null; }
    const src = queueSource();
    const item = [...(src?.items || []), ...(src?.blocked || []), ...(src?.held || []), ...(src?.watch || [])].find(i => i.event_id === id);
    return item ? itemDesc(item, kind === 'watch') : null;
  }
  function markSelected() {
    activeRows.forEach((e, k) => e.tr.classList.toggle('is-selected', selectedKey === `pos:${k}`));
    waitRows.forEach((e, k) => e.row.classList.toggle('is-selected', selectedKey === `wait:${k}`));
    queueRows.forEach((e, k) => e.row.classList.toggle('is-selected', selectedKey === `q:${k}`));
    watchRows.forEach((e, k) => e.node.classList.toggle('is-selected', selectedKey === `watch:${k}`));
    window.dispatchEvent(new CustomEvent('desk-select', {detail: {key: selectedKey}}));
  }
  // T-310 (R-088): the Scanner panel shows ANY stock in the dock without touching the lists. Observation only: the
  // chart is the same /watch/chart source the position charts use; nothing here approves or orders anything.
  let extDesc = null;
  function selectSymbol(spec) {
    const symbol = String(spec?.symbol || '').toUpperCase();
    if (!symbol) return;
    // T-327 (R-093): the picks board passes {levels: {entry, stop, targets}, sub, headline} so the dock draws ENTRY / SL / T1-T3
    // through the same drawLevels path the positions use. Same symbol again with new levels: lines are redrawn, no reload.
    const lv = spec.levels && typeof spec.levels === 'object' ? spec.levels : null;
    extDesc = {key: `ext:${symbol}`, kind: 'ext', title: spec.label || symbol, tradingsymbol: symbol, exchange: 'NSE',
      sub: spec.sub || 'Scanner · observe-only · not an alert', token: spec.instrument_token, ideaId: null, instrument: 'underlying', optionLike: false,
      levels: lv ? {entry: lv.entry, stop: lv.stop, trail: null, targets: Array.isArray(lv.targets) ? lv.targets : []} : {},
      headline: spec.headline || 'Scanner selection: for observation, nothing to approve', tone: 'na',
      figures: Array.isArray(spec.figures) ? spec.figures : [], lines: Array.isArray(spec.lines) ? spec.lines : []};
    if (selectedKey === extDesc.key) dockRender(false); else selectKey(extDesc.key);
  }
  window.MIA_DESK = {selectSymbol, kiteSymbolBits, showChart: () => dockSec.scrollIntoView({block: 'nearest'})};
  function selectKey(key) {
    if (selectedKey === key) return;
    selectedKey = key;
    autoPicked = true;
    markSelected();
    dockRender(true);
  }
  // The first position (else first waiting / queue row) is selected once when nothing is selected; never again on its own.
  function autoSelect() {
    if (selectedKey || autoPicked) return;
    const first = (monitor?.active || []).find(r => !r.closing);
    const w = (monitor?.waiting || [])[0];
    const q = (queueSource()?.items || [])[0];
    const key = first ? `pos:${first.key}` : w ? `wait:${w.key}` : q ? `q:${q.event_id}` : null;
    if (!key) return;
    selectedKey = key;
    autoPicked = true;
    markSelected();
  }
  function dockRender(force) {
    let desc = selectedKey ? resolveDesc(selectedKey) : null;
    let gone = false;
    if (!desc && selectedKey && dock.last?.key === selectedKey) { desc = dock.last; gone = true; }   // the row left: keep its chart, say so
    dockSec.classList.toggle('dock-test', mode === 'replay' && desc && desc.kind !== 'position' && desc.kind !== 'waiting' && desc.kind !== 'ext');
    const sig = JSON.stringify([desc, gone, mode]);
    if (!force && sig === dock.sig) return;
    dock.sig = sig;
    const changed = !desc || !dock.desc || dock.desc.key !== desc.key;
    dock.desc = desc;
    window.dispatchEvent(new CustomEvent('dock-desc', {detail: {desc}}));   // R-089: context-panel.js mounts the market context beside the chart
    if (desc && !gone) dock.last = desc;
    if (!desc) {
      dockTitle.textContent = 'Chart';
      dockSub.textContent = '';
      dockCopy.replaceChildren();
      dockLevels.replaceChildren();
      dockDetail.replaceChildren();
      dockEmpty.hidden = false;
      dockEmpty.textContent = 'Select a trade or an idea to see its chart. Selecting never reorders the lists.';
      setText(dockStatus, '');
      return;
    }
    setText(dockTitle, desc.title);
    setText(dockSub, gone ? 'previous selection closed' : desc.sub);
    dockCopy.replaceChildren(...(desc.tradingsymbol ? kiteSymbolBits({tradingsymbol: desc.tradingsymbol, exchange: desc.exchange}) : []));
    const chips = [];
    const l = desc.levels || {};
    if (num(l.entry)) chips.push(['Entry', price(l.entry), 'entry']);
    if (num(l.trail)) { chips.push(['SL', price(l.stop), 'sl-old']); chips.push(['SL↑', price(l.trail), 'trail']); } else if (num(l.stop)) chips.push(['SL', price(l.stop), 'sl']);
    (l.targets || []).slice(0, 3).forEach((t, i) => { if (num(t)) chips.push([`T${i + 1}`, price(t), 'target']); });
    dockLevels.replaceChildren(...chips.map(([k, v, cls]) => { const s = el('span', `dock-lvl lvl-${cls}`); s.append(el('em', null, k), document.createTextNode(` ${v}`)); return s; }));
    const detail = [el('p', `mon-verdict-line tone-${desc.tone || 'na'}`, desc.headline || '')];
    if (desc.figures?.length) {
      const grid = el('div', 'dock-figures');
      desc.figures.forEach(([k, v]) => { const f = el('span', 'dock-fig'); f.append(el('em', null, k), el('strong', null, v)); grid.appendChild(f); });
      detail.push(grid);
    }
    (desc.lines || []).forEach(t => detail.push(el('p', 'mon-facts', t)));
    dockDetail.replaceChildren(...detail);
    if (desc.note) {
      dockEmpty.hidden = false;
      dockEmpty.textContent = desc.note;
      setText(dockStatus, '');
      return;
    }
    if (changed && !dock.picked) dock.tf = desc.optionLike ? '5m' : '15m';
    syncTabs();
    if (changed || force) dockLoad(true);
    else if (dock.chart && dock.series) drawLevels(desc.levels || {}, dock.candles || []);   // trail moved: redraw lines only
  }
  function drawLevels(l, candles) {
    if (!dock.series) return;
    dock.lines.forEach(line => { try { dock.series.removePriceLine(line); } catch {} });
    dock.lines = [];
    const rows = [];
    const add = (label, p, color, style = 0, width = 2) => { if (num(p) && p > 0) rows.push({label, price: p, color, style, width}); };
    add('Entry', l.entry, '#38bdf8');
    if (num(l.trail)) { add('SL', l.stop, '#ef4444', 1, 1); add('SL↑', l.trail, '#f59e0b'); } else add('SL', l.stop, '#ef4444');
    (l.targets || []).slice(0, 3).forEach((t, i) => add(`T${i + 1}`, t, '#22c55e', 2));
    const highs = candles.map(c => c.high).filter(num), lows = candles.map(c => c.low).filter(num);
    const span = (highs.length ? Math.max(...highs) : 0) - (lows.length ? Math.min(...lows) : 0) || 1;
    rows.sort((a, b) => a.price - b.price);
    const groups = [];
    rows.forEach(r => { const g = groups.at(-1); if (g && r.price - g.at(-1).price < span * 0.035) g.push(r); else groups.push([r]); });
    groups.forEach(g => g.forEach((r, i) => dock.lines.push(dock.series.createPriceLine({price: r.price, color: r.color, lineWidth: r.width, lineStyle: r.style,
      axisLabelVisible: i === 0, title: i === 0 ? g.map(x => `${x.label} ${price(x.price)}`).join(' · ') : ''}))));
  }
  // never leave the previous instrument's candles on screen under a new title
  function dockNoChart(text) {
    if (dock.series) { dock.series.setData([]); dock.vwap?.setData([]); dock.lines.forEach(l => { try { dock.series.removePriceLine(l); } catch {} }); dock.lines = []; dock.loadedKey = null; }
    dockEmpty.hidden = false;
    dockEmpty.textContent = text;
    setText(dockStatus, text);
  }
  async function dockLoad(force) {
    const desc = dock.desc;
    if (!desc || desc.note) return;
    if (dock.busy) { dock.again = true; return; }
    const spec = TFS.find(t => t[0] === dock.tf) || TFS[1];
    // positions and approved ideas are LIVE instruments: their chart stays live even during a Replay excursion
    const watchOk = Number(desc.token) > 0 && (mode === 'live' || desc.kind === 'position' || desc.kind === 'waiting' || desc.kind === 'ext');
    let url, note = '';
    if (watchOk) url = `/api/orchestrator/watch/chart?instrument_token=${Number(desc.token)}&timeframe=${spec[1]}`;
    else if (desc.ideaId) {
      let tf = spec[2];
      if (!tf) { tf = '5m'; note = ' · 1m is not stored for this idea, showing 5m'; }
      url = `/api/orchestrator/ideas/${encodeURIComponent(desc.ideaId)}/chart?mode=${mode}&instrument=${desc.instrument === 'contract' ? 'contract' : 'underlying'}&timeframe=${tf}`;
    } else { dockNoChart('No chart source for this row (no contract token and no linked idea).'); return; }
    const requested = `${desc.key}|${dock.tf}`;
    dock.busy = true;
    if (!dock.series) setText(dockStatus, 'Loading chart…');
    try {
      const response = await fetch(url);
      const data = await window.readMarketJson(response);
      if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'unavailable');
      if (`${dock.desc?.key}|${dock.tf}` !== requested) return;   // the selection moved on while this was loading
      if (!window.LightweightCharts) throw new Error('chart library unavailable');
      const candles = data.candles || [];
      if (!dock.chart) {
        dock.chart = window.MIA_CHART.create(dockArea, {autoSize: true,
          layout: {background: {color: '#13131e'}, textColor: '#dce6f2'},
          grid: {vertLines: {color: '#263044'}, horzLines: {color: '#263044'}},
          timeScale: {timeVisible: true, secondsVisible: false, tickMarkFormatter: window.MIA_IST.tick},
          localization: {locale: 'en-IN', timeFormatter: t => new Date(Number(t) * 1000).toLocaleString('en-IN', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false})}});
        dock.series = dock.chart.addCandlestickSeries();
        dock.vwap = dock.chart.addLineSeries({color: '#ffffff', lineWidth: 1, priceLineVisible: false, lastValueVisible: false});
        dock.overlays = window.MIA_OVERLAYS.add(dock.chart, [], dockLegend);
      }
      const first = dock.loadedKey !== requested;
      dock.candles = candles;
      dock.series.setData(candles);
      dock.vwap.setData(dock.tf === '1D' ? [] : (data.vwap || []));
      window.MIA_OVERLAYS.update(dock.overlays, candles);
      dock.series.setMarkers(window.MIA_OVERLAYS.markers(data.markers));
      drawLevels(desc.levels || {}, candles);
      if (first) { dock.chart.timeScale().fitContent(); dock.loadedKey = requested; }
      dockEmpty.hidden = candles.length > 0;
      if (!candles.length) dockEmpty.textContent = 'No closed candles for this timeframe yet.';
      else dockEmpty.textContent = '';
      const lastTime = candles.at(-1)?.time;
      setText(dockStatus, `${mode === 'replay' && !watchOk ? 'REPLAY · TEST DATA · ' : ''}${dock.tf} closed candles${lastTime ? ` · last ${hhmm(new Date(lastTime * 1000).toISOString())} IST` : ''}${desc.stale ? ' · LTP stale' : ''}${note}`);
    } catch (error) {
      dockNoChart(`Chart unavailable: ${error.message}`);
    } finally {
      dock.busy = false;
      if (dock.again) { dock.again = false; dockLoad(true); }
    }
  }
  setInterval(() => { if (!document.hidden && !host.hidden && dock.desc && !dock.desc.note) dockLoad(false); }, 30000);

  // ── MIA paper idea cards ──────────────────────────────────────────────────────────────────────────────────────────
  function stockShort(idea) { return ideaSegment(idea) === 'STOCK' && side(idea) === 'SELL'; }
  function visible(idea) { return shortsBox.checked || !stockShort(idea); }
  function side(idea) { return idea.kind === 'OPTION' ? 'BUY' : (idea.side || 'UNKNOWN'); }
  const targetHit = idea => (idea.events || []).some(e => /^TARGET(?:_\d+)?_HIT$/.test(e.type));
  const triggered = idea => (idea.events || []).some(e => e.type === 'ACTIVATED' || e.type === 'NEW_IDEA');
  const ideaEventAt = (idea, re, last = false) => {
    const events = (Array.isArray(idea?.events) ? idea.events : []).filter(e => re.test(String(e?.type || '').toUpperCase()) && e.at);
    return (last ? events.at(-1) : events[0])?.at || null;
  };
  const ideaTime = (label, at) => `${label} ${at ? `${stamp(at)} IST` : 'time unavailable'}`;
  const triggeredTime = idea => ideaTime('Triggered', ideaEventAt(idea, /^(ACTIVATED|NEW_IDEA)$/) || idea?.entry_at || null);
  // Mirrors /ideas?notified_only: an inbox event is not proof of Telegram delivery.
  const notified = idea => idea.notify !== false && (idea.events || []).some(e => !(idea.silent_events || []).includes(e.event_id));
  const NOT_LIVE = new Set(['EXPIRED', 'INVALID_CONTRACT']);

  function identityText(idea) {
    const c = idea.contract;
    if (c) return `NFO:${c.tradingsymbol} · underlying ${c.underlying} · expiry ${c.expiry_display} · strike ${c.strike_display} · ${c.option_type} · lot ${c.lot_size}`;
    return `NSE:${idea.symbol} · cash equity · ${idea.horizon === 'SHORT_TERM' ? 'Short Term (POSITIONAL 1-3 months, NOT intraday)' : 'Flash Trade (POSITIONAL 0-10 days, NOT intraday)'}`;
  }
  function invalidationText(idea) {
    if (idea.kind === 'OPTION') {
      const pe = idea.contract?.option_type === 'PE';
      const initial = idea.events?.[0]?.detail?.stop ?? idea.stop;
      return `${idea.symbol} trading ${pe ? 'back above' : 'back below'} ${money(idea.underlying_invalidation)}, or the premium falling to the stop ${money(initial)}. After Target 1 the stop moves to cost; after Target 2 to Target 1.`;
    }
    return `${idea.side === 'BUY' ? 'A trade below' : 'A trade above'} ${money(idea.stop)} (current stop). A flash trade converts to Short Term only while the daily trend holds; the flash loss is then recorded. POSITIONAL, not intraday: on an intraday-only desk exit by the session close.`;
  }
  // 8 Oct 2026 (user: overnight carry allowed): carried option idea facts (desk-model.js carryFacts, calendar from GET /desk/day-policy)
  const carryOf = idea => { try { return window.MIA_DESK_MODEL?.carryFacts?.(idea, window.MIA_ALERT_FX?.dayPolicy?.()?.calendar || null, Date.now()) || null; } catch { return null; } };
  const cardSig = idea => JSON.stringify([(carryOf(idea) || {}).notes || null, idea.status, idea.stored_status, idea.contract_state, idea.contract_reason,
    (idea.events || []).length, idea.events?.at(-1)?.event_id, idea.stop, idea.initial_stop, idea.stop_trailed, idea.levels_valid, idea.levels_issue, idea.targets, idea.approval, notified(idea), idea.score]);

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
    if (lotOf(idea.contract?.lot_size)) chips.appendChild(el('span', 'idea-chip idea-lot', `Lot ${lotOf(idea.contract.lot_size)}`));
    chips.append(el('span', 'idea-chip idea-paper', 'PAPER · not your trade'),
      el('span', 'idea-status', `${idea.status}${last?.type ? ` · ${words(last.type)}` : ''}`),
      el('span', `idea-notify ${notified(idea) ? 'is-notified' : 'is-tracked'}`, notified(idea) ? 'INBOX EVENT' : 'TRACKED ONLY'));
    if (NOT_LIVE.has(idea.status) || NOT_LIVE.has(idea.contract_state)) {
      chips.appendChild(Object.assign(el('span', 'idea-chip is-invalid', `contract ${words(idea.contract_state || idea.status).toLowerCase()}`),
        {title: idea.contract_reason || 'Contract no longer listed'}));
    } else if (idea.contract_state === 'UNVERIFIED') {
      chips.appendChild(Object.assign(el('span', 'idea-chip is-unverified', 'contract not verified'),
        {title: idea.contract_reason || 'Instrument list unavailable (no Kite session)'}));
    } else if (/^verified \d{2}:\d{2}/.test(String(idea.contract_reason || ''))) {   // 8 Oct: the last successful check, with its time
      chips.appendChild(Object.assign(el('span', 'idea-chip', `contract ${String(idea.contract_reason).slice(0, 18).replace(/ IST.*/, '')}`), {title: idea.contract_reason}));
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
    if (levelsIssueText(idea)) chips.appendChild(Object.assign(el('span', 'idea-chip is-invalid', levelsIssueText(idea)), {title: 'The levels stored for this idea are not coherent (stop below entry below Target 1 for a buy). It is never approvable.'}));
    const carry = carryOf(idea);
    if (carry) {
      chips.appendChild(Object.assign(el('span', 'idea-chip is-carried', 'CARRIED OVERNIGHT'), {title: carry.notes.join(' ')}));
      if (carry.dte !== null) chips.appendChild(Object.assign(el('span', `idea-chip${carry.dteLow ? ' is-invalid' : ''}`, `${carry.dte} trading day${carry.dte === 1 ? '' : 's'} to expiry`), {title: carry.dteText}));
    }
    chips.appendChild(el('span', 'idea-when', triggeredTime(idea)));
    const kpis = el('div', 'idea-kpis');
    const ps = paperStop(idea);   // 8 Oct 2026: "Current stop (trailed)" + the stop at entry beside it
    for (const [name, value, sub] of [['Entry', money(idea.entry)], [ps.label, money(idea.stop), ps.sub],
      ['Targets', (idea.targets || []).map(money).join(' / ') || '—'], ['Rank points (uncalibrated, not a probability)', idea.score != null ? String(idea.score) : '—']]) {
      const cell = el('div', 'idea-kpi');
      cell.append(el('span', 'idea-kpi-label', name), el('span', 'idea-kpi-value', value));
      if (sub) cell.appendChild(el('span', 'idea-kpi-sub', sub));
      kpis.appendChild(cell);
    }
    summary.append(head, chips, kpis, el('div', 'idea-expand', 'Evidence, lifecycle & charts ›'));
    return summary;
  }
  function cardInfo(idea) {
    const info = el('div', 'idea-info');
    const identity = el('p', 'idea-identity', `Instrument: ${identityText(idea)}`);
    const opened = idea.events[0]?.detail || {};
    const initialStop = num(idea.initial_stop) ? idea.initial_stop : opened.stop ?? idea.stop;
    const stopText = initialStop === idea.stop ? `Current stop ${money(idea.stop)}` : `Initial stop ${money(initialStop)} · Current stop ${money(idea.stop)}`;
    const targets = (idea.horizon === 'SHORT_TERM' && opened.targets) ? `${opened.targets.map(money).join(' / ')} → revised ${idea.targets.map(money).join(' / ')}` : (idea.targets || []).map(money).join(' / ');
    const levels = el('p', 'idea-levels', `Entry ${money(idea.entry)} · ${stopText} · Target${(idea.targets || []).length > 1 ? 's' : ''} ${targets}`);
    const why = el('div', 'idea-commentary');
    if (NOT_LIVE.has(idea.status)) why.appendChild(el('p', 'approval-invalid', `Not live: ${idea.contract_reason || words(idea.status).toLowerCase()} (stored status ${idea.stored_status || '—'}).`));
    const carry = carryOf(idea);
    if (carry) { why.appendChild(el('h4', null, 'Carried overnight')); const ul = el('ul', 'idea-carry'); carry.notes.forEach(t => ul.appendChild(el('li', null, t))); why.appendChild(ul); }
    why.append(el('h4', null, 'Why it triggered'));
    const reasons = el('ul');
    (idea.events[0]?.detail?.reasons || idea.reasons || []).forEach(r => reasons.appendChild(el('li', null, r)));
    why.append(reasons, el('h4', null, 'What invalidates it'), el('p', null, invalidationText(idea)), el('h4', null, 'Lifecycle'));
    const timeline = el('ol', 'idea-timeline');
    idea.events.forEach(e => timeline.appendChild(el('li', null, `${ist(e.at)} · ${words(e.type)} at ${money(e.price)}`)));
    why.appendChild(timeline);
    info.append(identity, levels, why);
    const ctxBlock = window.MIA_CONTEXT?.evidence({symbol: idea.contract?.underlying || idea.symbol, side: idea.contract?.option_type, strike: Number(idea.contract?.strike), action: 'BUY'});   // R-089: Insight context, read now
    if (ctxBlock) info.appendChild(ctxBlock);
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
        if (r.narrative) { const p = el('p', 'idea-narrative'); p.append(aiChip(document), ' ', r.narrative); reviewOut.appendChild(p); }   // AI text: chip, no model name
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
        `${buy ? '▲ BUY' : '▼ SELL'} ${r.symbol} ${buy ? 'above' : 'below'} ${money(r.trigger)} · ${r.distance_atr} ATR away · scan ${r.as_of ? `${stamp(r.as_of)} IST` : 'time unavailable'}`);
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
      const watchAt = ideaEventAt(idea, /^(WATCHLIST|WATCH|WATCH_ONLY|PLAN)$/) || idea.first_seen || idea.created_at || idea.events[0]?.at;
      const gone = isExpired(idea);
      const why = NOT_LIVE.has(idea.status) ? ` · ${(idea.contract_reason || words(idea.status)).toLowerCase()}` : gone ? ' · expired' : ' · pending';
      const text = idea_ ? `${kiteName(idea.contract)} · BUY ${idea_.detail?.condition || 'above'} ${money(idea_.price)} · trigger set ${idea_.at ? `${stamp(idea_.at)} IST` : 'time unavailable'}${why}`
        : `${kiteName(idea.contract)} · ${ideaTime('watching since', watchAt)}${gone ? why : ''}`;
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
    // 8 Oct 2026: newest first (immutable trigger time), as every other list on the desk
    return {source, all, live: trig.filter(i => i.status === 'ACTIVE').sort(newestEntryFirst), history: trig.filter(i => i.status !== 'ACTIVE').sort(newestEntryFirst)};
  }
  function renderIdeas(reloadCharts) {
    const {source, all, live, history} = ideaLists();
    renderPending(source);
    pendingSummary.textContent = pendingStrip.querySelector('h3')?.textContent || 'Watchlist & pending setups';
    setText(trackedLabel.lastChild, ` Untracked (${all.filter(i => !notified(i)).length})`);
    setText(ideasSummary, `MIA ideas (paper) · ${live.length} open · ${history.length} in history — MIA's recorded rule ideas, not your trades`);
    setText(liveHead, `Triggered (paper) · ${live.length} · newest first by trigger time`);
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
    const box = el('div', `approval-gate gate-${v.verdict === 'ELIGIBLE' ? 'na' : shadow ? 'na' : 'block'}`);   // amber while thresholds are UNCALIBRATED
    const head = el('div', 'idea-row');
    head.appendChild(el('span', 'gate-chip', v.verdict === 'ELIGIBLE' ? 'Backtest gate: passed UNCALIBRATED thresholds'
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
        + ` · stressed ${fmt(v.stressed_expectancy)} · max DD ${fmt(v.max_dd)} · T1 ${typeof v.t1_rate !== 'number' ? '—' : (v.n ?? 0) < 20 ? `too few to judge (n=${v.n ?? 0})` : `${Math.round(v.t1_rate * 100)}%`}`   // FT-42: no rate from a handful of trades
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
  // T-363 (S-013): the chip shows the REAL verdict. PASS only when every check ran; any unavailable check makes it
  // UNAVAILABLE (incomplete), never green. BLOCKED when a check failed.
  function gateVerdict(g) { return window.MIA_FMT.gateVerdict(g); }   // T-389.3: one implementation, in desk-format.js
  function gateBlock(item) {
    const g = item.risk_gate;
    if (!g || g.verdict === 'N/A') return null;
    const gv = gateVerdict(g);
    const box = el('div', `approval-gate gate-${gv.cls}`);
    const head = el('div', 'idea-row');
    // F4-8: a PASS on a watchlist event (levels only, quote checks UNAVAILABLE) must not read like an approval.
    const watchOnly = gv.text === 'PASS' && item.payload?.event_type === 'WATCHLIST';
    head.appendChild(Object.assign(el('span', 'gate-chip', watchOnly ? 'Risk checks PASS · watch only' : gv.unavailable ? `Risk checks UNAVAILABLE · INCOMPLETE: ${gv.unavailable} check${gv.unavailable === 1 ? '' : 's'} could not run` : `Risk checks ${gv.text} · ${gv.ran} of ${gv.total} evaluated`),
      watchOnly ? {title: 'A watchlist event has no entry to approve; checks that need a live quote are shown as unavailable.'} : {}));
    const checks = g.checks || [];
    const passed = checks.filter(c => c.status === 'PASS');
    if (passed.length) head.appendChild(Object.assign(el('span', 'idea-chip', `${passed.length}/${checks.length} checks passed (no limit breached; advisory limits are not enforced)`),
      {title: passed.map(c => `${c.label}: ${c.reason}`).join('\n')}));
    const versions = [ideasConfigVersion && `ideas ${ideasConfigVersion}`, g.config_source?.version && `risk ${g.config_source.version}`,
      g.config_source?.mode && `mode ${g.config_source.mode}`].filter(Boolean).join(' · ');
    if (versions) head.appendChild(Object.assign(el('span', 'gate-config', versions), {title: 'Config versions this verdict was computed with (config/ideas.yaml, config/risk.yaml idea_gate)'}));
    box.appendChild(head);
    const advisory = new Set(riskLimits.idea_gate?.advisory_checks || []);
    // user 9 Oct 2026: a ban check passed against the previous trading day's list is listed too, amber, with its label
    const shown = checks.filter(c => c.status === 'FAIL' || c.status === 'UNAVAILABLE' || c.basis === 'PREVIOUS_DAY');
    if (shown.length) {
      const ul = el('ul', 'gate-checks');
      shown.forEach(c => {
        if (c.status === 'PASS' && c.basis === 'PREVIOUS_DAY') { ul.appendChild(el('li', 'is-previous-day', `! ${c.label}: ${c.reason}`)); return; }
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
    const negative = mine?.n && mine.expectancy_rupees < 0;
    if (negative) box.appendChild(el('span', 'bt-loses', `LOSES MONEY in MIA's own backtest: ${money(mine.expectancy_rupees)} per lot after costs, n ${mine.n}`));
    box.appendChild(el('span', `bt-text${negative ? ' is-neg' : ''}`, text));
    box.appendChild(el('span', 'bt-status', `${key && key.startsWith('REAL_OPTION') ? 'REAL option prices' : 'MODELLED option prices'} · UNPROVEN`));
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
    const rrT1 = num(entry) && num(stop) && num(targets[0]) && entry !== stop ? Math.abs(targets[0] - entry) / Math.abs(entry - stop) : null;
    // T-349: the server sends reward_risk on the basis the gate used (risk.yaml entry.rr_basis) with rr_used / rr_t1..3;
    // without it (older server, replay) fall back to the first target, labelled as such.
    const serverRR = num(item.reward_risk) ? item.reward_risk : null;
    const rr = serverRR ?? rrT1;
    const rrLabel = serverRR !== null ? (item.rr_used === 'blended' ? 'blended' : `to ${item.rr_used || 'T1'}`) : 'to T1';
    const rrTip = [['T1', item.rr_t1 ?? rrT1], ['T2', item.rr_t2], ['T3', item.rr_t3]].filter(([, v]) => num(v)).map(([k, v]) => `${k} ${Number(v).toFixed(2)}`).join(', ');
    return {pay, idea, c, d, entry, stop, targets, rr, rrLabel, rrTip};
  }
  // T-278 / T-318 / T-335: server blockers on an entry card (blocked_by LIQUIDITY_THIN / LIQUIDITY_NO_QUOTE / INVALID_LEVELS).
  // The server answers 409 to an approve anyway and there is no override, so the button is disabled with the reason
  // (approveBlockReason, desk-format.js).
  // Compact live-quote line for an option entry: verdict chip, spread %, volume and OI in lots against the configured limits.
  function quoteLine(item) {
    const q = item.liquidity;
    if (!q || typeof q !== 'object') return null;
    const verdict = String(q.verdict || 'NO_QUOTE').toUpperCase(), lim = q.limits || {};
    const line = el('p', 'approval-quote');
    const chip = el('span', `idea-chip quote-chip quote-${verdict.toLowerCase()}`, `Quote ${words(verdict)}`);
    chip.title = (q.reasons || []).join('\n') || `Live quote ${verdict}`;
    const lim_ = (v, unit) => (num(v) ? ` (limit ${unit === '%' ? `≤ ${v}%` : `≥ ${v}`})` : '');
    const text = verdict === 'NO_QUOTE' && !num(q.spread_pct) ? 'no usable live quote — fail closed'
      : `spread ${pctText(q.spread_pct)}${lim_(lim.max_spread_pct, '%')} · volume ${lotsText(q.volume_lots)} lots${lim_(lim.min_volume_lots)} · OI ${lotsText(q.oi_lots)} lots${lim_(lim.min_oi_lots)}`;
    line.append(chip, el('span', 'quote-text', text));
    if (q.as_of) line.appendChild(el('span', 'quote-asof', ` · as of ${stamp(q.as_of)}`));
    if (verdict !== 'OK' && (q.reasons || []).length) line.title = q.reasons.join('\n');
    return line;
  }
  // T-179 approval card: contract, levels, 1-lot risk against the daily loss limit, reasons, invalidation and the
  // idea chart. Built only when the row is opened.
  function approvalBody(row, item, handles) {
    const {pay, idea, c, d, entry, stop, targets, rr, rrLabel, rrTip} = itemLevels(item);
    const box = el('div', 'approval');
    const head = el('div', 'idea-row');
    if (c?.option_type) head.appendChild(el('span', 'idea-side', `BUY ${c.option_type} · ${c.option_type === 'PE' ? 'bearish' : 'bullish'}`));
    else if (pay.side) head.appendChild(el('span', 'idea-side', `${pay.side} · stock`));
    if (!c && pay.symbol && itemSegment(item) === 'STOCK') head.append(...profileChips(pay.symbol));
    if (c?.tradingsymbol) head.append(el('strong', 'idea-label', kiteName(c) || c.tradingsymbol));
    head.appendChild(el('span', 'idea-chip', words(pay.event_type || item.category)));
    const expiry = kiteExpiry(c?.expiry) || c?.expiry_display;
    if (expiry) head.appendChild(el('span', 'idea-chip', `exp ${expiry}`));
    if (c && lotOf(c.lot_size, item.liquidity?.lot_size)) head.appendChild(el('span', 'idea-chip idea-lot', `Lot ${lotOf(c.lot_size, item.liquidity?.lot_size)}`));
    if (item.contract_state && item.contract_state !== 'VALID') head.appendChild(el('span', `idea-chip ${item.contract_state === 'UNVERIFIED' ? 'is-unverified' : 'is-invalid'}`,
      item.contract_state === 'UNVERIFIED' ? 'contract not verified' : `contract ${words(item.contract_state).toLowerCase()}`));
    head.appendChild(Object.assign(el('span', 'idea-chip is-unproven', 'UNPROVEN rule match'), {title: 'A rule matched. No statistical edge is shown for this setup; see the backtest line (n, sign after costs, modelled or real) before deciding. Education, not advice.'}));
    box.appendChild(head);
    const blockWhy = approveBlockReason(item);
    if (blockWhy) box.appendChild(el('p', 'approval-invalid approval-blocked', `Cannot be approved: ${blockWhy}. No override.`));
    const quote = quoteLine(item);
    if (quote) box.appendChild(quote);
    if (isNewSizing(item.sizing)) {
      const sz = el('p', `approval-sizing${item.sizing.fit === 'DOES_NOT_FIT' ? ' is-nofit' : ''}`, sizingText(item.sizing));
      sz.title = 'Information only (D-006): lots that fit your 1R available, your Kite cash and the capital cap at the technical stop, with charges and slippage. The stop is never tightened and nothing is enforced.';
      box.appendChild(sz);
    }
    const gate = gateBlock(item);
    if (gate) box.appendChild(gate);
    const backtest = backtestBlock(item);
    if (backtest) box.appendChild(backtest);
    const backtestGate = backtestGateBlock(item);
    if (backtestGate) box.appendChild(backtestGate);
    const ctxBlock = window.MIA_CONTEXT?.evidence({symbol: c?.underlying || pay.symbol, side: c?.option_type, strike: Number(c?.strike), action: 'BUY'});   // R-089: Insight context, read now
    if (ctxBlock) box.appendChild(ctxBlock);
    if (num(entry) || num(stop) || targets.length) {
      const kpis = el('div', 'idea-kpis');
      const lotRisk = num(entry) && num(stop) && c?.lot_size ? Math.abs(entry - stop) * c.lot_size : null;
      const minRR = riskLimits.min_risk_reward;
      for (const [name, value] of [['Entry', num(entry) ? price(entry) : '—'], ['Stop', num(stop) ? price(stop) : '—'],
        ['Targets', targets.map(price).join(' / ') || '—'], ['Reward : risk', rr ? `${rrLabel === 'to T1' || !num(item.rr_t1) ? '' : `T1 ${Number(item.rr_t1).toFixed(2)} · `}${rr.toFixed(2)} (${rrLabel})` : '—']]) {
        const cell = el('div', 'idea-kpi');
        cell.append(el('span', 'idea-kpi-label', name), el('span', 'idea-kpi-value', value));
        if (name === 'Reward : risk' && rr && num(minRR) && rr < minRR) {
          cell.classList.add('is-over');
          cell.title = `Below the configured minimum ${minRR} (risk.yaml entry.min_risk_reward)`;
        }
        if (name === 'Reward : risk' && rr) {
          const sz = item.sizing && typeof item.sizing === 'object' ? item.sizing : {}, be = sz.break_even_hit_rate_after_costs;
          cell.title = `${cell.title ? cell.title + '. ' : ''}Break-even hit rate after costs ${num(be) ? `${Math.round(be * 100)}%` : 'UNAVAILABLE'}`
            + `${num(be) && sz.break_even_target ? ` (at ${sz.break_even_target})` : ''} · about ${Math.round(100 / (1 + rr))}% at ${rr.toFixed(2)} before costs`;
        }
        if (name === 'Reward : risk' && rrTip) cell.title = `${cell.title ? cell.title + '. ' : ''}R:R ${rrTip}`;
        kpis.appendChild(cell);
      }
      box.appendChild(kpis);
      if (lotRisk != null) {
        // T-400.10: one lot's all-in loss is compared with your 1R AVAILABLE (never with the daily amount); the daily budget
        // left is its own fact. ADVISORY (D-006): nothing is blocked. Unknown is UNAVAILABLE with the server's reason.
        const sz = item.sizing && typeof item.sizing === 'object' ? item.sizing : {}, day = item.risk_day && typeof item.risk_day === 'object' ? item.risk_day : null;
        const perLot = num(sz.planned_risk_per_lot) ? sz.planned_risk_per_lot : null, avail = num(sz.one_r_available) ? sz.one_r_available : null;
        const over = perLot != null && avail != null && perLot > avail;
        const availWhy = (sz.unavailable || {}).one_r_available || (sz.unavailable || {}).one_r;
        const dayWhy = day ? Object.values(day.unavailable || {})[0] : 'daily budget not computed for this card';
        box.appendChild(el('p', `approval-risk${over || avail == null ? ' is-over' : ''}`, `1 lot risks ${money(lotRisk)} to the stop (gross)`
          + (perLot != null ? ` · ${money(perLot)} all-in (charges + slippage)` : ' · all-in loss UNAVAILABLE')
          + (num(entry) && c?.lot_size ? ` · capital ${money(entry * c.lot_size)}` : '')
          + (avail == null ? ` · 1R available UNAVAILABLE${availWhy ? ` (${availWhy})` : ''}`
            : over ? ` · above your 1R available ${money(avail)} (advisory)` : perLot != null ? ` · within your 1R available ${money(avail)} (advisory)` : ` · 1R available ${money(avail)}`)
          + (day && num(day.remaining) && num(day.daily_budget) ? ` · daily budget left ${money(day.remaining)} of ${money(day.daily_budget)}`
            : ` · daily budget left UNAVAILABLE${dayWhy ? ` (${dayWhy})` : ''}`)));
      }
    }
    const reasons = d.reasons || idea?.reasons || [];
    if (reasons.length) {
      const ul = el('ul', 'approval-why');
      reasons.slice(0, 5).forEach(r => ul.appendChild(el('li', null, r)));
      box.appendChild(ul);
    }
    if (idea) box.appendChild(el('p', 'approval-invalid', `Invalid if: ${invalidationText(idea)}`));
    // T-254 (FT-09): later events of this idea (target, trail, stop, expiry) are part of ITS card, never approvable rows.
    if (idea?.events?.length > 1) {
      const timeline = el('ol', 'idea-timeline');
      idea.events.forEach(e => timeline.appendChild(el('li', null, `${stamp(e.at)} · ${words(e.type)}${num(e.price) ? ` at ${price(e.price)}` : ''}`)));
      box.append(el('h4', null, 'Lifecycle of this idea'), timeline);
    }
    const raw = el('details', 'approval-raw');
    raw.append(el('summary', null, 'Notification text'), el('pre', 'inbox-message', item.message));
    window.MIA_COACH && MIA_COACH.attach(box, {kind: 'approval', item, levels: {entry, stop, targets, rr, lotRisk: num(entry) && num(stop) && c?.lot_size ? Math.abs(entry - stop) * c.lot_size : null}, limits: () => ({...riskLimits, backtest_min_trades: backtestGateConfig?.min_trades})});   // T-340 (information only)
    row.append(box, raw);
    row.appendChild(el('p', 'mon-note dock-hint', 'The chart for this idea is in the chart panel (select the row).'));
  }

  const queueRows = new Map();   // event_id -> {row, summary, state, sig, charts, built, done, list}
  let queueLoaded = false;
  const foldCounts = new Map();   // newest event_id -> number of older same symbol + direction ideas folded into its row
  let queueShowAll = false;   // display only: "show all" lifts the fold and the cap (nothing is ever dropped)
  // 8 Oct 2026 (user decision): why a new idea did or did not chime (alerts-fx.js + GET /desk/day-policy); '' until loaded
  const soundNoteOf = (item, kind) => { if (kind !== 'pending' || item.test) return ''; try { return window.MIA_ALERT_FX?.ideaSoundNote?.(item) || ''; } catch { return ''; } };
  const queueSig = (item, kind) => JSON.stringify([soundNoteOf(item, kind), kind, foldCounts.get(item.event_id) || 0, item.status, item.title, item.contract_state, item.risk_gate?.verdict,
    (item.risk_gate?.reasons || []).join('|'), item.payload?.backtest_gate?.verdict, item.payload?.backtest_hold?.code,
    item.payload?.event_type, item.payload?.price, item.payload?.detail?.stop, item.payload?.detail?.targets,
    (item.blocked_by || []).join('|'), item.levels_issue, item.liquidity?.verdict, item.liquidity?.spread_pct, item.liquidity?.volume_lots, item.liquidity?.oi_lots,
    item.sizing?.fit, item.sizing?.lots_that_fit, item.sizing?.binding]);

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
    const {pay, c, entry: entryPrice, stop, targets, rr, rrLabel, rrTip} = itemLevels(item);
    const s = entry.summary;
    const parts = [Object.assign(el('span', 'q-time', stamp(itemTimeIso(item))), {title: itemTimeIso(item) ? `${ist(itemTimeIso(item))} IST` : ''})];
    const name = el('strong', 'q-name', (c && (kiteName(c) || c.tradingsymbol)) || pay.symbol || item.symbol || item.title);
    name.title = item.title || '';
    parts.push(name);
    if (c?.tradingsymbol) parts.push(...kiteSymbolBits(c));
    const sideText = c?.option_type ? `BUY ${c.option_type}` : pay.side ? `${pay.side} stock` : words(item.category).toLowerCase();
    parts.push(el('span', `q-side${c?.option_type === 'PE' ? ' is-pe' : ''}`, sideText));
    if (c && lotOf(c.lot_size, item.liquidity?.lot_size)) parts.push(el('span', 'idea-chip idea-lot', `Lot ${lotOf(c.lot_size, item.liquidity?.lot_size)}`));
    if (pay.event_type) parts.push(el('span', 'idea-chip', words(pay.event_type)));
    const sn = soundNoteOf(item, kind);
    if (sn) parts.push(Object.assign(el('span', 'idea-chip q-sound', sn), {title: 'New-idea sound (your decision 8 Oct): only top-ranked ideas chime, none after the configured time; exit and stop sounds always play. The idea is listed either way.'}));
    const folded = foldCounts.get(item.event_id);
    if (folded) parts.push(Object.assign(el('span', 'alert-count', `×${folded + 1}`), {title: `${folded} earlier idea${folded === 1 ? '' : 's'} for the same symbol and direction folded into this row (newest shown). Use "show all" to list them.`}));
    const lv = [num(entryPrice) && `E ${price(entryPrice)}`, num(stop) && `SL ${price(stop)}`, num(targets[0]) && `T1 ${price(targets[0])}`].filter(Boolean).join(' · ');
    if (lv) parts.push(el('span', 'q-levels', lv));
    if (rr) {
      const minRR = riskLimits.min_risk_reward;
      const low = num(minRR) && rr < minRR;
      parts.push(Object.assign(el('span', `q-rr${low ? ' is-over' : ''}`, `R:R ${rr.toFixed(2)}`),
        {title: (low ? `Below the configured minimum ${minRR} (risk.yaml entry.min_risk_reward). ` : '') + `Reward to risk ${rrLabel}` + (rrTip ? ` (${rrTip})` : '')}));
    }
    const g = item.risk_gate;
    if (g && g.verdict !== 'N/A') {
      const failed = (g.checks || []).filter(x => x.status === 'FAIL').map(x => `✗ ${x.label}: ${x.reason}`);
      parts.push(Object.assign(el('span', `q-gate gate-${gateVerdict(g).cls}`, `Risk ${gateVerdict(g).text}${gateVerdict(g).unavailable ? ` (${gateVerdict(g).unavailable} unavailable)` : ''}`),
        {title: [...failed, ...(failed.length ? [] : g.reasons || [])].join('\n') || `Risk checks ${gateVerdict(g).text}`}));
    }
    const v = pay.backtest_gate;
    if (v && v.verdict !== 'N/A') {
      const shadow = btShadow(v);
      parts.push(Object.assign(el('span', `q-gate gate-${v.verdict === 'ELIGIBLE' ? 'na' : shadow ? 'na' : 'block'}`,
        `BT ${v.verdict === 'ELIGIBLE' ? 'passed (uncalibrated)' : v.verdict}${shadow ? ' · shadow' : ''}`), {title: `Backtest gate ${v.verdict}: ${v.reason || v.code || 'no reason recorded'}`}));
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
    const blockWhy = approveBlockReason(item);
    if (item.liquidity?.verdict) parts.push(Object.assign(el('span', `idea-chip quote-chip quote-${String(item.liquidity.verdict).toLowerCase()}`,
      `Quote ${words(item.liquidity.verdict)}${num(item.liquidity.spread_pct) ? ` · ${pctText(item.liquidity.spread_pct)}` : ''}`), {title: (item.liquidity.reasons || []).join('\n') || 'Live quote at approval'}));
    if (blockWhy) parts.push(Object.assign(el('span', 'q-gate gate-block', 'Blocked'), {title: blockWhy}));
    const actions = el('span', 'q-actions');
    if (!entry.done && item.status === 'PENDING_APPROVAL') {
      const blocked = item.risk_gate?.verdict === 'BLOCK';
      const approve = el('button', `btn btn-primary${blocked ? ' gate-override' : ''}`, blocked && enforce() ? 'Approve anyway…' : blocked ? 'Approve anyway' : 'Approve');
      if (blocked) approve.title = `Risk gate BLOCK:\n${(item.risk_gate.reasons || []).join('\n')}`;
      if (blockWhy) { approve.disabled = true; approve.title = `Cannot approve: ${blockWhy}`; approve.classList.remove('gate-override'); approve.textContent = 'Approve'; }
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
    summary.addEventListener('click', event => { if (!event.target.closest('button, .override-box, a')) selectKey(`q:${item.event_id}`); });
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
  const newestFirst = (a, b) => tsOf(itemTimeIso(b)) - tsOf(itemTimeIso(a)) || String(b.event_id).localeCompare(String(a.event_id));
  // Rows that have left the queue (decided or lapsed) grey in place, lose their buttons, and only then move to the
  // history; while the pointer is over the list they are not removed at all (hover-freeze).
  const goneAt = new Map();   // event_id -> ms when the greyed row may leave
  let queueTimer = null;
  function patchQueueList(list, items, kind) {
    items = items.filter(i => kind !== 'pending' || queueKind(i) === 'entry').sort(newestFirst);   // newest first, immutable key
    let anchor = null, deferred = 0;
    const frozen = hovering(list);
    for (const item of items) {
      let entry = queueRows.get(item.event_id);
      const fresh = !entry;
      if (fresh && frozen) { deferred += 1; continue; }   // a new row never lands under the pointer
      if (!entry) entry = makeQueueRow(item, kind);
      goneAt.delete(item.event_id);
      entry.row.classList.remove('is-gone');
      const sig = queueSig(item, kind);
      if (entry.sig !== sig) {
        entry.item = item;
        entry.sig = sig;
        queueSummary(entry, item, kind);
        if (entry.built && !entry.row.open) {   // stale card body: rebuilt the next time it is opened
          [...entry.row.children].forEach(child => { if (child !== entry.summary) child.remove(); });
          entry.built = false;
        }
      }
      entry.row.classList.toggle('is-blocked', kind === 'blocked');
      let next = anchor ? anchor.nextSibling : list.firstChild;
      while (next && next !== entry.row && next.classList?.contains('is-gone')) next = next.nextSibling;   // greyed rows keep their place
      if (next !== entry.row) list.insertBefore(entry.row, next);
      anchor = entry.row;
      if (fresh && queueLoaded && !inQuiet()) {   // a new pending row is highlighted briefly (not in the opening quiet window), never auto-opened
        entry.row.classList.add('is-new');
        setTimeout(() => entry.row.classList.remove('is-new'), 3000);
      }
    }
    return deferred;
  }
  function settleGone(wantedIds) {
    const now = Date.now();
    let soonest = Infinity;
    queueRows.forEach((entry, id) => {
      if (wantedIds.has(id)) return;
      if (!goneAt.has(id)) {
        goneAt.set(id, now + QUEUE_GHOST_MS);
        entry.row.classList.add('is-gone');
        entry.row.querySelectorAll('.q-actions button, .override-box').forEach(b => b.remove());
        if (!entry.done) entry.state.textContent = 'no longer pending';
        entry.summary.querySelector('.q-actions')?.appendChild(entry.state);
      }
      const until = goneAt.get(id);
      if (now >= until && !hovering(entry.row.parentNode || queueList)) {
        entry.row.remove();
        queueRows.delete(id);
        goneAt.delete(id);
      } else soonest = Math.min(soonest, until);
    });
    clearTimeout(queueTimer);
    if (Number.isFinite(soonest)) queueTimer = setTimeout(() => renderQueue(), Math.max(300, soonest - Date.now() + 100));
  }
  function renderQueue(force = false) {
    const src = queueSource();
    queueH.h.textContent = `${segment === 'STOCK' ? 'Stock' : 'F&O'} ideas to approve`;
    if (!src) { if (!force) queueEmpty.hidden = false; return; }
    if (force) queueRows.forEach(entry => { entry.sig = null; });   // config arrived: relabel every row once
    const inSeg = list => (list || []).filter(i => itemSegment(i) === segment);
    let items = inSeg(src.items), blocked = inSeg(src.blocked), held = inSeg(src.held);
    if (mode === 'replay' && enforce()) {   // live: the server already splits BLOCK out of the queue
      blocked = items.filter(i => i.risk_gate?.verdict === 'BLOCK');
      items = items.filter(i => i.risk_gate?.verdict !== 'BLOCK');
    }
    items = items.filter(i => queueKind(i) === 'entry');   // entry ideas only; also guards an older server
    blocked = blocked.filter(i => queueKind(i) === 'entry');
    held = held.filter(i => queueKind(i) === 'entry');
    // R-090 queue cap (display only, nothing is lost): one row per symbol + direction (older duplicates fold into the
    // newest with a count) and at most queue_visible_max rows, newest first; "show all" lifts both.
    const pending = items;
    const shown = [], hidden = [];
    foldCounts.clear();
    const qp = policy();
    if (qp && !queueShowAll) {
      const seen = new Map();
      for (const item of pending.slice().sort(newestFirst)) {
        const pay = item.payload || {}, side = (pay.contract || {}).option_type || pay.side || '';
        const key = `${pay.symbol || item.symbol || item.title}|${side}`;
        if (qp.queue_fold && seen.has(key)) { foldCounts.set(seen.get(key), (foldCounts.get(seen.get(key)) || 0) + 1); hidden.push(item); continue; }
        if (qp.queue_fold) seen.set(key, item.event_id);
        shown.push(item);
      }
      if (Number(qp.queue_visible_max) > 0 && shown.length > qp.queue_visible_max) hidden.push(...shown.splice(qp.queue_visible_max));
      items = shown;
      hidden.forEach(item => {   // a row hidden by the cap leaves the list quietly (it is still pending, not "gone")
        const entry = queueRows.get(item.event_id);
        if (entry && !hovering(entry.row.parentNode || queueList)) { entry.row.remove(); queueRows.delete(item.event_id); goneAt.delete(item.event_id); }
      });
    }
    const hiddenCount = hidden.length;
    queueMore.hidden = !(qp && (hiddenCount || queueShowAll));
    queueMore.textContent = queueShowAll ? 'Show fewer' : `+${hiddenCount} older / lower-ranked hidden — show all`;
    const wanted = new Set([...items, ...hidden, ...blocked, ...held].map(i => i.event_id));
    settleGone(wanted);
    const deferred = patchQueueList(queueList, items, 'pending') + patchQueueList(blockedList, blocked, 'blocked') + patchQueueList(heldList, held, 'held');
    queuePill.hidden = !deferred;
    if (deferred) setText(queuePill, `${deferred} new ▲`);
    queueLoaded = true;
    setText(queueH.meta, hiddenCount ? `${items.length} of ${pending.length} pending shown · newest first` : `${items.length} pending · newest first`);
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
    // TEST backlog (FT-07): replay rows from earlier days are history, listed read-only and never approvable.
    const backlog = inSeg(src.backlog);
    backlogBox.hidden = !backlog.length;
    if (backlog.length) {
      setText(backlogSummary, `TEST backlog · ${backlog.length} lapsed (older replay results, not approvable)`);
      if (backlogBox.open) backlogList.replaceChildren(...backlog.slice(0, 120).map(i => el('div', 'history-row', `${stamp(itemTimeIso(i))} · ${i.title || i.symbol} · lapsed`)));
    }
    queueEmpty.hidden = items.length > 0 || queueRows.size > 0;
    setText(queueEmpty, mode === 'live' ? `No ${segment === 'STOCK' ? 'stock' : 'F&O'} ideas waiting for approval. Personal-trade events are alerts, never approvals.`
      : 'No TEST items pending in this segment.');
    setText(queueNote, mode === 'replay' ? 'TEST · never forwarded'
      : (forwarding === true ? 'Telegram forwarding ON' : forwarding === false ? 'Telegram forwarding OFF · approval recorded only'
        : 'Telegram forwarding status unknown'),
    mode === 'replay' ? 'TEST items can be approved for review but are never forwarded to Telegram; they never create live links.'
      : 'Forwarding is controlled by NOTIFICATION_FORWARDING_ENABLED. Approving records your decision; an approved F&O idea waits under Active trades until you buy it. Nothing is ordered.');
    renderWatch(inSeg(src.watch));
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

  backlogBox.addEventListener('toggle', () => { if (backlogBox.open) renderQueue(); });
  historyBox.addEventListener('toggle', async () => {
    if (!historyBox.open) return;
    historyList.replaceChildren(el('p', 'idea-empty', 'Loading…'));
    try {
      const response = await fetch(`/api/orchestrator/inbox?mode=${mode}&limit=200&segment=${segment}`);
      const data = await window.readMarketJson(response);
      if (!response.ok) throw new Error(data.detail || 'unavailable');
      const rows = (data.items || []).filter(i => i.status !== 'PENDING_APPROVAL' && !['PERSONAL_TRADE', 'TRADE'].includes(i.category))
        .filter(i => mode !== 'live' || istDay(itemTimeIso(i)) === todayIst()).sort(newestFirst);
      historyList.replaceChildren(...(rows.length ? rows.map(i => Object.assign(el('div', `history-row status-${String(i.status).toLowerCase()}`,
        `${stamp(itemTimeIso(i))} · ${i.title} · ${words(i.status)}${i.decision_note ? ` — ${i.decision_note}` : ''}`), {title: i.message || ''}))
        : [el('p', 'idea-empty', 'No decided or lapsed ideas today.')]));
    } catch (error) { historyList.replaceChildren(el('p', 'idea-empty', `History unavailable: ${error.message}`)); }
  });

  // ── Active trades ─────────────────────────────────────────────────────────────────────────────────────────────────
  let monitor = null, monitorVersion = null, monitorTimer = null, monitorError = null, polling = false;
  let forwarding = null;   // from /inbox (the monitor body does not carry it); unknown is shown as unknown
  let activeLoaded = false;
  const activeRows = new Map();   // position_id -> {tr, detail, dtd, cells, sig, detailSig, row}
  const VERDICT_TONE = {EXIT: 'bad', BOOK: 'good', HOLD: 'hold'};

  function activeCells(r) {
    const lotSz = lotOf(r.lot_size);
    const lots = num(r.lots) ? ` (${r.lots} lot${r.lots === 1 ? '' : 's'}${lotSz ? ` × ${lotSz}` : ''})` : (lotSz ? ` (Lot ${lotSz})` : '');
    const stopNow = r.current_stop ?? r.stop;
    const t = r.targets || [];
    const v = r.verdict;
    const last = r.last_alert;
    return {
      side: [r.side || '—', r.side === 'SELL' ? 'sell' : 'buy', `${r.kind || ''} ${r.side || ''}`.trim()],
      qty: [`${num(r.quantity) ? r.quantity : '—'}${lots} · ${price(r.avg_price)}`, '', `Quantity as the Tracker reports it${num(r.lot_size) ? ` · lot size ${r.lot_size}` : ''} · average price ${price(r.avg_price)}`],
      pnl: [signedMoney(r.pnl),
        num(r.pnl) ? (r.pnl > 0 ? 'pos' : r.pnl < 0 ? 'neg' : '') : '', `Open P&L from the Tracker (gross, costs not included)${num(r.pnl_pct) ? ` · ${r.pnl_pct > 0 ? '+' : ''}${r.pnl_pct.toFixed(1)}%` : ''}`],
      sl: [`${price(stopNow)}${num(r.trailing_stop) ? ' ↑' : ''}`, '',
        `Current stop ${price(stopNow)}${initialStopText(r) ? ` · ${initialStopText(r)}` : ''} · rule stop ${price(r.stop)} · trailing ${num(r.trailing_stop) ? price(r.trailing_stop) : 'not moved'}${r.levels_status ? ` · levels ${r.levels_status}` : ''}`],
      tg: [price(t[0]), '', t.length ? `Targets ${t.map(price).join(' / ')}` : 'No MIA targets for this position'],
      last: [last ? `${words(last.type)} ${hhmm(last.at)}` : '—', '', last ? `${words(last.type)} at ${ist(last.at)}` : 'No alert yet'],
      verdict: r.closing ? ['CLOSED', 'closed', 'Closed · leaves the table shortly']
        : v ? [v.action, VERDICT_TONE[v.action] || v.tone || '', v.headline || ''] : ['—', 'na', 'Verdict unavailable: needs LTP, average price and a stop'],
      headline: r.closing ? 'Position closed' : [v?.headline, earlyExitText(r)].filter(Boolean).join(' · '),
    };
  }
  function makeActiveRow(r) {
    const tr = el('tr', 'mon-row');
    tr.dataset.key = r.key;
    const cells = {};
    const nameTd = el('td', 'col-name');
    nameTd.dataset.label = 'Name';
    const expand = el('button', 'mon-expand', '▸');
    expand.type = 'button';
    expand.setAttribute('aria-label', `Details for ${r.name}`);
    const name = el('button', 'mon-name');
    name.type = 'button';
    const src = el('span', 'mon-chip mon-src');
    const contract = el('span', 'mon-chip mon-contract');
    const copy = el('span', 'mon-copy');
    copy.append(...kiteSymbolBits({tradingsymbol: r.tradingsymbol, exchange: r.exchange}));
    const carried = el('span', 'mon-chip mon-carried', 'carried');
    carried.title = 'Opened in an earlier session (no entry time of its own); listed below today\'s entries';
    carried.hidden = true;
    nameTd.append(expand, name, copy, src, contract, carried);
    tr.appendChild(nameTd);
    tr.addEventListener('click', event => { if (!event.target.closest('button, a, .mon-copy, .mon-detail')) selectKey(`pos:${r.key}`); });
    for (const [label, cls] of COLS.slice(1)) {
      const td = el('td', cls);
      td.dataset.label = label;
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
    const entry = {tr, detail, dtd, cells, name, src, contract, carried, expand, verdictChip, verdictText, ltp, age, sig: null, detailSig: null, row: r};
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
    name.addEventListener('click', () => selectKey(`pos:${r.key}`));
    activeRows.set(r.key, entry);
    return entry;
  }
  function patchActiveRow(entry, r) {
    entry.row = r;
    setText(entry.name, r.name || r.tradingsymbol || '—', `${r.name || ''} · ${r.tradingsymbol || ''} · ${r.exchange || ''}`);
    const isCarried = r.opened_at_basis === 'CARRIED_FROM_EARLIER_SESSION' || !r.opened_at;
    entry.carried.hidden = !isCarried;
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
      `Current stop ${price(r.current_stop ?? r.stop)}${initialStopText(r) ? ` · ${initialStopText(r)}` : ''} · rule stop ${price(r.stop)} · trailing ${num(r.trailing_stop) ? price(r.trailing_stop) : 'not moved'}`,
      `Targets ${(r.targets || []).map(price).join(' / ') || '—'}${r.levels_status ? ` · levels ${r.levels_status}` : ''}`];
    if (levelsIssueText(r)) facts.push(levelsIssueText(r));
    if (r.contract_state && r.contract_state !== 'VALID') facts.push(`Contract ${words(r.contract_state).toLowerCase()}: ${r.contract_reason || ''}`);
    const early = earlyExitText(r);
    if (early) parts.push(el('p', 'mon-verdict-line tone-bad early-exit-line', early));
    parts.push(el('p', 'mon-facts', facts.join(' · ')));
    if (r.sizing) parts.push(el('p', 'mon-facts', lotsFit(r.sizing)));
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
    const charts = el('button', 'btn btn-small', 'Show on chart');
    charts.type = 'button';
    charts.title = 'Show this position in the chart panel (1m / 5m / 15m / 1h / 1D with entry, SL and targets)';
    charts.addEventListener('click', () => { selectKey(`pos:${r.key}`); dockSec.scrollIntoView({block: 'nearest'}); });
    parts.push(charts);
    entry.dtd.replaceChildren(...parts);
    window.MIA_COACH && MIA_COACH.attach(entry.dtd, {kind: 'position', item: r});   // T-340 (information only)
  }
  // T-254 (R-081): latest entry on top; carried positions below, newest first-seen first. The key is an immutable
  // timestamp, never P&L / verdict / last alert, so a row only moves when it enters or leaves the list.
  const orderActive = rows => {
    const carried = r => (r.opened_at_basis === 'CARRIED_FROM_EARLIER_SESSION' || !r.opened_at) ? 1 : 0;
    const when = r => tsOf(r.opened_at || r.first_seen);
    return rows.slice().sort((a, b) => carried(a) - carried(b) || when(b) - when(a) || String(a.key).localeCompare(String(b.key)));
  };
  const ghosts = new Map();   // position key -> ms when the greyed (closed) row may leave
  let lastOrder = [], activeTimer = null;
  function markClosed(entry) {
    entry.tr.classList.add('is-closing');
    entry.tr.dataset.verdict = 'CLOSED';
    setText(entry.verdictChip, 'CLOSED', 'Closed · moves to Closed today shortly');
    entry.verdictChip.dataset.tone = 'closed';
  }
  const countBasis = closed => { try { return closed?.day ? window.MIA_DESK_MODEL?.countingBasis?.(closed.day, closed.items, Date.now()) || null : null; } catch { return null; } };
  function renderClosed(closed) {
    const items = closed?.items;
    closedBox.hidden = !(closed && closed.count > 0);
    if (closedBox.hidden) return;
    // 8 Oct 2026 (item C): the counting basis is stated (completed legs incl. carried ones vs entries opened today)
    const cb = countBasis(closed);
    setText(closedSummary, `Closed today · ${cb ? cb.text : `${closed.count} completed legs`}${num(closed.gross_pnl) ? ` · gross ${signedMoney(closed.gross_pnl)}` : ''}`, [closed.basis || '', cb ? cb.winsBasis : ''].filter(Boolean).join('. '));
    if (!Array.isArray(items)) { closedList.replaceChildren(el('p', 'idea-empty', 'Closed positions are listed in Athena · Personal trades.')); return; }
    closedList.replaceChildren(...items.map(c => {
      const row = el('div', 'closed-row');
      row.append(el('span', 'alert-time', stamp(c.closed_at)), el('strong', 'closed-name', c.name || c.tradingsymbol || '—'),
        el('span', 'closed-fig', `${c.side || ''} ${num(c.quantity) ? c.quantity : ''} · ${price(c.avg_price)} → ${price(c.exit_price)}`),
        Object.assign(el('span', `closed-pnl${num(c.pnl) ? (c.pnl > 0 ? ' pos' : c.pnl < 0 ? ' neg' : '') : ''}`, signedMoney(c.pnl)), {title: 'Gross: (exit - average) x quantity; costs not included'}));
      return row;
    }));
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
    const live = orderActive(rows);
    const liveKeys = new Set(live.map(r => r.key));
    const now = Date.now();
    const linger = Number(data.config?.closed_linger_seconds) || 0;
    // rows that left the Tracker's list: grey in place (the server already greys them for its own linger), then leave
    activeRows.forEach((entry, key) => {
      if (liveKeys.has(key)) { ghosts.delete(key); entry.tr.classList.remove('is-ghost'); return; }
      if (!ghosts.has(key)) { ghosts.set(key, now + (linger > 0 ? 0 : GHOST_MS)); markClosed(entry); entry.tr.classList.add('is-ghost'); }
    });
    const frozen = hovering(tableWrap);
    ghosts.forEach((until, key) => {
      if (now >= until && !frozen) { const entry = activeRows.get(key); entry?.tr.remove(); entry?.detail.remove(); activeRows.delete(key); ghosts.delete(key); }
    });
    const fresh = live.filter(r => !activeRows.has(r.key));
    const show = frozen && fresh.length ? live.filter(r => activeRows.has(r.key)) : live;   // a new row never lands under the pointer
    const deferred = live.length - show.length;
    activePill.hidden = !deferred;
    if (deferred) setText(activePill, `${deferred} new ▲`);
    // merged order: live rows, with greyed rows kept right after the row that preceded them
    const merged = show.map(r => r.key);
    ghosts.forEach((_, key) => {
      if (!activeRows.has(key)) return;
      let at = 0;
      for (let i = lastOrder.indexOf(key) - 1; i >= 0; i -= 1) { const pos = merged.indexOf(lastOrder[i]); if (pos >= 0) { at = pos + 1; break; } }
      merged.splice(at, 0, key);
    });
    const byKey = new Map(live.map(r => [r.key, r]));
    let anchor = null;
    for (const key of merged) {
      const r = byKey.get(key);
      let entry = activeRows.get(key);
      const isFresh = !entry;
      if (!entry) entry = makeActiveRow(r);
      if (r) {
        const sig = JSON.stringify({...r, quote_age_seconds: null});
        if (isFresh || entry.sig !== sig) { entry.sig = sig; patchActiveRow(entry, r); }
      }
      const next = anchor ? anchor.nextSibling : tbody.firstChild;
      if (next !== entry.tr) tbody.insertBefore(entry.tr, next);
      if (entry.tr.nextSibling !== entry.detail) entry.tr.after(entry.detail);
      anchor = entry.detail;
      if (isFresh && activeLoaded) { entry.tr.classList.add('is-new'); setTimeout(() => entry.tr.classList.remove('is-new'), 3000); }
    }
    lastOrder = merged;
    activeLoaded = true;
    tableWrap.hidden = !merged.length;
    clearTimeout(activeTimer);
    const expiries = [...ghosts.values()];
    if (expiries.length) activeTimer = setTimeout(() => { if (monitor) renderActive(monitor); }, Math.max(500, Math.min(...expiries) - Date.now() + 100));
    const open = data.counts?.active ?? rows.length;
    const net = rows.filter(r => !r.closing && num(r.pnl)).reduce((a, r) => a + r.pnl, 0);
    setText(activeH.meta, `${open} open${rows.length ? ` · open P&L ${signedMoney(net)}` : ''}${closed && Number.isFinite(closed.count) ? ` · ${closed.count} completed leg${closed.count === 1 ? '' : 's'} closed today` : ''}`,
      [closed?.basis ? `Closed today: ${closed.basis}` : '', countBasis(closed)?.text || ''].filter(Boolean).join(' · '));
    renderClosed(closed);
    if (!rows.length) {
      activeNote.hidden = false;
      activeNote.dataset.tone = '';
      setText(activeNote, `No open trades: watch the picks · ${data.counts?.waiting ?? 0} approved idea(s) waiting for entry.`);
    } else activeNote.hidden = true;
  }

  // ── Approved - waiting for entry ──────────────────────────────────────────────────────────────────────────────────
  const waitRows = new Map();
  async function postLink(linkId, action, body, stateNode) {
    stateNode.textContent = '…';   // links are always live bookkeeping (the URL below is mode=live); replay never touches them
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
    row.addEventListener('click', event => { if (!event.target.closest('button, select, a, .mon-copy')) selectKey(`wait:${w.key}`); });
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
  function renderWaiting(input) {
    const list = input.slice().sort((a, b) => tsOf(b.approved_at) - tsOf(a.approved_at) || String(b.key).localeCompare(String(a.key)));   // newest approval on top
    const wanted = new Set(list.map(w => w.key));
    const frozen = hovering(waitList);
    if (!frozen) waitRows.forEach((entry, key) => { if (!wanted.has(key)) { entry.row.remove(); waitRows.delete(key); } });
    let anchor = null;
    for (const w of list) {
      if (frozen && !waitRows.has(w.key)) continue;   // inserted when the pointer leaves
      const entry = waitRows.get(w.key) || makeWaitRow(w);
      entry.row.dataset.key = w.key;
      entry.w = w;
      const sig = JSON.stringify(w);
      if (entry.sig !== sig) {
        entry.sig = sig;
        setText(entry.name, w.idea?.name || w.tradingsymbol || w.idea_id);
        setText(entry.cond, w.entry_condition || '', (w.idea?.reasons || []).join(' · '));
        setText(entry.when, `${triggeredTime(w.idea || {})} · approved ${hhmm(w.approved_at)} IST`);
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
    setText(waitH.meta, `${list.length} · buy in Kite, then it moves to Active trades`, 'An exact-symbol buy links automatically; otherwise use "I took this".');
  }

  // ── alerts feed (T-254 O-12, R-090): tiers from the server (config/alerts.yaml), alarm-management load control ───────
  // CRITICAL (stop / exit / daily limit on a position you hold): always its own row, sound allowed, never grouped or
  // collapsed. ACTION: visible, no sound, repeats grouped with a count, a quiet dot only. INFO: one summary line that
  // expands. Flood mode (rate above the configured threshold): CRITICAL stays, everything else is one expandable row per
  // type until the rate falls. Nothing is dropped. Rows keep their place: order comes from the group's first event.
  const alertRows = new Map();        // group id -> {node, sig, group}
  const alertSummaries = new Map();   // summary key -> {node, head, body, sig}
  let alertsLoaded = false, lastAlertList = [];
  const ACKS = (() => { try { return new Set(JSON.parse(localStorage.getItem('alert-acks') || '[]')); } catch { return new Set(); } })();
  const saveAcks = () => { try { localStorage.setItem('alert-acks', JSON.stringify([...ACKS].slice(-300))); } catch {} };
  // T-283 hooks #1-#3 (docs/designs/T-283-hooks.md): the server acknowledgement (alert-acks.js, loaded after this file, so
  // always called lazily) also counts, so another device's / a reloaded browser's ack clears badges and the tab title.
  // The server key is the group's first event id and its real event type, never the visible row text.
  const serverAcked = g => Boolean(window.MIA_ALERT_ACKS?.isAckedGroup?.(g));
  const isAcked = g => ACKS.has(g.id) || serverAcked(g);
  const isSnoozed = g => g.tier !== 'critical' && Boolean(window.MIA_ALERT_ACKS?.isSnoozed?.(g.id));   // CRITICAL is never snoozed
  const ackGroup = g => {
    ACKS.add(g.id);
    window.MIA_ALERT_ACKS?.ack?.(g.id, {symbol: alertName(g.latest), kind: g.latest.event_type, tier: g.tier});
  };
  window.addEventListener('mia-alert-acks', () => { if (alertsLoaded) renderAlerts(lastAlertList); });   // server state changed: repaint badges and rows in place
  const CRITICAL_RE = /(STOP_HIT|LOSS_EXIT|LIMIT_LOSS|EXIT|STOPPED)/;
  const ACTION_RE = /(TARGET|TRAIL|BOOK|DAILY|LIMIT|STOP_NEAR|STOP_ADVISED|EARLY_EXIT)/;
  // The server stamps `tier` on every alert. This fallback (an older server, or an invalid alerts.yaml) fails towards
  // visibility: critical / action apply to positions you HOLD only; anything else is info.
  function tierOf(a) {
    if (['critical', 'action', 'info'].includes(String(a.tier || '').toLowerCase())) return String(a.tier).toLowerCase();
    const type = String(a.event_type || '').toUpperCase();
    const held = Boolean(a.position_id) || a.category === 'PERSONAL_TRADE' || a.category === 'TRADE';
    if (!held) return 'info';
    if (CRITICAL_RE.test(type) && !/EXPIRED/.test(type)) return 'critical';
    return ACTION_RE.test(type) ? 'action' : 'info';
  }
  const policy = () => (monitor?.alerts_policy?.enabled ? monitor.alerts_policy : null);
  const alertStats = () => monitor?.alert_stats || null;
  // Opening quiet window (server: risk.yaml opening_session_no_trade_minutes from market open): new idea alerts and
  // queue arrivals arrive silently. CRITICAL alerts for held positions never are.
  const inQuiet = () => {
    const p = policy(), now = Date.now();
    return Boolean(p?.quiet_from && p?.quiet_until && now >= Date.parse(p.quiet_from) && now < Date.parse(p.quiet_until));
  };
  const flooding = () => Boolean(policy() && alertStats()?.flood);
  function alertName(a) {
    if (a.name) return a.name;
    const byPos = a.position_id && activeRows.get(a.position_id)?.row?.name;
    if (byPos) return byPos;
    for (const entry of activeRows.values()) if (a.tradingsymbol && entry.row.tradingsymbol === a.tradingsymbol) return entry.row.name;
    for (const w of waitRows.values()) if (a.tradingsymbol && w.w.tradingsymbol === a.tradingsymbol) return w.w.idea?.name || a.tradingsymbol;
    return a.tradingsymbol || a.symbol || a.title || '';
  }
  function groupAlerts(list) {
    const win = (Number(policy()?.group_window_seconds) || Number(monitor?.config?.dedupe_seconds) || 300) * 1000;
    const asc = list.slice().sort((a, b) => tsOf(a.event_at) - tsOf(b.event_at) || String(a.event_id).localeCompare(String(b.event_id)));
    const open = new Map(), out = [];
    for (const a of asc) {
      const tier = tierOf(a), key = `${a.position_id || a.tradingsymbol || a.symbol}|${a.event_type}`;
      const g = tier === 'critical' ? null : open.get(key);   // CRITICAL is never grouped: every stop / exit is its own row
      if (g && g.tier === tier && tsOf(a.event_at) - g.last <= win) { g.count += 1; g.last = tsOf(a.event_at); g.latest = a; g.ids.push(a.event_id); continue; }
      const fresh = {id: a.event_id, tier, first: tsOf(a.event_at), last: tsOf(a.event_at), count: 1, latest: a, ids: [a.event_id]};
      if (tier !== 'critical') open.set(key, fresh);
      out.push(fresh);
    }
    return out.sort((a, b) => b.first - a.first || String(b.id).localeCompare(String(a.id)));
  }
  // At most one sound per sound_min_gap_seconds across the page (shared with trade-alarm.js), CRITICAL only.
  const soundGate = () => (window.MIA_SOUND_GATE = window.MIA_SOUND_GATE || {last: 0, gap: null});
  function soundAllowed() {
    const gate = soundGate(), now = Date.now();
    if (gate.gap != null && now - gate.last < gate.gap) return false;
    gate.last = now;
    return true;
  }
  let audioCtx = null;
  function beep() {
    try {
      audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
      [880, 660].forEach((freq, i) => {
        const osc = audioCtx.createOscillator(), gain = audioCtx.createGain();
        osc.frequency.value = freq; gain.gain.value = 0.08;
        osc.connect(gain); gain.connect(audioCtx.destination);
        osc.start(audioCtx.currentTime + i * 0.22); osc.stop(audioCtx.currentTime + i * 0.22 + 0.18);
      });
    } catch { /* audio blocked: the visual tier colour still shows */ }
  }
  soundBox.addEventListener('change', () => { setPref('alert-sound', soundBox.checked); if (soundBox.checked) beep(); });
  const baseTitle = document.title;
  function updateAlertBadges(groups) {
    const critical = groups.filter(g => g.tier === 'critical' && !isAcked(g)).length;
    const action = groups.filter(g => g.tier === 'action' && !isAcked(g) && !isSnoozed(g)).length;   // a snoozed ACTION stays quiet until the snooze ends
    // tab title: CRITICAL count only; ACTION is a quiet dot; INFO never
    document.title = critical ? `(${critical}) ${baseTitle}` : action ? `● ${baseTitle}` : baseTitle;
    return {critical, action};
  }
  function renderMeter() {
    const s = alertStats(), p = policy();
    alertsMeter.hidden = !(s && p);
    alertsFlood.hidden = !flooding();
    if (!s || !p) return;
    const bt = s.by_tier || {};
    alertsMeter.dataset.level = s.level;
    alertsMeter.replaceChildren(el('span', 'meter-dot'),
      document.createTextNode(`Alert load ${s.level.toUpperCase()} · ${s.current_window} in ${s.window_minutes} min (peak ${s.peak_window}) · today ${bt.critical || 0} critical, ${bt.action || 0} action, ${bt.info || 0} info`));
    alertsMeter.title = `Operator load: alerts of the counted tiers (${(s.count_tiers || []).join(' + ')}) in the last ${s.window_minutes} minutes. Green up to ${s.green_max}, amber up to ${s.amber_max}, red above (flood mode above ${s.flood_threshold}). Thresholds: config/alerts.yaml.`;
    setText(alertsFlood, `Flood mode: more than ${s.flood_threshold} alerts in ${s.window_minutes} minutes. CRITICAL alerts stay as they are; everything else is grouped by type below until the rate falls. Nothing is dropped; expand a row to read it.`);
  }
  function summaryEntry(key) {
    let entry = alertSummaries.get(key);
    if (!entry) {
      const node = el('details', 'alert-summary'), head = el('summary'), body = el('div', 'alert-summary-body');
      node.append(head, body);
      entry = {node, head, body, sig: null};
      alertSummaries.set(key, entry);
    }
    return entry;
  }
  // Put `nodes` into `parent` in order without touching nodes that are already in place.
  function placeNodes(parent, nodes, skip) {
    let anchor = null;
    for (const node of nodes) {
      let next = anchor ? anchor.nextSibling : parent.firstChild;
      if (next && next === skip) next = next.nextSibling;
      if (next !== node) parent.insertBefore(node, next);
      anchor = node;
    }
  }
  function paintRow(entry, g, tier) {
    const a = g.latest, acked = isAcked(g);
    const sig = JSON.stringify([g.count, g.last, tier, acked, alertName(a)]);
    if (entry.sig === sig) return;
    entry.sig = sig;
    const node = entry.node;
    node.className = `alert-row tier-${tier}${acked ? ' is-acked' : ''}${a.position_id ? ' is-link' : ''}`;
    node.dataset.tone = toneOf(a, tier);   // R-101 colour code: red = alert / stop, yellow = warning, green = target hit
    const kind = a.category === 'PERSONAL_TRADE' ? 'yours' : a.category === 'TRADE' ? 'trade' : words(a.category).toLowerCase();
    const win = Math.round((Number(policy()?.group_window_seconds) || Number(monitor?.config?.dedupe_seconds) || 300) / 60);
    const count = g.count > 1 ? Object.assign(el('span', 'alert-count', `×${g.count}`), {title: `${g.count} repeats within ${win} min`}) : null;
    // R-101 (user 6 Oct): a small icon button instead of a big "Ack" button; the snooze icon is added by alert-acks.js
    const ack = el('button', `alert-ack alert-icon${acked ? ' is-done' : ''}`, '✓');
    ack.type = 'button';
    ack.title = acked ? 'Acknowledged' : 'Acknowledge: stops the highlight (the row stays in the feed)';
    ack.setAttribute('aria-label', acked ? 'Acknowledged' : 'Acknowledge this alert');
    ack.disabled = acked;
    ack.addEventListener('click', event => { event.stopPropagation(); ackGroup(g); saveAcks(); renderAlerts(lastAlertList); });
    node.dataset.groupId = String(g.id); node.dataset.eventType = String(a.event_type || ''); node.dataset.tier = tier;   // the server key: alert-acks.js decorates by it
    node.replaceChildren(el('span', 'alert-time', stamp(a.event_at)), el('span', 'alert-tier', tier === 'critical' ? 'CRITICAL' : tier === 'action' ? 'ACTION' : 'info'),
      el('span', 'alert-type', words(a.event_type || '')), el('span', 'alert-name', alertName(a)), ...(count ? [count] : []), el('span', 'mon-chip', kind), ack);
    node.title = `${a.title || ''}${a.event_at ? ` · ${ist(a.event_at)} IST` : ''}${a.tradingsymbol ? ` · ${a.tradingsymbol}` : ''} · alert only, nothing to approve`;
    node.onclick = a.position_id ? () => {
      selectKey(`pos:${a.position_id}`);
      activeRows.get(a.position_id)?.tr.scrollIntoView({block: 'nearest'});
    } : null;
  }
  // R-101 colour code for every alert class: stop / exit / loss / daily limit (and every CRITICAL) = red, any target = green,
  // the remaining ACTION alerts (stop near, trail / stop moved, early-exit warning, limit advice) = yellow, INFO = neutral.
  function toneOf(a, tier) {
    const t = String(a.event_type || '').toUpperCase();
    if (tier === 'info') return 'info';
    if (/TARGET/.test(t)) return 'target';
    if (tier === 'critical' || /(STOP_HIT|LOSS_EXIT|LIMIT_LOSS|DAILY_LIMIT|STOPPED)/.test(t)) return 'stop';
    return 'warn';
  }
  // R-101 per-user daily cap (header "Alerts/day", stored server-side by alert-acks.js): today's ACTION rows past the cap
  // collapse into one "N more alerts today (cap reached)" line. CRITICAL is never capped; info is already one summary line.
  const alertCap = () => { const v = window.MIA_ALERT_CAP?.value; return Number.isInteger(v) && v > 0 ? v : null; };
  // 2026-10-07 desk review item 1: the cap never hides an alert about the user's OWN open / taken trade (target hit, trail,
  // early-exit warning, stop): only new-idea style rows (no position, not a personal / tracked trade) count or collapse.
  function capEligible(g) { const a = (g && g.latest) || {}; return !(a.position_id || a.category === 'PERSONAL_TRADE' || a.category === 'TRADE'); }
  window.addEventListener('mia-alert-cap', () => { if (alertsLoaded) renderAlerts(lastAlertList); });
  // 8 Oct 2026: the day policy (new-idea sound notes on queue rows, NSE calendar for carried ideas) arrived or changed
  window.addEventListener('mia-day-policy', () => { try { renderIdeas(false); if (monitor) renderQueue(true); } catch { /* repainted on the next poll */ } });
  function renderAlerts(list) {
    lastAlertList = list;
    const groups = groupAlerts(list);
    const wanted = new Set(groups.map(g => g.id));
    alertRows.forEach((entry, id) => { if (!wanted.has(id)) { entry.node.remove(); alertRows.delete(id); } });
    const before = alertsFeed.scrollHeight, top = alertsFeed.scrollTop;
    const flood = flooding(), quiet = inQuiet();
    let newCritical = false;
    const info = [], byType = new Map(), top_ = [], capped = [];   // top_: {at, node}
    const cap = alertCap(), today = todayIst();
    const isToday = g => { try { return new Date(g.first).toLocaleDateString('en-CA', {timeZone: 'Asia/Kolkata'}) === today; } catch { return true; } };
    const capSlots = new Set(groups.filter(g => g.tier === 'action' && isToday(g) && capEligible(g)).sort((x, y) => x.first - y.first).slice(0, cap ?? Infinity).map(g => g.id));
    for (const g of groups) {
      let entry = alertRows.get(g.id);
      if (!entry) {
        entry = {node: el('div', 'alert-row'), sig: null, group: g};
        alertRows.set(g.id, entry);
        if (alertsLoaded && g.tier === 'critical' && !isAcked(g)) newCritical = true;   // no flashing: sound / title only
      }
      entry.group = g;
      paintRow(entry, g, g.tier);
      if (g.tier === 'info') info.push({g, node: entry.node});
      else if (g.tier === 'action' && flood) {
        const type = String(g.latest.event_type || '');
        if (!byType.has(type)) byType.set(type, []);
        byType.get(type).push({g, node: entry.node});
      } else if (g.tier === 'action' && cap != null && isToday(g) && capEligible(g) && !capSlots.has(g.id)) capped.push({g, node: entry.node});
      else top_.push({at: g.first, node: entry.node});
    }
    const used = new Set();
    const summarise = (key, label, title, members) => {
      used.add(key);
      const s = summaryEntry(key);
      const sig = `${label}|${members.map(m => m.g.id).join(',')}`;
      if (s.sig !== sig) { s.sig = sig; s.head.textContent = label; s.node.className = `alert-summary tier-${members[0].g.tier}`; s.node.title = title; }
      placeNodes(s.body, members.map(m => m.node));
      return s.node;
    };
    const events = members => members.reduce((n, m) => n + m.g.count, 0);
    if (info.length) {
      const node = summarise('info', `${events(info)} info event${events(info) === 1 ? '' : 's'}`,
        'Your own opened / closed notices, engine and scanner notices and idea lifecycle notes: no badge, no sound. Click to read them.', info);
      top_.unshift({at: Infinity, node});
    }
    byType.forEach((members, type) => {
      const node = summarise(`flood:${type}`, `ACTION · ${words(type)} ×${events(members)}`, 'Flood mode: grouped by type; expand to read every alert (nothing is dropped).', members);
      top_.push({at: Math.max(...members.map(m => m.g.first)), node});
    });
    if (capped.length) {
      const n = events(capped);
      const node = summarise('cap', `${n} more alert${n === 1 ? '' : 's'} today (cap reached)`,
        `Your daily cap of ${cap} alerts is reached: further new-idea alerts are collapsed here (expand to read them) and kept in the alert history. Alerts about your own open / taken trades (targets, trails, early-exit warnings, stops) are never capped.`, capped);
      node.classList.add('alert-cap-line');
      top_.push({at: -Infinity, node});
    }
    alertSummaries.forEach((s, key) => { if (!used.has(key)) { s.node.remove(); alertSummaries.delete(key); } });
    // R-101: tell the alert history which alerts were shown, collapsed (info / flood) or capped (alert-acks.js records it)
    try {
      const ids = arr => arr.flatMap(m => m.g.ids);
      const shown = groups.filter(g => g.tier === 'critical' || (g.tier === 'action' && !flood && !capped.some(c => c.g === g))).flatMap(g => g.ids);
      window.dispatchEvent(new CustomEvent('mia-alert-display', {detail: {shown, collapsed: [...ids(info), ...[...byType.values()].flatMap(ids)], capped: ids(capped)}}));
    } catch { /* history is a study aid; the feed itself never depends on it */ }
    top_.sort((a, b) => b.at - a.at);
    placeNodes(alertsFeed, top_.map(t => t.node), alertsEmpty);
    const keep = new Set(top_.map(t => t.node));
    [...alertsFeed.children].forEach(child => { if (child !== alertsEmpty && !keep.has(child)) child.remove(); });
    if (top > 0) alertsFeed.scrollTop = top + (alertsFeed.scrollHeight - before);   // the user's place stays put
    alertsEmpty.hidden = groups.length > 0;
    if (!groups.length && alertsEmpty.parentNode !== alertsFeed) alertsFeed.appendChild(alertsEmpty);
    alertsLoaded = true;
    const {critical, action} = updateAlertBadges(groups);
    alertsSummary.classList.toggle('has-critical', critical > 0);
    renderMeter();
    setText(alertsSummary, `Alerts · ${top_.length}${critical ? ` · ${critical} critical unacknowledged` : ''}${!critical && action ? ' ●' : ''}${quiet ? ' · opening window: quiet' : ''}`,
      'Stop / target / trail / limit events of your positions. Alerts are never approvals.');
    if (newCritical && soundBox.checked && soundAllowed()) beep();
  }
  ackAll.addEventListener('click', () => {
    groupAlerts(lastAlertList).forEach(g => { if (!isAcked(g)) ackGroup(g); });
    saveAcks();
    renderAlerts(lastAlertList);
  });

  // T-333 (R-098): INFO line "N new observed signals" (counts from GET /api/orchestrator/observed-signals, handed over by
  // observed-panel.js in the `mia-observed-counts` event so the endpoint is read once). Collapsed, no sound, no badge, no
  // title change, and no Approve: an observed signal is never approvable. "New" = more than this browser tab has looked at today.
  const obsLine = el('details', 'alert-summary tier-info observed-line');
  obsLine.hidden = true;
  const obsHead = el('summary'), obsBody = el('div', 'alert-summary-body');
  const obsOpen = el('button', 'btn btn-small', 'Open the Observed signals panel');
  obsOpen.type = 'button';
  obsBody.append(el('p', 'mon-note', 'Observation only: these signals are tracked, never approvable, and make no sound. Nothing is ordered.'), obsOpen);
  obsLine.append(obsHead, obsBody);
  alertsSec.insertBefore(obsLine, alertsFeed);
  let obsTotal = 0;
  const obsKey = () => `observed-seen-${todayIst()}`;
  const obsSeen = () => { try { return Number(sessionStorage.getItem(obsKey())) || 0; } catch { return 0; } };
  function renderObserved(total) {
    obsTotal = num(total) ? total : 0;
    const fresh = Math.max(0, obsTotal - obsSeen());
    if (obsLine.hidden !== !fresh && hovering(alertsSec)) return;   // hover-freeze: the line appears / leaves on the next update
    obsLine.hidden = !fresh;
    setText(obsHead, `${fresh} new observed signal${fresh === 1 ? '' : 's'}`, 'Observed signals are shown for observation only (not approvable). Open to mark them as seen.');
  }
  obsLine.addEventListener('toggle', () => { if (obsLine.open) { try { sessionStorage.setItem(obsKey(), String(obsTotal)); } catch {} } });
  obsOpen.addEventListener('click', () => {
    const panel = document.getElementById('observed-panel');
    if (panel) { panel.hidden = false; panel.open = true; panel.scrollIntoView({block: 'nearest'}); }
    try { sessionStorage.setItem(obsKey(), String(obsTotal)); } catch {}
    renderObserved(obsTotal);
  });
  window.addEventListener('mia-observed-counts', event => renderObserved(event.detail?.total));

  // ── Watch: the NIFTY index plan as a card, never an approval (O-4, FT-06) ──────────────────────────────────────────
  const watchRows = new Map();   // event_id -> {node, sig}
  const nameOfLevelSide = (k, side) => k ? `${kiteName(k)}` : 'contract will be named at the trigger';
  function planStatus(item) {
    const pay = item.payload || {};
    if (item.status === 'LAPSED') return ['lapsed', 'lapsed'];
    const s = String(pay.state || pay.watch_state || pay.status || '').toUpperCase();
    if (/UP|ABOVE|BULL/.test(s) && /TRIG|BROKE|BREAK/.test(s)) return ['triggered ↑', 'up'];
    if (/DOWN|BELOW|BEAR/.test(s) && /TRIG|BROKE|BREAK/.test(s)) return ['triggered ↓', 'down'];
    return ['waiting', 'wait'];
  }
  function renderWatch(items) {
    const list = (items || []).filter(i => queueKind(i) === 'watch').sort(newestFirst);
    const wanted = new Set(list.map(i => i.event_id));
    const frozen = hovering(watchList);
    if (!frozen) watchRows.forEach((entry, id) => { if (!wanted.has(id)) { entry.node.remove(); watchRows.delete(id); } });
    let anchor = null;
    const spot = Number(String(document.getElementById('nifty-price')?.textContent || '').replace(/[^0-9.]/g, ''));
    for (const item of list) {
      let entry = watchRows.get(item.event_id);
      if (!entry) {
        if (frozen) continue;
        const node = el('div', 'watch-card');
        node.dataset.key = item.event_id;
        node.addEventListener('click', event => { if (!event.target.closest('button, a, .mon-copy')) selectKey(`watch:${item.event_id}`); });
        entry = {node, sig: null};
        watchRows.set(item.event_id, entry);
      }
      const pay = item.payload || {};
      const [statusText, statusTone] = planStatus(item);
      const sig = JSON.stringify([item.status, pay.state, pay.contracts, pay.bullish_above, pay.bearish_below, pay.upside, pay.downside, spot ? Math.round(spot) : 0, mode]);
      if (entry.sig !== sig) {
        entry.sig = sig;
        const head = el('div', 'watch-head');
        head.append(el('strong', null, `${pay.symbol || item.symbol || 'NIFTY'} levels`), el('span', 'mon-meta', stamp(itemTimeIso(item))),
          Object.assign(el('span', `watch-status st-${statusTone}`, statusText), {title: 'WATCHING until a level breaks and holds; an entry idea then appears under "ideas to approve". Nothing to approve here.'}),
          ...(mode === 'replay' ? [el('span', 'idea-chip is-test', 'TEST')] : []));
        const rows = [head];
        for (const [side, word, level, path, arrow] of [['CE', 'above', pay.bullish_above, pay.upside, '▲'], ['PE', 'below', pay.bearish_below, pay.downside, '▼']]) {
          if (!num(level)) continue;
          const k = pay.contracts?.[side];
          const line = el('div', 'watch-line');
          const away = spot ? ` · ${price(Math.abs(level - spot))} away (${(Math.abs(level - spot) / spot * 100).toFixed(2)}%)` : '';
          line.append(el('span', `watch-level lvl-${side.toLowerCase()}`, `${arrow} ${word} ${price(level)}${away}`),
            el('span', 'watch-path', (path || []).length ? `then ${path.map(v => price(v)).join(' → ')}` : ''),
            Object.assign(el('span', 'watch-contract', k ? `Contract if it breaks: ${nameOfLevelSide(k, side)}` : `Contract: ${nameOfLevelSide(null, side)}${pay.contract_reason ? ` (${pay.contract_reason})` : ''}`),
              {title: k ? '' : 'The CE / PE is chosen from the nearest strike when the level breaks.'}));
          if (k?.tradingsymbol) line.append(...kiteSymbolBits(k));
          rows.push(line);
        }
        entry.node.replaceChildren(...rows);
      }
      let next = anchor ? anchor.nextSibling : watchList.firstChild;
      if (next !== entry.node) watchList.insertBefore(entry.node, next);
      anchor = entry.node;
    }
    watchSec.hidden = !watchRows.size;
    setText(watchH.meta, `${watchRows.size} · levels only, nothing to approve`);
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
  // Apply deferred inserts / removals: the pointer left a list, or the user clicked a "N new" pill.
  function thaw() {
    applyNow = true;
    try {
      if (monitor) { renderActive(monitor); renderWaiting(monitor.waiting || []); }
      renderQueue();
    } finally { applyNow = false; }
  }
  // The live monitor (positions, waiting ideas, alerts) is ALWAYS polled, also while a Replay excursion is open:
  // the user's money is live even while reviewing (T-254 / FT-05).
  async function pollMonitor(force) {
    clearTimeout(monitorTimer);
    if (!force && (document.hidden || host.hidden)) { scheduleMonitor(); return; }
    if (polling) return;
    polling = true;
    try {
      const response = await fetch('/api/orchestrator/monitor?mode=live');
      const data = await window.readMarketJson(response);
      if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
      if (monitorError) { monitorError = null; monitorVersion = null; }
      window.MIA_MONITOR = {config: data.config};   // read by the Markets tab (closed-panel linger); no trade data
      const changed = data.version !== monitorVersion;
      monitor = data;
      soundGate().gap = data.alerts_policy?.enabled ? Number(data.alerts_policy.sound_min_gap_seconds) * 1000 : null;
      if (changed) {
        monitorVersion = data.version;
        renderActive(data);
        renderWaiting(data.waiting || []);
        renderQueue();
        renderAlerts(data.alerts || []);
        autoSelect();
        markSelected();
        dockRender(false);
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
    } finally { polling = false; scheduleMonitor(); }
  }
  deskLeft.addEventListener('mouseleave', () => thaw());
  queueSec.addEventListener('mouseleave', () => thaw());
  alertsSec.addEventListener('mouseleave', () => thaw());
  setInterval(() => waitRows.forEach(entry => setText(entry.left, leftText(entry.left.dataset.lapse))), 30000);

  let replayQueue = null;
  async function loadReplayQueue() {
    try {
      const response = await fetch('/api/orchestrator/inbox?mode=replay&view=queue&limit=500');
      const data = await window.readMarketJson(response);
      if (mode !== 'replay') return;
      if (!response.ok) throw new Error(data.detail || 'unavailable');
      // FT-07: TEST rows lapse like live ones. Replay results from an earlier day are history, not approvals: they are
      // listed read-only in "TEST backlog". Lifecycle notices are dropped from the queue (they belong to their idea).
      const today = todayIst();
      const items = [], watch = [], backlog = [];
      for (const item of data.items || []) {
        const kind = queueKind(item);
        if (kind === 'lifecycle') continue;
        if (istDay(item.received_at || item.event_at) !== today) backlog.push(item);
        else if (kind === 'watch') watch.push(item);
        else items.push(item);
      }
      replayQueue = {items, watch, backlog, blocked: [], held: [], forwarding_enabled: false};
      renderQueue();
      autoSelect();
      markSelected();
      dockRender(false);
    } catch (error) {
      replayQueue = null;
      queueEmpty.hidden = false;
      setText(queueEmpty, `TEST approval queue unavailable: ${error.message}`);
    }
  }

  // Switching Live <-> Replay resets only the queue / watch / ideas part. Positions, waiting ideas and alerts are live
  // and stay on screen in both modes.
  function resetQueueDom() {
    queueRows.forEach(entry => entry.row.remove());
    queueRows.clear();
    goneAt.clear();
    watchRows.forEach(entry => entry.node.remove());
    watchRows.clear();
    queueLoaded = false;
    replayQueue = null;
    queueEmpty.hidden = false;
    backlogBox.hidden = true;
    setText(queueEmpty, 'Loading approval queue…');
    if (/^(q|watch):/.test(selectedKey || '')) { selectedKey = null; autoPicked = false; dockRender(true); }
  }
  function applyMode() {
    const replay = mode === 'replay';
    monitorBox.classList.toggle('is-replay', replay);
    host.classList.toggle('is-replay-mode', replay);
    replayOnly.hidden = !replay;
    liveBtn.setAttribute('aria-pressed', String(!replay));
    replayBtn.setAttribute('aria-pressed', String(replay));
  }
  function setMode(next) {
    mode = next;   // deliberately NOT remembered: a reload always opens Live (FT-05)
    lastIdeas = []; lastTop = null;
    clearCards();
    resetQueueDom();
    applyMode();
    refresh();
    if (monitor) { renderQueue(); autoSelect(); markSelected(); dockRender(true); }
  }
  liveBtn.addEventListener('click', () => { if (mode !== 'live') setMode('live'); });
  replayBtn.addEventListener('click', () => { if (mode !== 'replay' && window.MIA_FMT?.testGate?.(testMode).available) setMode('replay'); });   // 8 Oct: never in market hours
  replayBtn.textContent = 'Test data';
  replayBtn.title = 'REPLAY / TEST DATA: recorded sessions only, never forwarded. Your live positions and alerts stay visible. Not remembered across reloads.';
  liveBtn.textContent = 'Live';
  runBtn.addEventListener('click', async () => {
    runBtn.disabled = true;
    runBtn.textContent = 'Running…';
    try {
      const sessions = testMode?.replay?.default_sessions || [];
      const response = await fetch('/api/orchestrator/replay/ideas', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({sessions})});
      const data = await window.readMarketJson(response);
      if (!response.ok) throw new Error(data.detail || 'Replay failed');
      setMode('replay');
    } catch (error) { banner.textContent = `Replay failed: ${error.message}`; }
    finally { runBtn.disabled = false; runBtn.textContent = '▶ Run test replay'; }
  });

  async function refresh() {
    try {
      testMode = await (await fetch('/api/orchestrator/test-mode')).json();
      const gate = window.MIA_FMT?.testGate?.(testMode) || {available: false, reason: 'TEST data is off.'};
      if (!gate.available && mode === 'replay') { setMode('live'); return; }   // 8 Oct: TEST data never during the live session
      replayBtn.hidden = !testMode.enabled;
      replayBtn.disabled = !gate.available;
      replayBtn.title = gate.available ? window.MIA_FMT.TEST_TITLE : gate.reason;
      runBtn.hidden = mode !== 'replay' || !testMode.active;
      liveBtn.setAttribute('aria-pressed', String(mode === 'live'));
      replayBtn.setAttribute('aria-pressed', String(mode === 'replay'));
      banner.hidden = mode !== 'replay';
      banner.classList.add('replay-banner');
      banner.textContent = `REPLAY · TEST DATA — ${testMode.label}; signals replayed from historical candles (${(testMode.replay?.default_sessions || []).join(', ')}). Not live recommendations; never forwarded. Press Live to return; this view is not remembered.`;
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
  dockRender(true);
  refresh();
  pollMonitor(true);
  // MIA paper ideas: 60 s, patched by key (charts stay alive). The monitor has its own poll (monitoring.poll_seconds).
  setInterval(() => { if (!document.hidden && !host.hidden) refresh(); }, 60000);
  window.addEventListener('workspace-visible', event => { if (event.detail === 'Triggered') { pollMonitor(true); dockRender(true); } });
})();
