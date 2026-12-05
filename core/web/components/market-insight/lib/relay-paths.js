// T-387: the read paths of core's Insight data service (:8004) that the native Market Insight page may use, i.e. the
// GETs the original Insight UI made (the original Insight UI, removed 17 Oct 2026 by T-901; see git history) plus nothing else. Write paths
// (/api/trades/toggle, /api/trades/squareoff) are deliberately absent.

const SYMBOL = '[A-Za-z][A-Za-z0-9]{1,19}';   // letters and digits: NIFTYNXT50, SENSEX50 (T-4032)
const ALLOWED = [
  /^market\/session$/,
  /^market\/indices$/,
  /^snapshots\/status$/,
  new RegExp(`^market/option-chain/${SYMBOL}$`),
  new RegExp(`^oi/analytics/${SYMBOL}$`),
  new RegExp(`^signals/decision/${SYMBOL}$`),
  /^signals\/atm-signals$/,
  new RegExp(`^signals/smart-money/${SYMBOL}$`),
  new RegExp(`^confluence/${SYMBOL}$`),
  new RegExp(`^option-chart/candles/${SYMBOL}$`),
  new RegExp(`^option-chart/active-strikes/${SYMBOL}$`),
  new RegExp(`^smart-oi/(trend|dates)/${SYMBOL}$`),
  new RegExp(`^buildup-lab/(strikes|timeline|dates)/${SYMBOL}$`),
  new RegExp(`^price-vs-oi/(data|dates)/${SYMBOL}$`),
  /^fyers\/status$/,
  /^provider\/status$/,
  // T-2456 part 2: ONE stock's day change on Options (market-data's bounded NSE quote batch, stream first; read only)
  /^market\/quotes$/,
  // T-3610: the NSE stock list (symbol + company name) of the Charts and Market insight search
  /^market\/stocks$/,
];

// Query strings are rebuilt from known keys with simple values only (no free text reaches the service).
const QUERY_KEYS = new Set(['range', 'interval', 'date', 'range_mode', 'time_str', 'trade_date', 'strike', 'option_type',
  'mode', 'limit', 'expiry', 'symbols']);
const QUERY_VALUE = /^[A-Za-z0-9_.:-]{1,24}$/;
// symbols: exactly one NSE instrument (the route's own rule, market_data/api.py market_quotes; M&M keeps its "&")
const KEY_VALUE = Object.freeze({symbols: /^NSE:[A-Z0-9&._-]{1,30}$/});

/** '/api/<path>?<query>' for an allowed Insight read path, or null. `segments` are the catch-all route segments. */
export function insightRelayPath(segments, search = '') {
  if (!Array.isArray(segments) || !segments.length || segments.some(s => typeof s !== 'string' || !s || s.includes('..'))) return null;
  const path = segments.join('/');
  if (!ALLOWED.some(re => re.test(path))) return null;
  const params = new URLSearchParams(search || '');
  const kept = new URLSearchParams();
  for (const [key, value] of params) {
    if (QUERY_KEYS.has(key) && (KEY_VALUE[key] || QUERY_VALUE).test(value) && !(key === 'symbols' && kept.has(key))) kept.append(key, value);
  }
  const qs = kept.toString();
  return `/api/${path}${qs ? `?${qs}` : ''}`;
}
