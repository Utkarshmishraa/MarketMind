// T-387: browser fetchers for the native Market Insight page. Every call goes to this app's own read-only relay
// (app/api/market-insight/[...path]/route.js), which forwards to MIA's existing Insight data service (:8004). The
// browser never addresses :8004 or a broker, sends no credentials, and makes no write call.
// Endpoint list and query parameters mirror the original Insight UI (mia/insight-reference/source/api.js).

export const RELAY = '/api/market-insight';

export class InsightFetchError extends Error {
  constructor(message, status) { super(message); this.name = 'InsightFetchError'; this.status = status; }
}

function qs(params) {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params || {})) if (v !== null && v !== undefined && v !== '') q.set(k, String(v));
  const s = q.toString();
  return s ? `?${s}` : '';
}

/** GET one relay path; throws InsightFetchError with the service's `detail` on a non-2xx answer. */
export async function insightGet(path, params, { fetchImpl = globalThis.fetch, signal } = {}) {
  let res;
  try {
    res = await fetchImpl(`${RELAY}/${path}${qs(params)}`, { cache: 'no-store', signal, headers: { accept: 'application/json' } });
  } catch (error) {
    if (error?.name === 'AbortError') throw error;
    throw new InsightFetchError('MIA Insight relay unreachable', 0);
  }
  const body = await res.json().catch(() => null);
  if (!res.ok) throw new InsightFetchError(body?.detail || `HTTP ${res.status}`, res.status);
  return body;
}

const sym = s => encodeURIComponent(String(s || 'NIFTY').toUpperCase());

// One function per original ApiClient endpoint (same names where the original had them).
export const insightApi = {
  session: o => insightGet('market/session', null, o),
  indices: o => insightGet('market/indices', null, o),
  providerStatus: o => insightGet('fyers/status', null, o),          // the service answers in the original shape, provider KITE
  oiAnalytics: (s, o) => insightGet(`oi/analytics/${sym(s)}`, null, o),
  decision: (s, o) => insightGet(`signals/decision/${sym(s)}`, null, o),
  atmSignals: o => insightGet('signals/atm-signals', null, o),
  smartMoney: (s, o) => insightGet(`signals/smart-money/${sym(s)}`, null, o),
  confluence: (s, range = 2, o) => insightGet(`confluence/${sym(s)}`, { range }, o),
  optionChain: (s, o) => insightGet(`market/option-chain/${sym(s)}`, null, o),
  optionCandles: (s, strike, optionType = 'CE', o) => insightGet(`option-chart/candles/${sym(s)}`, { option_type: optionType, strike }, o),
  activeStrikes: (s, o) => insightGet(`option-chart/active-strikes/${sym(s)}`, null, o),
  smartOiTrend: (s, interval = 5, date = null, range = 'ALL', o) => insightGet(`smart-oi/trend/${sym(s)}`, { interval, range_mode: range, date }, o),
  smartOiDates: (s, o) => insightGet(`smart-oi/dates/${sym(s)}`, null, o),
  buildupStrikes: (s, range = 5, timeStr = null, tradeDate = null, o) => insightGet(`buildup-lab/strikes/${sym(s)}`, { range, time_str: timeStr, trade_date: tradeDate }, o),
  buildupTimeline: (s, range = 5, tradeDate = null, o) => insightGet(`buildup-lab/timeline/${sym(s)}`, { range, trade_date: tradeDate }, o),
  buildupDates: (s, o) => insightGet(`buildup-lab/dates/${sym(s)}`, null, o),
  priceVsOi: (s, strike = null, date = null, interval = 1, o) => insightGet(`price-vs-oi/data/${sym(s)}`, { interval, mode: 'AUTO', strike, trade_date: date }, o),
  priceVsOiDates: (s, o) => insightGet(`price-vs-oi/dates/${sym(s)}`, null, o),
  trackerDashboard: o => insightGet('tracker/dashboard', null, o),
  trackerHistory: o => insightGet('tracker/history', { limit: 30 }, o),
};
