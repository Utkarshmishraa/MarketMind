import { athenaBaseUrl, athenaStreamBaseUrl, backendUrl, createReadTransport, orchestratorBaseUrl } from './backend-transport';
import { recordRequest } from './telemetry';

export async function getDashboardMarket(path, params = '') {
  const response = await tracedFetch(`/api/broker/kite/dashboard/${path}${params ? `?${params}` : ''}`);
  if (!response.ok) throw new Error('Dashboard market source unavailable');
  return response.json();
}

export async function getTradeJournal(sessionDate = '') {
  const response = await tracedFetch(`/api/broker/kite/trade-journal${sessionDate?`?session_date=${encodeURIComponent(sessionDate)}`:''}`);
  if (!response.ok) throw new Error('Trade journal unavailable');
  return response.json();
}
export async function saveTradeReview(tradeId, review) {
  const response = await tracedFetch(`/api/broker/kite/trade-journal/${encodeURIComponent(tradeId)}/review`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(review)});
  if (!response.ok) throw new Error('Review unavailable');
  return response.json();
}

// T-129: REST goes through this origin's /mia-backend/athena proxy; streams stay direct.
const AI_BASE_URL = athenaBaseUrl();
const AI_STREAM_URL = athenaStreamBaseUrl();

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

// T-177: AI models moved to AIAD (T-104); Athena ignores the old ai_model query parameter.
export async function getDetail(id) {
  return aiFetch('/news/' + encodeURIComponent(id));
}


export async function getSources() {
  return aiFetch('/sources');
}

export async function getDevelopmentBoard() {
  return aiFetch('/development/board');
}

export async function getBatchOverview() {
  return aiFetch('/operations/batches');
}

export async function getDailyDecisionReports() {
  const base=orchestratorBaseUrl();
  const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),8000);
  try {
    const response=await tracedFetch(`${base}/api/orchestrator/batch/daily?limit=20`,{signal:controller.signal});
    if(!response.ok)throw new Error('Orchestrator daily reports unavailable');
    return response.json();
  } finally {clearTimeout(timer);}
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

// T-1049: replay one recorded day through the alert service (GET state + last result; POST starts one run).
export async function getReplayCheck() {
  const base=orchestratorBaseUrl();
  const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),20000);
  try {
    const response=await tracedFetch(`${base}/api/orchestrator/replay/alert-check`,{signal:controller.signal,cache:'no-store'});
    if(!response.ok)throw new Error(`Replay check unavailable (HTTP ${response.status})`);
    return response.json();
  } finally {clearTimeout(timer);}
}

export async function startReplayCheck(session) {
  const base=orchestratorBaseUrl();
  const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),10000);
  try {
    const response=await tracedFetch(`${base}/api/orchestrator/replay/alert-check`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session}),signal:controller.signal});
    const body=await response.json().catch(()=>null);
    if(!response.ok)throw new Error(typeof body?.detail==='string'?body.detail:`The replay did not start (HTTP ${response.status})`);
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

export async function createFinanceTransaction(payload) {
  const response = await tracedFetch('/api/finance/transactions', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw new Error('Failed to create finance transaction');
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




export async function syncKnowledge() {
  const response = await tracedFetch('/api/knowledge/sync', { method: 'POST', cache: 'no-store' });
  if (!response.ok) throw new Error('Failed to sync knowledge');
  return response.json();
}

// The publish runs in the background; this reports its counts once it finishes.
export async function getKnowledgeSyncStatus() {
  const response = await tracedFetch('/api/knowledge/sync/status', { cache: 'no-store', signal: AbortSignal.timeout(10000) });
  if (!response.ok) throw new Error('Publish status unavailable');
  return response.json();
}

export async function getCandleStorageReport() {
  const response = await tracedFetch('/api/zerodha/candles/report', { cache: 'no-store' });
  if (!response.ok) throw new Error('Failed to fetch candle storage report');
  return response.json();
}

export async function getOfflineDataStatus() {
  const response = await tracedFetch('/api/zerodha/offline-data/status', { cache: 'no-store' });
  if (!response.ok) throw new Error('Failed to fetch offline data status');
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

// T-256: like getZerodhaHoldings but keeps the failure reason (Athena's own detail) instead of returning [] - an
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

export async function getPortfolios() {
  const response = await tracedFetch('/api/zerodha/portfolios', { cache: 'no-store' });
  if (!response.ok) return [];
  return response.json();
}

export async function importPortfolioCsv(portfolioId, csvText, portfolioName) {
  const response = await tracedFetch(`/api/zerodha/portfolio/${encodeURIComponent(portfolioId)}/import-csv`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ csv: csvText, name: portfolioName || portfolioId }),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data?.detail || 'CSV import failed');
  return data;
}

export function deletePortfolio(portfolioId) {
  return tracedFetch(`/api/zerodha/portfolio/${encodeURIComponent(portfolioId)}`, { method: 'DELETE' })
    .then(r => r.json().catch(() => ({})))
    .then(data => { if (data?.detail) throw new Error(data.detail); return data; });
}

/**
 * Subscribe to the live prices SSE stream.
 * @param {(payload: object) => void} onPrice  called on each price update
 * @param {string[]=}                 symbols  optional symbol filter
 * @returns {{ close: () => void }}  call .close() to unsubscribe
 */
export function subscribeLivePricesStream(onPrice, symbols) {
  const qs = symbols?.length ? `?symbols=${symbols.map(encodeURIComponent).join(',')}` : '';
  // SSE is proxied by Next on the current origin. A direct :8000 URL works only on
  // the host browser and fails in Docker/Tailscale where Athena is private.
  // A non-200 answer (Athena restarting -> proxy 503) closes an EventSource for good, so the
  // price froze until a page reload (T-786). Reopen a CLOSED stream with backoff (1 s .. 30 s).
  let es = null;
  let closedByCaller = false;
  let retryMs = 1000;
  let retryTimer = null;
  const open = () => {
    if (closedByCaller) return;
    es = new EventSource(`/api/zerodha/prices/stream${qs}`);
    es.onmessage = (evt) => {
      retryMs = 1000;
      try { onPrice(JSON.parse(evt.data)); } catch { /* ignore parse errors */ }
    };
    es.onerror = () => {
      onPrice({source: 'none', prices: [], ws: {connected: false}, error: 'ticker_stream_unavailable'});
      if (closedByCaller || es.readyState !== (EventSource.CLOSED ?? 2) || retryTimer) return;
      es.close();
      retryTimer = setTimeout(() => { retryTimer = null; open(); }, retryMs);
      retryMs = Math.min(retryMs * 2, 30_000);
    };
  };
  open();
  return { close: () => { closedByCaller = true; if (retryTimer) clearTimeout(retryTimer); retryTimer = null; es?.close(); } };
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

  const wsBase = AI_STREAM_URL.replace(/^http/, 'ws');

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

  const wsBase = AI_STREAM_URL.replace(/^http/, 'ws');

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



export async function getTickerUniverse({ query = '', signal = '', exchange = '', relevantOnly = true, offset = 0, limit = 200, tradabilityClass = '' } = {}) {
  const params = new URLSearchParams();
  if (query) params.set('query', query);
  if (signal) params.set('signal', signal);
  if (exchange && exchange !== 'ALL') params.set('exchange', exchange);
  params.set('relevant_only', relevantOnly ? 'true' : 'false');
  params.set('offset', String(Math.max(0, Number(offset) || 0)));
  params.set('limit', String(Math.max(1, Number(limit) || 200)));
  if (tradabilityClass) params.set('tradability_class', tradabilityClass);
  const response = await tracedFetch('/api/tickers/universe?' + params.toString(), { cache: 'no-store' });
  if (!response.ok) throw new Error('Failed to fetch ticker universe');
  return response.json();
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

export async function getTickerAnalysis(symbol, exchange = '', sizing = null, force = false) {
  const params = new URLSearchParams();
  if (exchange) params.set('exchange', exchange);
  if (sizing?.accountValue != null) params.set('account_value', String(sizing.accountValue));
  if (sizing?.riskPercent != null) params.set('risk_percent', String(sizing.riskPercent));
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

export async function getActiveBroker() {
  const res = await tracedFetch('/api/broker/active', { cache: 'no-store' });
  if (!res.ok) return { id: null, nickname: 'No account connected', broker: 'zerodha' };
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

export async function getHoldingsSyncStatus() {
  const res = await tracedFetch('/api/zerodha/holdings/sync', { cache: 'no-store' });
  if (!res.ok) return { exists: false, synced: 0, symbols: [], syncedAt: null };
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

export function importManualHoldings(rows) {
  return manualHoldingsRequest('/import', 'POST', rows);
}

export function replaceManualHoldings(rows) {
  return manualHoldingsRequest('', 'PUT', rows);
}

export async function getKiteDiagnostics() {
  const res = await tracedFetch('/api/broker/kite/diagnostics', { cache: 'no-store' });
  if (!res.ok) return { connected: false, checks: [], message: 'Diagnostics unavailable' };
  return res.json();
}

export async function connectKiteAccount({ api_key, api_secret, request_token }) {
  const res = await tracedFetch('/api/broker/kite/connect', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ api_key, api_secret, request_token }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.detail || 'Token exchange failed');
  return data;
}

// T-083/T-147: the browser never builds the Kite login URL or keeps the key/secret. It posts them
// once to Athena (saved server-side, never echoed) and then navigates to this same-origin route,
// which redirects to Kite with a login URL built on the server.
export const KITE_LOGIN_PATH = '/api/broker/kite/login';

export async function saveKiteAppCredentials({ api_key, api_secret }) {
  // This endpoint intentionally has a same-origin Next handler which filters Athena's response.
  // backendUrl() would otherwise rewrite /api/broker/* to the generic Athena proxy and bypass it.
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

export async function refreshSnapshotLtp() {
  const res = await tracedFetch('/api/zerodha/live-prices/refresh-snapshot', {
    method: 'POST',
    cache: 'no-store',
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.detail || data?.error || 'Failed to refresh live prices');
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
export const getSessionToday = () => aiFetch('/session/today');
export const getSessionNotes = () => aiFetch('/session/notes');
export const getSessionScreenshots = () => aiFetch('/session/screenshots');
export const confirmSessionStep = (step, note = '') => sessionPost('/session/confirm', { step, note });
export const addSessionNote = (text, category = 'observation') => sessionPost('/session/notes', { text, category });
export const addSessionScreenshot = (payload) => sessionPost('/session/screenshots', payload);
export const getSystemLinks = () => aiFetch('/system/links');
