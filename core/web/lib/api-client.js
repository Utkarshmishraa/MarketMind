import { serverBaseUrl, backendUrl, createReadTransport, ideasBaseUrl } from './backend-transport';
import { recordRequest } from './telemetry';
import { createReadScheduler, laneOf } from './read-order';

export async function getDashboardMarket(path, params = '') {
  const response = await tracedFetch(`/api/broker/kite/dashboard/${path}${params ? `?${params}` : ''}`);
  if (!response.ok) throw new Error('Home market source unavailable');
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

// T-2795: the browser's GETs go out in the one read order (lib/read-order.ts: header facts first, low-priority panels
// after the first reads settled); writes, streams and the server's own reads go straight out
let readOrder = null;
/** Tests: forget the read order's queue (the next browser GET makes a fresh one). */
export function resetReadOrder() { readOrder = null; }
function orderedFetch(input, init = {}) {
  const method = (init?.method || 'GET').toUpperCase();
  const url = typeof input === 'string' ? input : String(input?.url || '');
  if (typeof window === 'undefined' || method !== 'GET' || /stream|\/events(?:[/?]|$)/.test(url)) return _resolveFetch()(input, init);
  readOrder = readOrder || createReadScheduler();
  return readOrder.run(laneOf(url), () => _resolveFetch()(input, init), init?.signal || null);
}

const directTransport = createReadTransport(orderedFetch);

/** Window event after a write (any method but GET / HEAD) the backend accepted; the data hub then drops its kept
 * answers (lib/data-hub.js), so a page's re-read after its write is a request, not the answer from before the write. */
export const BACKEND_WRITE_EVENT = 'mm-backend-write';
const READ_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);

async function tracedFetch(input, init = {}) {
  const method = (init?.method || 'GET').toUpperCase();
  const url = backendUrl(typeof input === 'string' ? input : String(input?.url || ''));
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

// T-3099: region, linkedOnly and about are filtered by the server before it cuts the page (the page of a tab is a page of
// that tab's stories, not of everything); the News page's India tab asks for Indian stories only.
/** @param {{[key: string]: any, signal?: AbortSignal}} [opts] */
export async function getMarketNews({ offset = 0, limit = 60, refresh = false, windowHours = 72, region = 'ALL', linkedOnly = false, about = '',
  category = '', severity = '', officialOnly = false, source = '', sector = '', signal } = {}) {
  const params = new URLSearchParams({
    window_hours: String(windowHours),
    region,
    large_only: 'false',
    include_us_macro: String(region !== 'IN'),
    ...(linkedOnly ? {linked_only: 'true'} : {}),
    ...(about ? {about} : {}),
    // T-3611 step 8: the AI news store's marks filter the page before it is cut (each sent only when set)
    ...(category ? {category} : {}),
    ...(severity ? {severity} : {}),
    ...(officialOnly ? {official_only: 'true'} : {}),
    ...(source ? {source} : {}),
    ...(sector ? {sector} : {}),
    min_sources: '1',
    offset: String(Math.max(0, Number(offset) || 0)),
    // a read about named symbols (the News card of your positions and holdings) may hold more than one page of the feed;
    // the News page's first read holds two (T-3268: one read on load, not one per page)
    limit: String(Math.max(1, Math.min(about ? 200 : 120, Number(limit) || 60))),
    refresh: String(Boolean(refresh)),
  });
  const response = await tracedFetch(`/api/broker/news?${params.toString()}`, { cache: 'no-store', signal });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data?.detail || data?.message || 'Failed to fetch market news');
  }
  return data;
}

async function readJson(url, what) {
  const response = await tracedFetch(url, { cache: 'no-store' });
  let data = null;
  try { data = await response.json(); } catch { /* no body */ }
  if (!response.ok) throw new Error(data?.detail || `Could not read ${what} (HTTP ${response.status})`);
  return data;
}

/** T-3611 step 8: one news event (its articles, corrections apart, published vs first-seen, what it reaches). */
export function getNewsEvent(eventId) {
  return readJson(`/api/broker/news/events/${encodeURIComponent(eventId)}`, 'the news event');
}

/** T-3611 step 8: one instrument's modelled exposure links (DIRECT drivers, its sector's drivers INDIRECT). */
export function getNewsExposure(symbol) {
  return readJson(`/api/broker/news/exposure/${encodeURIComponent(symbol)}`, 'the exposure links');
}

/** T-4119: News › Drishti, every Drishti measure over `days` days (stored data and recorded prices only, 0 credits). */
export function getDrishtiIntelligence(days) {
  return readJson(`/api/broker/news/drishti/intelligence?days=${encodeURIComponent(days)}`, 'the Drishti view');
}

/** T-3749: the measured past effect of each kind of official filing over `days` days (stored filings and recorded closes). */
export function getEventClasses(days) {
  return readJson(`/api/broker/news/event-classes?days=${encodeURIComponent(days)}`, 'the filing kinds view');
}

/** T-3611 step 8: the news and macro event studies' last run (RESEARCH, NOT CERTIFIED). */
export function getEventStudies() {
  return readJson(`${ideasBaseUrl()}/api/ideas/backtest/event-studies`, 'the event studies');
}

// T-3273: the Backtest page's one prepared read per tab (ideas/backtest_view.py); My strategies is the owner's only.
const BACKTEST_VIEW = Object.freeze({
  families: base => `${base}/api/ideas/backtest/view/families`,
  'my-strategies': base => `${base}/api/ideas/backtest/view/my-strategies`,
  'research-rules': base => `${base}/api/ideas/backtest/view/research-rules`,
  notebook: base => `${base}/api/ideas/backtest/view/notebook`,   // T-3774: the research notebook
  works: base => `${base}/api/ideas/backtest/view/works`,   // T-4333: What works so far
  run: base => `${base}/api/ideas/backtest/view/run`,
});
/** @param {string} tab @param {{signal?: AbortSignal}} [opts] */
export async function getBacktestView(tab, {signal} = {}) {
  const path = BACKTEST_VIEW[tab];
  if (!path) throw new Error(`No Research tab ${tab}`);
  const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),20000);
  if (signal) signal.addEventListener('abort', () => controller.abort());
  try {
    const response=await tracedFetch(path(ideasBaseUrl()),{signal:controller.signal});
    if(!response.ok){
      let detail='';try{detail=(await response.json())?.detail||'';}catch{/* no body */}
      throw new Error(typeof detail==='string'&&detail?detail:`the service answered HTTP ${response.status}`);
    }
    return response.json();
  } finally {clearTimeout(timer);}
}

// T-216: manual F&O ban-list load through the same-origin Orchestrator proxy (the route's cross-site guard applies).
// Body: {symbols, as_of, source: 'MANUAL'}; resolves to the server's {set, as_of, source}, rejects with its message.
export async function loadFnoBanList(payload) {
  const base=ideasBaseUrl();
  const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),10000);
  try {
    const response=await tracedFetch(`${base}/api/ideas/ban-list`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),signal:controller.signal});
    const body=await response.json().catch(()=>null);
    if(!response.ok)throw new Error(typeof body?.detail==='string'?body.detail:`ideas service refused the ban list (HTTP ${response.status})`);
    return body;
  } finally {clearTimeout(timer);}
}

// T-256: the holdings read keeps the failure reason (the server's own detail) instead of returning [] - an empty list
// on a failed read would be shown as "no holdings". Never throws.
async function readKiteHoldings(portfolioId, account = null) {
  try {
    const which = account ? `&account=${encodeURIComponent(account)}` : '';
    const response = await tracedFetch(`/api/broker/zerodha/holdings?portfolio=${encodeURIComponent(portfolioId)}${which}`, { cache: 'no-store' });
    const body = await response.json().catch(() => null);
    if (!response.ok) return { ok: false, status: response.status, detail: typeof body?.detail === 'string' ? body.detail : '', rows: [],
      ...(response.headers.get('X-Kite-Account-State') === 'not-logged-in' ? { loggedIn: false } : {}) };
    return { ok: true, status: response.status, detail: '', rows: Array.isArray(body) ? body : [],
      source: response.headers.get('X-Holdings-Source') || '', syncedAt: response.headers.get('X-Holdings-Synced-At') || '',
      auctions: response.headers.get('X-Holdings-Auctions') || '' };
  } catch { return { ok: false, status: 0, detail: 'The MarketMind server did not answer', rows: [] }; }
}

// T-3396 (owner 12 Nov 2026: two Kite accounts): each registered account's holdings, read on its own session (the
// server's ?account=), book account first, a tracked account labelled; an account not logged in is said, never read.
// The answer's own fields are the headline account's (the book's when it was read, else the first one read), so every
// caller of the one-account shape is unchanged; `groups` holds every account's own read (totals per account, never
// mixed). One account (or the account list unreadable): today's one read, with no groups.
export async function getKiteHoldingsResult(portfolioId = 'utkarsh') {
  const registry = await getKiteAccounts();
  const accounts = Array.isArray(registry?.accounts) ? registry.accounts : [];
  if (accounts.length < 2) return readKiteHoldings(portfolioId, accounts[0]?.account || null);
  const ordered = [...accounts.filter(a => a.role === 'book'), ...accounts.filter(a => a.role !== 'book')];
  // T-3419: each account's selector letter is its place in the server's registry (a = the first row, Account A)
  const letterOf = a => String.fromCharCode(97 + accounts.indexOf(a));
  const groups = await Promise.all(ordered.map(async (a) => {
    const base = { account: a.account, letter: letterOf(a), label: a.label || a.account, role: a.role === 'book' ? 'book' : 'tracked' };
    const connected = a.connected === true || a.tokenUnverified === true;
    // T-3637 (owner 15 Nov 2026: News said "could not read your holdings" off-market, Kite logged out): an account not
    // logged in is still asked; the server answers its last good copy (source snapshot, X-Holdings-Synced-At) where it
    // keeps one and refuses the others (not-logged-in), so the page shows the last good holdings with their time.
    const read = await readKiteHoldings(portfolioId, a.account);
    if (connected) return { ...base, loggedIn: true, ...read };
    const detail = a.tokenExpired ? `${base.label}: Kite login expired, not logged in. Log in again from Settings.`
      : `${base.label}: not logged in to Kite. Log in from Settings to read its holdings.`;
    return read.ok ? { ...base, ...read, loggedIn: false, detail } : { ...base, ok: false, loggedIn: false, status: 0, rows: [], detail };
  }));
  const head = groups.find(g => g.ok) || groups[0];
  return { ...head, groups };
}

// T-3584: every Kite account's mutual funds and SIPs (Kite /mf/holdings + /mf/sips, read only), one entry per account,
// never added together. Owner only at the front door. Never throws: null when it could not be read.
export async function getMutualFunds() {
  try {
    const response = await tracedFetch('/api/broker/zerodha/holdings/mutual-funds', { cache: 'no-store' });
    const body = response.ok ? await response.json().catch(() => null) : null;
    return body && Array.isArray(body.accounts) ? body : null;
  } catch { return null; }
}

// T-2959: the holdings' expected change at the GIFT NIFTY implied open (the Tracker's trades.at_open, RESEARCH). A failed
// read is null (the Holdings page then shows no line): the estimate is information only and never blocks the page.
// T-3427: the holding review per account (ideas' after-close answer: action, stop, targets, horizon, odds; RESEARCH,
// not advice). Owner only at the front door. Never throws: null when it could not be read.
export async function getHoldingsReview() {
  try {
    const response = await tracedFetch('/api/ideas/personal/holdings-review', { cache: 'no-store' });
    const body = response.ok ? await response.json().catch(() => null) : null;
    return body && typeof body === 'object' ? body : null;
  } catch { return null; }
}

export async function getHoldingsAtOpen() {
  try {
    const response = await tracedFetch('/api/trades/personal/holdings/at-open', { cache: 'no-store' });
    const body = response.ok ? await response.json().catch(() => null) : null;
    return body && typeof body === 'object' ? body : null;
  } catch { return null; }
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
  // T-1209: one path, the web app's /api/broker rewrite (front-door-routes.json), like every other server read;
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
  const res = await tracedFetch(`/api/broker/zerodha/holdings/sync${suffix}`, { method: 'POST' });
  return res.json();
}

// ---------------------------------------------------------------------------
// Kite OAuth connect
// ---------------------------------------------------------------------------

// T-3313: `account` names a registered second Kite account; without it every call is the primary account's, as before.
const kiteAccountQuery = (account) => (account ? `?${new URLSearchParams({ account })}` : '');

// T-3539: a status read that fails (non-2xx, no answer, unreadable body) is UNAVAILABLE, never "not connected":
// connected stays null and `unavailable` names it, so a caller cannot mistake a down service for a logged-out Kite.
export async function getKiteStatus(account = '') {
  const unavailable = (httpStatus) => ({ unavailable: true, connected: null, hasApiKey: null, hasAccessToken: null,
    apiKeyHint: '', httpStatus });
  let res;
  try {
    res = await tracedFetch(`/api/broker/kite/status${kiteAccountQuery(account)}`, { cache: 'no-store' });
  } catch { return unavailable(null); }
  if (!res.ok) return unavailable(res.status);
  const body = await res.json().catch(() => null);
  return body && typeof body.connected === 'boolean' ? body : unavailable(res.status);
}

// T-256: null when the status cannot be read, so "unreadable" is never shown as "not connected".
export async function getKiteConnection() {
  try {
    const res = await tracedFetch('/api/broker/kite/status', { cache: 'no-store' });
    const body = await res.json().catch(() => null);
    return res.ok && body && typeof body.connected === 'boolean' ? { connected: body.connected } : null;
  } catch { return null; }
}

// T-3313: every registered Kite account's login state (id, label, connected); never a key or token. T-3546: a read that
// fails throws with its reason (the HTTP status or the network error), so a page can say "account status unavailable".
// T-3970: the header's query and the holdings read asked at the same moment on one page load; callers that overlap share
// the one request (nothing is kept after it settles).
let kiteAccountsInFlight = null;
export function readKiteAccounts() {
  kiteAccountsInFlight ||= fetchKiteAccounts().finally(() => { kiteAccountsInFlight = null; });
  return kiteAccountsInFlight;
}

async function fetchKiteAccounts() {
  const res = await tracedFetch('/api/broker/kite/accounts', { cache: 'no-store' });
  const body = await res.json().catch(() => null);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  if (!body || !Array.isArray(body.accounts)) throw new Error('the answer had no account list');
  return body;
}

/** readKiteAccounts, or null when unreadable (the holdings split by account falls back to the one account). */
export async function getKiteAccounts() {
  return readKiteAccounts().catch(() => null);
}

export async function getKiteDiagnostics() {
  const res = await tracedFetch('/api/broker/kite/diagnostics', { cache: 'no-store' });
  if (!res.ok) return { connected: false, checks: [], message: 'Diagnostics unavailable' };
  return res.json();
}

// T-083/T-147: the browser never builds the Kite login URL or keeps the key/secret. It posts them
// once to the server (saved server-side, never echoed) and then navigates to this same-origin route,
// which redirects to Kite with a login URL built on the server.
export const KITE_LOGIN_PATH = '/api/kite/login';

export async function saveKiteAppCredentials({ api_key, api_secret, account = '' }) {
  // This endpoint intentionally has a same-origin Next handler (outside the /api/broker proxy, T-2508 R2) which filters
  // the broker's response.
  const res = await _resolveFetch()('/api/kite/credentials', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(account ? { api_key, api_secret, account } : { api_key, api_secret }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.detail || 'Saving Kite credentials failed');
  return data;
}

export async function completeKiteWithSavedSecret(request_token, account = '') {
  const res = await tracedFetch('/api/broker/kite/complete', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(account ? { request_token, account } : { request_token }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.detail || 'Token exchange with saved credentials failed');
  return data;
}

export async function disconnectKite(account = '') {
  const res = await tracedFetch(`/api/broker/kite/disconnect${kiteAccountQuery(account)}`, { method: 'POST' });
  if (!res.ok) throw new Error('Disconnect failed');
  return res.json();
}

// ---------------------------------------------------------------------------
// Live prices (Kite LTP cross-verification)
// ---------------------------------------------------------------------------

export async function getLivePrices(symbols = []) {
  const qs = symbols.length ? `?symbols=${encodeURIComponent(symbols.join(','))}` : '';
  const res = await tracedFetch(`/api/broker/zerodha/live-prices${qs}`, { cache: 'no-store' });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.detail || data?.error || 'Failed to fetch live prices');
  return data;
}

export const backendFetch = tracedFetch;

export async function askResearch({query, symbol, sourceType, asOf}) {
  const response = await tracedFetch('/api/broker/knowledge/ask', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({query,symbol:symbol || null,source_type:sourceType || null,as_of:asOf || null})});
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
export const addSessionNote = (text, category = 'observation') => sessionPost('/session/notes', { text, category });
export const addSessionScreenshot = (payload) => sessionPost('/session/screenshots', payload);
