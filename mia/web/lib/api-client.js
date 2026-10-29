import { serverBaseUrl, backendUrl, createReadTransport, orchestratorBaseUrl } from './backend-transport';
import { recordRequest } from './telemetry';

export async function getDashboardMarket(path, params = '') {
  const response = await tracedFetch(`/api/broker/kite/dashboard/${path}${params ? `?${params}` : ''}`);
  if (!response.ok) throw new Error('Dashboard market source unavailable');
  return response.json();
}


// T-129: REST and streams go through this origin's server proxy (T-771, T-1598).
const AI_BASE_URL = serverBaseUrl();

const _bootstrapFetch = typeof globalThis.fetch === 'function'
  ? globalThis.fetch.bind(globalThis)
  : null;

function _resolveFetch() {
  if (typeof globalThis.fetch === 'function') return globalThis.fetch.bind(globalThis);
  if (_bootstrapFetch) return _bootstrapFetch;
  throw new Error('Fetch API is unavailable');
}

function _requestId() {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) return crypto.randomUUID();
  return `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function _pageName() {
  if (typeof window === 'undefined') return 'server';
  return window.location?.pathname || 'unknown';
}

const directTransport = createReadTransport((input, init) => _resolveFetch()(input, init));

/** Window event after a write (any method but GET / HEAD) the backend accepted; the data hub then drops its kept
 * answers (lib/data-hub.js), so a page's re-read after its write is a request, not the answer from before the write. */
export const BACKEND_WRITE_EVENT = 'mm-backend-write';
const READ_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);

async function tracedFetch(input, init = {}) {
  const method = (init?.method || 'GET').toUpperCase();
  const url = backendUrl(typeof input === 'string' ? input : String(input?.url || ''), AI_BASE_URL);
  const rid = _requestId();
  const cid = rid;
  const started = Date.now();
  const headers = new Headers(init?.headers || {});
  if (!headers.get('x-request-id')) headers.set('x-request-id', rid);
  if (!headers.get('x-correlation-id')) headers.set('x-correlation-id', cid);
  if (!headers.get('x-client-page')) headers.set('x-client-page', _pageName());
  if (!headers.get('x-client-action')) headers.set('x-client-action', `${method} ${url}`);

  try {
    const res = await directTransport(url, { ...init, headers });
    const elapsed = Date.now() - started;
    recordRequest({path:url,method,status:res.status,duration_ms:elapsed,request_id:rid});
    if (res.ok && !READ_METHODS.has(method) && typeof window !== 'undefined') window.dispatchEvent(new Event(BACKEND_WRITE_EVENT));
    return res;
  } catch (err) {
    const elapsed = Date.now() - started;
    recordRequest({path:url,method,status:0,duration_ms:elapsed,request_id:rid});
    throw err;
  }
}

async function aiFetch(path) {
  const response = await tracedFetch(`${AI_BASE_URL}${path}`, { cache: 'no-store' });
  if (!response.ok) throw new Error(`Failed to fetch ${path}`);
  return response.json();
}

export async function getNews(queryString) {
  return aiFetch('/news?' + queryString);
}

export async function getMarketNews({ offset = 0, limit = 60, refresh = false, windowHours = 72, signal } = {}) {
  const params = new URLSearchParams({
    window_hours: String(windowHours),
    region: 'ALL',
    large_only: 'false',
    include_us_macro: 'true',
    min_sources: '1',
    offset: String(Math.max(0, Number(offset) || 0)),
    limit: String(Math.max(1, Math.min(60, Number(limit) || 60))),
    refresh: String(Boolean(refresh)),
  });
  const response = await tracedFetch(`/api/news?${params.toString()}`, { cache: 'no-store', signal });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data?.detail || data?.message || 'Failed to fetch market news');
  }
  return data;
}

// T-177: AI models moved to AIAD (T-104); the server ignores the old ai_model query parameter.
export async function getDetail(id) {
  return aiFetch('/news/' + encodeURIComponent(id));
}

export async function getBatchOverview() {
  return aiFetch('/operations/batches');
}

// T-216: after-close batch failures, UNAVAILABLE sources and a missing F&O ban list (read-only).
export async function getBatchHealth() {
  const base=orchestratorBaseUrl();
  // Windows-mounted candle archives need a cold metadata scan on the first check; allow that
  // read to finish instead of converting a slow local volume into a false UNAVAILABLE state.
  const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),20000);
  try {
    const response=await tracedFetch(`${base}/api/orchestrator/batch-health`,{signal:controller.signal});
    if(!response.ok)throw new Error('Orchestrator batch health unavailable');
    return response.json();
  } finally {clearTimeout(timer);}
}

// T-1143: Kite REST use per endpoint family from the shared limiter (Orchestrator Operations summary; metadata only).
export async function getKiteUsage() {
  const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),8000);
  try {
    const response=await tracedFetch(`${orchestratorBaseUrl()}/api/operations/summary`,{signal:controller.signal});
    if(!response.ok)throw new Error('Operations summary unavailable');
    return (await response.json())?.market_data_requests || null;
  } finally {clearTimeout(timer);}
}

// T-1021: the nightly backtest's per-family results (read-only, from the same gate cache the ideas gate reads).
export async function getBacktestFamilies() {
  const base=orchestratorBaseUrl();
  const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),20000);
  try {
    const response=await tracedFetch(`${base}/api/orchestrator/backtest/families`,{signal:controller.signal});
    if(!response.ok)throw new Error(`Backtest results unavailable (HTTP ${response.status})`);
    return response.json();
  } finally {clearTimeout(timer);}
}

// T-1392: the Test-a-day runs (GET only here; the Desk Review section starts a run). 403 while the session is live.
export async function getTestDayRuns() {
  const base=orchestratorBaseUrl();
  const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),20000);
  try {
    const response=await tracedFetch(`${base}/api/orchestrator/test-day/runs`,{signal:controller.signal,cache:'no-store'});
    const body=await response.json().catch(()=>null);
    if(!response.ok)throw new Error(typeof body?.detail==='string'?body.detail:`Test a day unavailable (HTTP ${response.status})`);
    return body;
  } finally {clearTimeout(timer);}
}

// T-216: manual F&O ban-list load through the same-origin Orchestrator proxy (the route's cross-site guard applies).
// Body: {symbols, as_of, source: 'MANUAL'}; resolves to the server's {set, as_of, source}, rejects with its message.
export async function loadFnoBanList(payload) {
  const base=orchestratorBaseUrl();
  const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),10000);
  try {
    const response=await tracedFetch(`${base}/api/orchestrator/ban-list`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),signal:controller.signal});
    const body=await response.json().catch(()=>null);
    if(!response.ok)throw new Error(typeof body?.detail==='string'?body.detail:`Orchestrator refused the ban list (HTTP ${response.status})`);
    return body;
  } finally {clearTimeout(timer);}
}

export async function getLedgerMaintenance() {
  const response = await tracedFetch('/api/ledger-maintenance');
  if (!response.ok) throw new Error('Failed to fetch ledger maintenance data');
  return response.json();
}

export async function getOrdersView() {
  const response = await tracedFetch('/api/orders');
  if (!response.ok) throw new Error('Failed to fetch orders data');
  return response.json();
}

export async function getPortfolioView() {
  const response = await tracedFetch('/api/portfolio');
  if (!response.ok) throw new Error('Failed to fetch portfolio data');
  return response.json();
}

export async function getAuditView() {
  const response = await tracedFetch('/api/audit');
  if (!response.ok) throw new Error('Failed to fetch audit data');
  return response.json();
}

export async function getSettingsView() {
  const response = await tracedFetch('/api/settings');
  if (!response.ok) throw new Error('Failed to fetch settings data');
  return response.json();
}

export async function getFinanceAccounts() {
  const response = await tracedFetch('/api/finance/accounts');
  if (!response.ok) throw new Error('Failed to fetch finance accounts');
  return response.json();
}

export async function createFinanceAccount(payload) {
  const response = await tracedFetch('/api/finance/accounts', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw new Error('Failed to create finance account');
  return response.json();
}

export async function getFinanceTransactions(accountId) {
  const suffix = accountId ? '?account_id=' + encodeURIComponent(accountId) : '';
  const response = await tracedFetch('/api/finance/transactions' + suffix);
  if (!response.ok) throw new Error('Failed to fetch finance transactions');
  return response.json();
}

export async function runSalaryCredit(payload) {
  const response = await tracedFetch('/api/finance/salary-credit', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw new Error('Failed to run salary credit');
  return response.json();
}

export async function getFinanceForecast() {
  const response = await tracedFetch('/api/finance/forecast');
  if (!response.ok) throw new Error('Failed to fetch finance forecast');
  return response.json();
}

export async function getConsolidatedNews(queryString) {
  const response = await tracedFetch('/api/news/consolidated?' + queryString);
  if (!response.ok) throw new Error('Failed to fetch consolidated news');
  return response.json();
}

export async function getStockDeepDive(ticker) {
  const response = await tracedFetch('/api/stocks/' + encodeURIComponent(ticker) + '/deep-dive');
  if (!response.ok) throw new Error('Failed to fetch stock deep dive');
  return response.json();
}

export async function getZerodhaHoldings(portfolioId = 'utkarsh') {
  const response = await tracedFetch(`/api/zerodha/holdings?portfolio=${encodeURIComponent(portfolioId)}`, { cache: 'no-store' });
  if (!response.ok) {
    return [];
  }
  const holdings = await response.json();
  // Attach data-source metadata so the UI can show live vs cached banner
  const source = response.headers.get('X-Holdings-Source') || 'live';
  const syncedAt = response.headers.get('X-Holdings-Synced-At') || '';
  if (Array.isArray(holdings)) {
    holdings._source = source;
    holdings._syncedAt = syncedAt;
  }
  return holdings;
}

// T-256: like getZerodhaHoldings but keeps the failure reason (the server's own detail) instead of returning [] - an
// empty list on a failed read would be shown as "no holdings". Never throws.
export async function getKiteHoldingsResult(portfolioId = 'utkarsh') {
  try {
    const response = await tracedFetch(`/api/zerodha/holdings?portfolio=${encodeURIComponent(portfolioId)}`, { cache: 'no-store' });
    const body = await response.json().catch(() => null);
    if (!response.ok) return { ok: false, status: response.status, detail: typeof body?.detail === 'string' ? body.detail : '', rows: [] };
    return { ok: true, status: response.status, detail: '', rows: Array.isArray(body) ? body : [],
      source: response.headers.get('X-Holdings-Source') || '', syncedAt: response.headers.get('X-Holdings-Synced-At') || '' };
  } catch { return { ok: false, status: 0, detail: 'The MarketMind server did not answer', rows: [] }; }
}

export async function getZerodhaPortfolioAnalysis(portfolioId = 'utkarsh') {
  const params = new URLSearchParams({ portfolio: portfolioId });
  const response = await tracedFetch('/api/zerodha/portfolio-analysis?' + params.toString());
  if (!response.ok) {
    return {
      concentrationRisk: 'unknown',
      sectorExposure: [],
      pnlCommentary: 'Live portfolio analysis is temporarily unavailable. Showing fallback state.',
      insights: [],
      holdingInsights: [],
      mutualFunds: [],
      mutualFundInsights: [],
      activeBroker: '',
      activeAccount: '',
      generatedAt: new Date().toISOString(),
    };
  }
  return response.json();
}

// T-1928 (live 28-29 Oct: reads the services answer in 0.7 s took 3.6 s in the browser): the app is served over HTTP/1.1,
// where the browser keeps at most 6 connections to the app for ALL its tabs, and every price stream holds one open. Each
// caller used to open its own EventSource (the Charts page 2: the main chart and the paired pane; each quick view one
// more), so a tab or two left the page's reads queueing for a free connection. Now a tab has ONE price stream for all
// its callers: the union of their symbols (at most PRICE_STREAM_MAX, the server's limit; more opens a second stream), each
// caller handed only its own symbols' prices. A caller asking for a symbol the stream lacks reopens it with the new union
// (once per burst of subscribes); one whose symbols it already has gets the last prices of them at once.
const PRICE_STREAM_MAX = 50;
const priceChannels = new Set();
/** "EXCHANGE:SYMBOL" as the server reads a requested symbol (no exchange: an option or future is NFO, else NSE). */
export function priceStreamKey(symbol, exchange = '') {
  const raw = String(symbol || '').trim().toUpperCase();
  if (!raw) return '';
  if (raw.includes(':')) return raw;
  const market = String(exchange || '').trim().toUpperCase() || (/(CE|PE|FUT)$/.test(raw) ? 'NFO' : 'NSE');
  return `${market}:${raw}`;
}
const rowKey = row => priceStreamKey(row?.symbol, row?.exchange);

function openPriceChannel(channel) {
  // T-1209: one path, the web app's /mia-backend/server rewrite (front-door-routes.json), like every other server read;
  // the server's SSE answer says Cache-Control: no-transform, so the proxy passes each message as sent (measured 25 Oct
  // on the live app: first message 0.036 s, the same as the retired Next handler's 0.039 s). A non-200 answer (the
  // server restarting -> proxy 503) closes an EventSource for good, so the price froze until a page reload (T-786).
  // Reopen a CLOSED stream with backoff (1 s .. 30 s).
  if (channel.closed) return;
  const spellings = [...channel.keys.values()];
  const qs = spellings.length ? `?symbols=${spellings.map(encodeURIComponent).join(',')}` : '';
  const es = new EventSource(`${serverBaseUrl()}/zerodha/prices/stream${qs}`);
  channel.es = es;
  es.onmessage = (evt) => {
    if (channel.es !== es) return;
    channel.retryMs = 1000;
    let packet;
    try { packet = JSON.parse(evt.data); } catch { return; /* ignore parse errors */ }
    if (Array.isArray(packet?.prices)) {
      for (const row of packet.prices) channel.last.set(rowKey(row), row);
      const {prices: _rows, ...meta} = packet;
      channel.meta = meta;
    }
    for (const sub of [...channel.subs]) deliverPrices(sub, packet);
  };
  es.onerror = () => {
    if (channel.es !== es) return;
    for (const sub of [...channel.subs]) sub.onPrice({source: 'none', prices: [], ws: {connected: false}, error: 'ticker_stream_unavailable'});
    if (channel.closed || es.readyState !== (EventSource.CLOSED ?? 2) || channel.retryTimer) return;
    es.close();
    channel.retryTimer = setTimeout(() => { channel.retryTimer = null; openPriceChannel(channel); }, channel.retryMs);
    channel.retryMs = Math.min(channel.retryMs * 2, 30_000);
  };
}

/** A caller's view of a packet: only its own symbols' prices (a caller without symbols takes the whole packet). */
function deliverPrices(sub, packet) {
  if (!sub.keys.size || !Array.isArray(packet?.prices)) { sub.onPrice(packet); return; }
  sub.onPrice({...packet, prices: packet.prices.filter(row => sub.keys.has(rowKey(row)))});
}

function reopenPriceChannel(channel) {
  channel.reopenQueued = false;
  if (channel.closed) return;
  const keys = new Map();
  for (const sub of channel.subs) for (const [key, spelling] of sub.wanted) if (!keys.has(key)) keys.set(key, spelling);
  channel.keys = keys;
  channel.es?.close();
  if (channel.retryTimer) clearTimeout(channel.retryTimer);
  channel.retryTimer = null;
  channel.retryMs = 1000;
  openPriceChannel(channel);
}

/**
 * Subscribe to the live prices SSE stream (one stream per tab for every caller, T-1928).
 * @param {(payload: object) => void} onPrice  called on each price update (only this caller's symbols' prices)
 * @param {string[]=}                 symbols  the symbols ("NSE:NIFTY", "NFO:NIFTY26N0425200CE" or a bare symbol)
 * @returns {{ close: () => void }}  call .close() to unsubscribe
 */
export function subscribeLivePricesStream(onPrice, symbols) {
  const wanted = new Map();
  for (const s of symbols || []) { const key = priceStreamKey(s); if (key && !wanted.has(key)) wanted.set(key, String(s).trim()); }
  const sub = {onPrice, wanted, keys: new Set(wanted.keys())};
  const covers = c => [...wanted.keys()].every(k => c.keys.has(k));
  // the symbols a stream will carry: its open ones and those of callers waiting for its reopen
  const fits = c => new Set([...c.keys.keys(), ...[...c.subs].flatMap(s => [...s.wanted.keys()]), ...wanted.keys()]).size <= PRICE_STREAM_MAX;
  let channel = wanted.size ? [...priceChannels].find(c => c.keys.size && covers(c)) || [...priceChannels].find(c => c.keys.size && fits(c)) : null;
  if (!channel) {
    channel = {keys: new Map(wanted), subs: new Set([sub]), es: null, retryMs: 1000, retryTimer: null, last: new Map(), meta: null, closed: false, reopenQueued: false};
    priceChannels.add(channel);
    openPriceChannel(channel);
  } else if (covers(channel)) {
    channel.subs.add(sub);
    // the stream already carries these symbols: hand over their last prices now (an off-market stream sends its one
    // snapshot only when it opens)
    if (channel.meta) {
      const rows = [...wanted.keys()].map(k => channel.last.get(k)).filter(Boolean);
      const meta = channel.meta;
      setTimeout(() => { if (channel.subs.has(sub)) sub.onPrice({...meta, prices: rows}); }, 0);
    }
  } else {
    channel.subs.add(sub);
    if (!channel.reopenQueued) { channel.reopenQueued = true; queueMicrotask(() => reopenPriceChannel(channel)); }
  }
  const owner = channel;
  return { close: () => {
    if (!owner.subs.delete(sub) || owner.subs.size) return;
    owner.closed = true;
    priceChannels.delete(owner);
    if (owner.retryTimer) clearTimeout(owner.retryTimer);
    owner.retryTimer = null;
    owner.es?.close();
  } };
}

/**
 * Subscribe to the server WebSocket that pushes combined { holdings, prices }
 * state every 5s. Connects directly to the AI backend (Next.js route handlers
 * cannot proxy WebSocket upgrades). Auto-reconnects with backoff on drop, and
 * calls onStatus('connected'|'reconnecting'|'closed') so the UI can show a
 * clear live/stale indicator instead of silently going blank.
 * @param {string}   portfolioId
 * @param {(payload: object) => void} onMessage
 * @param {(status: string) => void=} onStatus
 * @returns {{ close: () => void }}
 */
export function subscribePortfolioSocket(portfolioId, onMessage, onStatus) {
  let ws = null;
  let closedByCaller = false;
  let retryMs = 1000;
  let retryTimer = null;

  const wsBase = AI_BASE_URL.replace(/^http/, 'ws');

  const connect = () => {
    if (closedByCaller) return;
    // Remote streams use the same-origin proxy, which does not carry WebSockets.
    if (!/^wss?:\/\//.test(wsBase)) { onStatus?.('closed'); return; }
    try {
      ws = new WebSocket(`${wsBase}/ws/portfolio?portfolio=${encodeURIComponent(portfolioId)}`);
    } catch {
      onStatus?.('closed');
      return;
    }
    ws.onopen = () => {
      if (closedByCaller) {
        ws.close();
        return;
      }
      retryMs = 1000;
      onStatus?.('connected');
    };
    ws.onmessage = (evt) => {
      try { onMessage(JSON.parse(evt.data)); } catch { /* ignore parse errors */ }
    };
    ws.onerror = () => { /* onclose follows; handled there */ };
    ws.onclose = () => {
      if (closedByCaller) return;
      onStatus?.('reconnecting');
      retryTimer = setTimeout(connect, retryMs);
      retryMs = Math.min(retryMs * 2, 15000);
    };
  };

  connect();

  return {
    close: () => {
      closedByCaller = true;
      if (retryTimer) clearTimeout(retryTimer);
      if (ws && ws.readyState === 1) ws.close();
      onStatus?.('closed');
    },
  };
}

/**
 * Subscribe to the server WebSocket that pushes ticker scan status every 2s.
 * Replaces HTTP polling of /tickers/scan/status. Same auto-reconnect pattern
 * as subscribePortfolioSocket.
 * @param {(status: object) => void} onMessage
 * @param {(status: string) => void=} onStatus
 * @returns {{ close: () => void }}
 */
export function subscribeScanStatusSocket(onMessage, onStatus) {
  let ws = null;
  let closedByCaller = false;
  let retryMs = 1000;
  let retryTimer = null;

  const wsBase = AI_BASE_URL.replace(/^http/, 'ws');

  const connect = () => {
    if (closedByCaller) return;
    // Remote streams use the same-origin proxy, which does not carry WebSockets.
    if (!/^wss?:\/\//.test(wsBase)) { onStatus?.('closed'); return; }
    try {
      ws = new WebSocket(`${wsBase}/ws/scan-status`);
    } catch {
      onStatus?.('closed');
      return;
    }
    ws.onopen = () => {
      if (closedByCaller) {
        ws.close();
        return;
      }
      retryMs = 1000;
      onStatus?.('connected');
    };
    ws.onmessage = (evt) => {
      try {
        const payload = JSON.parse(evt.data);
        if (payload?.type === 'status') onMessage(payload.status);
      } catch { /* ignore parse errors */ }
    };
    ws.onerror = () => { /* onclose follows; handled there */ };
    ws.onclose = () => {
      if (closedByCaller) return;
      onStatus?.('reconnecting');
      retryTimer = setTimeout(connect, retryMs);
      retryMs = Math.min(retryMs * 2, 15000);
    };
  };

  connect();

  return {
    close: () => {
      closedByCaller = true;
      if (retryTimer) clearTimeout(retryTimer);
      if (ws && ws.readyState === 1) ws.close();
      onStatus?.('closed');
    },
  };
}

export async function getTickerScanStatus() {
  const response = await tracedFetch('/api/tickers/scan/status', { cache: 'no-store' });
  if (!response.ok) {
    // CURRENT_STATE 7 Oct ("Scan status unavailable" over LAN, cause unconfirmed): keep the reason the gate or the
    // service gave (for example, 502 from an unavailable upstream) so the banner can show it.
    let detail = '';
    try { detail = (await response.json())?.detail || ''; } catch { /* not JSON */ }
    throw new Error(`${typeof detail === 'string' && detail ? detail : 'Failed to fetch ticker scan status'} (HTTP ${response.status})`);
  }
  return response.json();
}

export async function triggerTickerScan(payload = {}) {
  const response = await tracedFetch('/api/tickers/scan/run', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    let message = 'Failed to trigger ticker scan';
    try {
      const body = await response.json();
      if (body?.detail) message = body.detail;
      else if (body?.message) message = body.message;
    } catch {}
    throw new Error(message);
  }
  return response.json();
}

export async function syncTickerUniverse(forceRefresh = true) {
  const response = await tracedFetch('/api/tickers/universe', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ forceRefresh: forceRefresh !== false }),
  });
  if (!response.ok) {
    let message = 'Failed to sync ticker universe';
    try {
      const body = await response.json();
      if (body?.detail) message = body.detail;
      else if (body?.message) message = body.message;
    } catch {}
    throw new Error(message);
  }
  return response.json();
}

export async function getTickerAnalysis(symbol, exchange = '', force = false) {
  const params = new URLSearchParams();
  if (exchange) params.set('exchange', exchange);
  if (force) params.set('force', 'true');
  const query = params.toString();
  const response = await tracedFetch(`/api/tickers/${encodeURIComponent(symbol)}/analysis${query ? `?${query}` : ''}`, { cache: 'no-store' });
  if (!response.ok) {
    let message = `Failed to fetch analysis for ${symbol}`;
    try {
      const body = await response.json();
      if (body?.detail) message = body.detail;
      else if (body?.message) message = body.message;
    } catch {}
    throw new Error(message);
  }
  return response.json();
}

export async function getBacktestRuns({ symbol = '', limit = 20 } = {}) {
  const params = new URLSearchParams();
  if (symbol) params.set('symbol', symbol);
  params.set('limit', String(Math.max(1, Number(limit) || 20)));
  const response = await tracedFetch('/api/backtest/runs?' + params.toString(), { cache: 'no-store' });
  if (!response.ok) throw new Error('Failed to fetch backtest runs');
  return response.json();
}

export async function runBacktest(payload) {
  const response = await tracedFetch('/api/backtest/run', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(payload || {}),
  });
  if (!response.ok) {
    let message = 'Failed to run backtest';
    try {
      const body = await response.json();
      if (body?.detail) message = body.detail;
      else if (body?.message) message = body.message;
    } catch {}
    throw new Error(message);
  }
  return response.json();
}

// ── Broker account management ─────────────────────────────────────────────────
export async function getBrokerAccounts() {
  const res = await tracedFetch('/api/broker/accounts', { cache: 'no-store' });
  if (!res.ok) throw new Error('Failed to fetch broker accounts');
  return res.json();
}

export async function addBrokerAccount(payload) {
  const res = await tracedFetch('/api/broker/accounts', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err?.detail || 'Failed to add broker account');
  }
  return res.json();
}

export async function activateBrokerAccount(id) {
  const res = await tracedFetch(`/api/broker/accounts/${encodeURIComponent(id)}/activate`, {
    method: 'PUT',
  });
  if (!res.ok) throw new Error('Failed to activate broker account');
  return res.json();
}

export async function updateBrokerAccount(id, fields) {
  const res = await tracedFetch(`/api/broker/accounts/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(fields),
  });
  if (!res.ok) throw new Error('Failed to update broker account');
  return res.json();
}

export async function removeBrokerAccount(id) {
  const res = await tracedFetch(`/api/broker/accounts/${encodeURIComponent(id)}`, {
    method: 'DELETE',
  });
  if (!res.ok) throw new Error('Failed to remove broker account');
  return res.json();
}

export async function syncHoldingsFromMcp(accountId) {
  const suffix = accountId ? `?account_id=${encodeURIComponent(accountId)}` : '';
  const res = await tracedFetch(`/api/zerodha/holdings/sync${suffix}`, { method: 'POST' });
  return res.json();
}

export async function importHoldingsManual(holdings, broker = 'zerodha', account = 'manual') {
  const res = await tracedFetch('/api/zerodha/holdings/import', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ holdings, broker, account }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err?.detail || 'Import failed');
  }
  return res.json();
}

// ---------------------------------------------------------------------------
// Kite OAuth connect
// ---------------------------------------------------------------------------

export async function getKiteStatus() {
  const res = await tracedFetch('/api/broker/kite/status', { cache: 'no-store' });
  if (!res.ok) return { connected: false, hasApiKey: false, hasAccessToken: false, apiKeyHint: '' };
  return res.json();
}

// T-256: null when the status cannot be read, so "unreadable" is never shown as "not connected".
export async function getKiteConnection() {
  try {
    const res = await tracedFetch('/api/broker/kite/status', { cache: 'no-store' });
    const body = await res.json().catch(() => null);
    return res.ok && body && typeof body.connected === 'boolean' ? { connected: body.connected } : null;
  } catch { return null; }
}

async function manualHoldingsRequest(path, method, rows) {
  const response = await tracedFetch(`/api/zerodha/holdings/manual${path}`, {
    method,
    cache: 'no-store',
    ...(rows === undefined ? {} : {
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ rows }),
    }),
  });
  const body = await response.json().catch(() => null);
  if (!response.ok || !Array.isArray(body?.rows)) throw new Error('Manual holdings could not be saved. Please try again.');
  return body;
}

export function getManualHoldings() {
  return manualHoldingsRequest('', 'GET');
}

export function replaceManualHoldings(rows) {
  return manualHoldingsRequest('', 'PUT', rows);
}

export async function getKiteDiagnostics() {
  const res = await tracedFetch('/api/broker/kite/diagnostics', { cache: 'no-store' });
  if (!res.ok) return { connected: false, checks: [], message: 'Diagnostics unavailable' };
  return res.json();
}

// T-083/T-147: the browser never builds the Kite login URL or keeps the key/secret. It posts them
// once to the server (saved server-side, never echoed) and then navigates to this same-origin route,
// which redirects to Kite with a login URL built on the server.
export const KITE_LOGIN_PATH = '/api/broker/kite/login';

export async function saveKiteAppCredentials({ api_key, api_secret }) {
  // This endpoint intentionally has a same-origin Next handler which filters the server's response.
  // backendUrl() would otherwise rewrite /api/broker/* to the generic server proxy and bypass it.
  const res = await _resolveFetch()('/api/broker/kite/credentials', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ api_key, api_secret }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.detail || 'Saving Kite credentials failed');
  return data;
}

export async function completeKiteWithSavedSecret(request_token) {
  const res = await tracedFetch('/api/broker/kite/complete', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ request_token }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.detail || 'Token exchange with saved credentials failed');
  return data;
}

export async function disconnectKite() {
  const res = await tracedFetch('/api/broker/kite/disconnect', { method: 'POST' });
  if (!res.ok) throw new Error('Disconnect failed');
  return res.json();
}

export async function getPortfolioInsights(holdings) {
  const res = await tracedFetch('/api/zerodha/portfolio/insights', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ holdings }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.error || 'Failed to fetch portfolio insights');
  if (data?.error) throw new Error(data.error);
  return data;
}

// ---------------------------------------------------------------------------
// Live prices (Kite LTP cross-verification)
// ---------------------------------------------------------------------------

export async function getLivePrices(symbols = []) {
  const qs = symbols.length ? `?symbols=${encodeURIComponent(symbols.join(','))}` : '';
  const res = await tracedFetch(`/api/zerodha/live-prices${qs}`, { cache: 'no-store' });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.detail || data?.error || 'Failed to fetch live prices');
  return data;
}

export const backendFetch = tracedFetch;

export async function askResearch({query, symbol, sourceType, asOf}) {
  const response = await tracedFetch('/api/knowledge/ask', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({query,symbol:symbol || null,source_type:sourceType || null,as_of:asOf || null})});
  if(!response.ok) throw new Error('Research source request failed');
  return response.json();
}

// ── Session control (operator's daily actions; read-only towards trading) ──
async function sessionPost(path, body) {
  const response = await tracedFetch(`${AI_BASE_URL}${path}`, { method: 'POST', cache: 'no-store', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `Request failed (${response.status})`);
  return data;
}
export const getSessionNotes = () => aiFetch('/session/notes');
export const confirmSessionStep = (step, note = '') => sessionPost('/session/confirm', { step, note });
export const addSessionNote = (text, category = 'observation') => sessionPost('/session/notes', { text, category });
export const addSessionScreenshot = (payload) => sessionPost('/session/screenshots', payload);
